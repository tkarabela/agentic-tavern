"""Optional local NLP models on the CPU, for the checks switched on in ``tavern.toml [nlp]``.

- memory: Qwen3-Embedding ranks an NPC's older events by similarity to the current beat.
- names: spaCy NER finds the names the player coins.
- agency: a spaCy dependency rule finds sentences where the narration acts for the player.
- moments: an NLI cross-encoder (finecat) scores whether each beat-sheet moment made it into the prose.

The offline evaluation is in devel/docs/experiments/classic-nlp-offline.md.

The heavy imports are lazy (``uv sync --extra nlp`` installs them). Models load on first use in a single worker
thread, and every inference call runs on that same thread. The event loop never blocks, and concurrent actors do not
oversubscribe the CPU. The functions are pure: they take the [nlp] settings and strings and return results, and never
touch the game state.
When a model cannot be loaded or used, the function returns ``None`` and the caller falls back to the engine's
heuristics.
"""

import asyncio
import contextlib
import functools
import hashlib
import logging
import os
import re
import threading
import time
import uuid
import zipfile
from concurrent.futures import ThreadPoolExecutor
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence
    from pathlib import Path

    from agentic_tavern.settings import NlpSettings

log = logging.getLogger(__name__)

_POOL = ThreadPoolExecutor(max_workers=1, thread_name_prefix="nlp")
_LOCK = threading.Lock()
_models: dict[str, Any] = {}
_failed: set[str] = set()

INSTRUCT = (
    "Given what the player just said or did to a character, retrieve the character's memories of past events that "
    "are relevant to answering or reacting"
)
NER_SKIP = frozenset(
    {
        "DATE",
        "TIME",
        "CARDINAL",
        "ORDINAL",
        "QUANTITY",
        "MONEY",
        "PERCENT",
        "LANGUAGE",
        "NORP",
    }
)
PERCEPTION = frozenset(
    {"see", "hear", "smell", "notice", "glimpse", "spot", "catch", "taste", "sense"}
)
_QUOTE = re.compile(r"\"[^\"]*\"?|“[^”]*”?")
MIN_NAME_PART = 3  # shorter parts of the player's name are not matched as the subject
MAX_HIT_CHARS = 200
_ABBREV = re.compile(r"(?:^|\s)(?:Dr|Mr|Mrs|Ms|St|Prof|Capt|Lt|Sgt|Mt)\.$")
_SPLIT = re.compile(r"(?<=[.!?…])([\"”\u2019*]*)\s+(?=[\"“*A-Z0-9(\[])")


async def run[T](fn: Callable[..., T], /, *args: object) -> tuple[T, int]:
    """Run ``fn(*args)`` on the NLP worker thread; returns (result, milliseconds including the wait)."""
    t0 = time.perf_counter()
    result = await asyncio.get_running_loop().run_in_executor(_POOL, functools.partial(fn, *args))
    return result, round((time.perf_counter() - t0) * 1000)


def _model(key: str, factory: Callable[[], object], threads: int) -> Any:  # noqa: ANN401 - each caller knows its model's type
    """The cached model ``key``, built on first use; None (and never retried) if building it failed."""
    with _LOCK:
        if key in _failed:
            return None
        if key not in _models:
            try:
                if threads:
                    import torch  # noqa: PLC0415 - optional dependency

                    torch.set_num_threads(threads)
                _models[key] = factory()
            except Exception:
                log.exception("nlp: could not load %s; falling back to the heuristics", key)
                _failed.add(key)
                return None
        return _models[key]


# --- sentences and third person ------------------------------------------------------------------


def sentences(text: str) -> list[str]:
    """Sentences of a passage (quotes stay attached), as in the offline experiments."""
    out: list[str] = []
    for raw in re.split(r"\n+", text):
        start = 0
        for m in _SPLIT.finditer(raw):
            piece = raw[start : m.end(1)].strip()
            if _ABBREV.search(piece):
                continue
            out.append(piece)
            start = m.end()
        out.append(raw[start:].strip())
    return [s for s in out if s]


