"""The embedding model on the CPU that ``[memory]`` names: recall ranks an actor's older events by similarity to the
current beat, and ``[facts] asked = "similarity"`` ranks its facts against the turn (one model and one cache for both).

The model runs on onnxruntime from a pinned prebuilt ONNX export (``EXPORTS``; TASK-009), downloaded from Hugging Face
into its cache on first use (2.4 GB). EXP-011 found it gives the torch path's vectors to float precision (the same
top 10 on 68 of 68 probes), so caches written by the torch path before TASK-009 stay valid. ``agentic-tavern`` fetches
it at its start, before it serves, when the settings use it (``ensure_model``).

The heavy imports are lazy. The model loads on first use in a single worker thread, and every inference call runs on
that same thread: the event loop never blocks, and concurrent actors do not oversubscribe the CPU. The functions are
pure: they take the [memory] settings and strings and return results, and never touch the game state. When the model
cannot be loaded, ``rank`` returns ``None`` and the caller falls back to what it does without it.

TASK-079 removed the other checks that lived here (spaCy names and agency, NLI moments): they showed no gain (EXP-002,
EXP-008).
"""

import asyncio
import contextlib
import dataclasses
import functools
import hashlib
import logging
import os
import re
import sys
import threading
import time
import uuid
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from agentic_tavern.settings import MemorySettings

log = logging.getLogger(__name__)

_POOL = ThreadPoolExecutor(max_workers=1, thread_name_prefix="nlp")
_LOCK = threading.Lock()
_models: dict[str, Any] = {}
_failed: set[str] = set()


@dataclasses.dataclass(frozen=True)
class Export:
    """A prebuilt ONNX export of an embedding model on Hugging Face, pinned to a revision. ``kv``: the graph is a
    decoder export with KV-cache inputs, fed an empty past (EXP-011)."""

    repo: str
    revision: str
    files: tuple[str, ...] = ("onnx/model.onnx", "onnx/model.onnx_data", "tokenizer.json")
    pad_id: int = 151643  # <|endoftext|>
    kv: bool = True


# [memory] embed_model -> its export. The name stays the source model's: it names the embeddings cache, and the
# vectors are the same (EXP-011).
EXPORTS = {
    "Qwen/Qwen3-Embedding-0.6B": Export(
        "onnx-community/Qwen3-Embedding-0.6B-ONNX", "c25a394dd583836952667c12f008335071b3f43d"
    ),
}
BATCH = 16

INSTRUCT = (
    "Given what the player just said or did to a character, retrieve the character's memories of past events that "
    "are relevant to answering or reacting"
)


async def run[T](fn: Callable[..., T], /, *args: object) -> tuple[T, int]:
    """Run ``fn(*args)`` on the NLP worker thread; returns (result, milliseconds including the wait)."""
    t0 = time.perf_counter()
    result = await asyncio.get_running_loop().run_in_executor(_POOL, functools.partial(fn, *args))
    return result, round((time.perf_counter() - t0) * 1000)


def _model(key: str, factory: Callable[[], object]) -> Any:  # noqa: ANN401 - each caller knows its model's type
    """The cached model ``key``, built on first use; None (and never retried) if building it failed."""
    with _LOCK:
        if key in _failed:
            return None
        if key not in _models:
            try:
                _models[key] = factory()
            except Exception:
                log.exception("nlp: could not load %s; falling back to what runs without it", key)
                _failed.add(key)
                return None
        return _models[key]


# --- embeddings --------------------------------------------------------------------------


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