def third_person(text: str, name: str) -> str:
    """Second-person narration with the player's name in place of "you", so an NLI model knows who acts."""
    s = re.sub(r"\byour\b", f"{name}'s", text, flags=re.IGNORECASE)
    s = re.sub(r"\byourself\b", name, s, flags=re.IGNORECASE)
    return re.sub(r"\byou\b", name, s, flags=re.IGNORECASE)


def _quoted_spans(sentence: str) -> list[tuple[int, int]]:
    """Character ranges of quoted speech. A sentence that starts inside a quote (an odd number of straight quotes,
    and none at the start) counts as quoted up to its first quote mark."""
    spans, offset = [], 0
    if sentence.count('"') % 2 and not sentence.lstrip().startswith('"'):
        offset = sentence.index('"') + 1
        spans.append((0, offset))
    spans += [
        (a + offset, b + offset) for a, b in (m.span() for m in _QUOTE.finditer(sentence[offset:]))
    ]
    return spans


# --- memory: embeddings --------------------------------------------------------------------------


class EmbeddingCache:
    """The document embeddings kept between runs, in one ``.npz`` file that several processes may share (parallel
    replays of one worktree). It is only a cache: a file that cannot be read loads as empty, and a write that fails is
    skipped with a warning (the next write carries the vectors), never failing the caller. Each write goes to a temp
    file of its own and is renamed over the cache; on Windows a rename fails while another process has the file
    open, so it is retried briefly before it is given up. Writers do not merge: the last rename wins, and the vectors
    only the other process had are computed again when next needed."""

    RENAME_TRIES = 5
    RENAME_WAIT = 0.05  # seconds, times the attempt

    def __init__(self, path: Path) -> None:
        self.path = path

    def load(self) -> dict[str, Any]:
        import numpy as np  # noqa: PLC0415 - optional dependency

        if not self.path.exists():
            return {}
        try:
            with np.load(self.path) as data:
                return {k: data[k] for k in data.files}
        except (OSError, ValueError, EOFError, zipfile.BadZipFile) as e:
            log.warning(
                "nlp: the embeddings cache %s cannot be read (%s); starting it empty", self.path, e
            )
            return {}

    def save(self, vectors: dict[str, Any]) -> bool:
        """Write ``vectors`` over the cache; False (and a warning) if it could not be written."""
        import numpy as np  # noqa: PLC0415 - optional dependency

        tmp = self.path.with_name(f"{self.path.stem}.{os.getpid()}-{uuid.uuid4().hex[:8]}.tmp.npz")
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with tmp.open("wb") as f:
                np.savez(f, **vectors)
            for attempt in range(1, self.RENAME_TRIES + 1):
                try:
                    tmp.replace(self.path)
                    break
                except PermissionError:
                    if attempt == self.RENAME_TRIES:
                        raise
                    time.sleep(self.RENAME_WAIT * attempt)
        except OSError as e:
            log.warning(
                "nlp: the embeddings cache %s was not written (%s); the next write carries it",
                self.path,
                e,
            )
            return False
        finally:
            with contextlib.suppress(OSError):
                tmp.unlink(missing_ok=True)
        return True


QUERIES_KEPT = (
    16  # query vectors kept: an actor's recall and its held facts ask with the same query
)


class _Embedder:
    def __init__(self, model_id: str, cache: Path) -> None:
        import numpy as np  # noqa: PLC0415 - optional dependency
        import torch  # noqa: PLC0415
        from sentence_transformers import SentenceTransformer  # noqa: PLC0415

        self.np = np
        self.m = SentenceTransformer(model_id, device="cpu", model_kwargs={"dtype": torch.float32})
        slug = re.sub(r"\W+", "-", model_id).strip("-")
        self.store = EmbeddingCache(cache / "embeddings" / f"{slug}.npz")
        self.cache: dict[str, Any] = self.store.load()
        self.queries: dict[str, Any] = {}

    def _encode(self, texts: list[str], prompt: str = "") -> Any:  # noqa: ANN401 - a numpy array
        return self.m.encode(
            [prompt + t for t in texts],
            batch_size=16,
            convert_to_numpy=True,
            normalize_embeddings=True,
        )

    def docs(self, texts: Sequence[str]) -> Any:  # noqa: ANN401 - a numpy array
        keys = [hashlib.sha1(t.encode("utf-8"), usedforsecurity=False).hexdigest() for t in texts]
        missing = sorted({(k, t) for k, t in zip(keys, texts, strict=True) if k not in self.cache})
        if missing:
            vecs = self._encode([t for _, t in missing])
            for (k, _), v in zip(missing, vecs, strict=True):
                self.cache[k] = v
            self.store.save(self.cache)
        return self.np.stack([self.cache[k] for k in keys])

    def query(self, text: str) -> Any:  # noqa: ANN401 - a numpy array
        """The query's vector; the last few are kept, so the recall and the held facts (TASK-070) asking with the
        same query on one turn encode it once."""
        if text not in self.queries:
            if len(self.queries) >= QUERIES_KEPT:
                del self.queries[next(iter(self.queries))]
            self.queries[text] = self._encode([text], prompt=f"Instruct: {INSTRUCT}\nQuery:")[0]
        return self.queries[text]


def rank(s: NlpSettings, cache: Path, query: str, docs: Sequence[str]) -> list[float] | None:
    """Cosine similarity of each document to the query (higher = more relevant); None if the model is unavailable.
    ``cache``: where the document embeddings are kept between runs."""
    emb: _Embedder | None = _model(
        f"embed:{s.embed_model}", lambda: _Embedder(s.embed_model, cache), s.threads
    )
    if emb is None or not docs:
        return None if emb is None else []
    return [float(x) for x in emb.docs(docs) @ emb.query(query)]


# --- names and agency: spaCy ---------------------------------------------------------------------


def _spacy(s: NlpSettings) -> Any:  # noqa: ANN401 - a spaCy Language

    def load() -> object:
        import spacy  # noqa: PLC0415 - optional dependency

        spacy.require_cpu()
        return spacy.load(s.ner_model)

    return _model(f"spacy:{s.ner_model}", load, s.threads)


def names(s: NlpSettings, text: str) -> list[str] | None:
    """Named entities in ``text`` (people, places, organisations, things), minus dates, numbers and the like."""
    nlp = _spacy(s)
    if nlp is None:
        return None
    out: list[str] = []
    for ent in nlp(text).ents:
        if ent.label_ in NER_SKIP:
            continue
        name = re.sub(r"['\u2019]s$", "", ent.text.strip(" \"'“”\u2018\u2019.,;:!?")).strip()
        name = re.sub(r"^(?:the|a|an)\s+", "", name, flags=re.IGNORECASE)  # "the Saltmarrow Gate"
        if name and name not in out:
            out.append(name)
    return out


def agency(s: NlpSettings, text: str, player: str, player_input: str) -> list[str] | None:
    """Sentences of the narration in which the player does something they did not write.

    The rule: a finite verb outside quoted speech whose subject is "you" or the player's name (also through "and"),
    which is not a perception verb and whose lemma does not occur in the player's own input.
    """
    nlp = _spacy(s)
    if nlp is None:
        return None
    typed = {t.lemma_.lower() for t in nlp(player_input)} if player_input.strip() else set()
    own = {n.lower() for n in re.findall(r"\w+", player) if len(n) >= MIN_NAME_PART}
    hits: list[str] = []
    sents = sentences(text)
    for sent, doc in zip(sents, nlp.pipe(sents), strict=True):
        quoted = _quoted_spans(sent)
        for tok in doc:
            if any(a <= tok.idx < b for a, b in quoted):
                continue
            if tok.pos_ not in ("VERB", "AUX") or tok.dep_ in ("aux", "auxpass", "cop"):
                continue
            subj = [c for c in tok.children if c.dep_.startswith("nsubj")]
            if not subj and tok.dep_ in (
                "conj",
                "xcomp",
            ):  # "you nod and smile": the head's subject
                subj = [c for c in tok.head.children if c.dep_.startswith("nsubj")]
            if not any(c.text.lower() == "you" or c.text.lower() in own for c in subj):
                continue
            lemma = tok.lemma_.lower()
            if lemma in PERCEPTION or lemma in typed:
                continue
            hits.append(sent if len(sent) <= MAX_HIT_CHARS else sent[: MAX_HIT_CHARS - 3] + "…")
            break
    return hits