def ensure_model(model_id: str, *, offline: bool = False) -> Path:
    """The folder of ``model_id``'s pinned export, downloaded first if it is not in the Hugging Face cache (with the
    progress on stderr). ``offline``: only the cache (an error if it is not there). Raises ``KeyError`` for a model
    with no export, and the download's error if it fails."""
    # without Windows' Developer Mode the cache copies instead of linking, and says so in a long warning each time
    os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
    from huggingface_hub import hf_hub_download  # noqa: PLC0415 - loaded only when the model is used
    from tqdm import tqdm  # noqa: PLC0415

    class Progress(tqdm):
        """Shown also when stderr is a log, not a terminal (a harness's server): a line every 30 s there."""

        def __init__(self, *args: Any, **kwargs: Any) -> None:  # noqa: ANN401 - tqdm's own arguments
            kwargs.pop("name", None)
            kwargs["disable"] = False
            if not sys.stderr.isatty():
                kwargs.setdefault("mininterval", 30)
            super().__init__(*args, **kwargs)

    ex = EXPORTS[model_id]
    paths = [
        Path(
            hf_hub_download(
                ex.repo, f, revision=ex.revision, local_files_only=offline, tqdm_class=Progress
            )
        )
        for f in ex.files
    ]
    return paths[-1].parent  # tokenizer.json, at the export's root


class _Embedder:
    """``model_id``'s export on onnxruntime, as sentence-transformers runs the source model: the tokenizer appends
    ``<|endoftext|>``, right padding, the last token's hidden state, L2-normalised (EXP-011)."""

    def __init__(self, model_id: str, cache: Path, threads: int = 0) -> None:
        import numpy as np  # noqa: PLC0415
        import onnxruntime as ort  # noqa: PLC0415
        from tokenizers import Tokenizer  # noqa: PLC0415

        self.np = np
        self.export = EXPORTS[model_id]
        root = ensure_model(model_id)
        self.tok = Tokenizer.from_file(str(root / "tokenizer.json"))
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = threads  # 0: onnxruntime's default
        self.session = ort.InferenceSession(
            str(root / "onnx" / "model.onnx"), opts, providers=["CPUExecutionProvider"]
        )
        inputs = self.session.get_inputs()
        self.names = {i.name for i in inputs}
        self.kv = (
            [(i.name, i.shape) for i in inputs if i.name.startswith("past_key_values")]
            if self.export.kv
            else []
        )
        slug = re.sub(r"\W+", "-", model_id).strip("-")
        self.store = EmbeddingCache(cache / "embeddings" / f"{slug}.npz")
        self.cache: dict[str, Any] = self.store.load()
        self.queries: dict[str, Any] = {}

    def _batch(self, texts: list[str]) -> Any:  # noqa: ANN401 - a numpy array
        np = self.np
        enc = self.tok.encode_batch(texts)
        n = max(len(e.ids) for e in enc)
        ids = np.full((len(texts), n), self.export.pad_id, dtype=np.int64)
        mask = np.zeros((len(texts), n), dtype=np.int64)
        for i, e in enumerate(enc):
            ids[i, : len(e.ids)] = e.ids
            mask[i, : len(e.ids)] = 1
        feed = {"input_ids": ids, "attention_mask": mask}
        if "position_ids" in self.names:
            feed["position_ids"] = np.broadcast_to(np.arange(n, dtype=np.int64), ids.shape).copy()
        for name, shape in self.kv:  # an empty past: (batch, heads, 0, head size)
            feed[name] = np.zeros((len(texts), shape[1], 0, shape[3]), dtype=np.float32)
        hidden = np.asarray(self.session.run(["last_hidden_state"], feed)[0])
        v = hidden[np.arange(len(texts)), mask.sum(1) - 1]
        return v / np.maximum(np.linalg.norm(v, axis=1, keepdims=True), 1e-9)

    def _encode(self, texts: list[str], prompt: str = "") -> Any:  # noqa: ANN401 - a numpy array
        texts = [prompt + t for t in texts]
        return self.np.concatenate(
            [self._batch(texts[i : i + BATCH]) for i in range(0, len(texts), BATCH)]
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


def rank(s: MemorySettings, cache: Path, query: str, docs: Sequence[str]) -> list[float] | None:
    """Cosine similarity of each document to the query (higher = more relevant); None if the model is unavailable.
    ``cache``: where the document embeddings are kept between runs."""
    emb: _Embedder | None = _model(
        f"embed:{s.embed_model}", lambda: _Embedder(s.embed_model, cache, s.embed_threads)
    )
    if emb is None or not docs:
        return None if emb is None else []
    return [float(x) for x in emb.docs(docs) @ emb.query(query)]