# --- moments: NLI --------------------------------------------------------------------------------


class _Nli:
    def __init__(self, model_id: str, *, int8: bool) -> None:
        import torch  # noqa: PLC0415 - optional dependency
        from transformers import AutoModelForSequenceClassification, AutoTokenizer  # noqa: PLC0415

        self.torch = torch
        self.tok: Any = AutoTokenizer.from_pretrained(model_id)  # typed Optional by transformers
        m = AutoModelForSequenceClassification.from_pretrained(model_id, dtype=torch.float32).eval()
        if int8:
            from torch.ao.quantization import quantize_dynamic  # noqa: PLC0415

            m = quantize_dynamic(m, {torch.nn.Linear}, dtype=torch.qint8)
        self.m = m
        labels = {str(v).lower(): int(k) for k, v in m.config.id2label.items()}
        # finecat-nli-v2 xxs/xs/s name their labels LABEL_0..2; their model card gives entailment = 0
        self.ent = next((i for lab, i in labels.items() if lab.startswith("entail")), 0)

    def entail(self, pairs: Sequence[tuple[str, str]]) -> list[float]:
        out: list[float] = []
        for i in range(0, len(pairs), 16):
            chunk = pairs[i : i + 16]
            enc = self.tok(
                [a for a, _ in chunk],
                [b for _, b in chunk],
                padding=True,
                truncation="only_first",
                max_length=512,
                return_tensors="pt",
            )
            with self.torch.no_grad():
                logits = self.m(**enc).logits.float()
            out += self.torch.softmax(logits, dim=-1)[:, self.ent].tolist()
        return out


def moment_hypotheses(who: str, does: str, says: str, key_phrase: str, player: str) -> list[str]:
    """Plain statements an NLI model can check against the prose; ``who`` is a display name ("" for the world)."""
    hs = []
    if does.strip():
        d = does.strip()
        first = who.lower().split()[0] if who.strip() else ""
        hs.append(f"{who} {d[0].lower()}{d[1:]}" if who and not d.lower().startswith(first) else d)
    if says.strip():
        hs.append(f"{who or 'Someone'} says {says.strip()[0].lower()}{says.strip()[1:]}")
    if key_phrase.strip():
        hs.append(f'{who or "Someone"} says "{key_phrase.strip()}"')
    return [third_person(h, player) for h in hs]


def moment_scores(
    s: NlpSettings, prose: str, player: str, hypotheses: Sequence[Sequence[str]]
) -> list[float | None] | None:
    """For each moment (its hypotheses), how likely it is missing from the prose: 1 - the lowest entailment of its
    parts. None for a moment with nothing to check; None overall if the model is unavailable."""
    nli: _Nli | None = _model(
        f"nli:{s.nli_model}", lambda: _Nli(s.nli_model, int8=s.nli_int8), s.threads
    )
    if nli is None:
        return None
    premise = third_person(prose, player)
    flat = [h for hs in hypotheses for h in hs]
    ent = iter(nli.entail([(premise, h) for h in flat]) if flat else [])
    out: list[float | None] = []
    for hs in hypotheses:
        parts = [next(ent) for _ in hs]
        out.append(round(1 - min(parts), 4) if parts else None)
    return out
