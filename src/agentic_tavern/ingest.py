"""Per-card ingestion pipeline: card -> SessionState (world, cast, player, director arc).

Stages: parse -> analyze -> characters -> player -> director -> validate.
``analyze`` and ``characters`` are player-independent and cached per card content hash.
"""

import argparse
import asyncio
import json
import re
import time
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING

from . import prompts
from .cards import NormalizedCard, load_cards
from .config import CACHE_DIR, DATA_DIR, RUNS_DIR, load_llm_config
from .llm import LLMClient
from .models import (
    PLAYER_ID,
    CardAnalysis,
    CharacterExtraction,
    CharacterRecord,
    DirectorPlan,
    LLMCall,
    PlayerIntegration,
    PlayerProfile,
    SessionState,
    StageStatus,
)
from .util import player_agency_pattern, substitute_player

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

MAX_CAST = 6
MIN_MILESTONES = 3
CARD_CONCURRENCY = 3


def new_run_id() -> str:
    """A timestamp; suffixed when a run already started within the same second (it must never reuse a run dir)."""
    # Local wall-clock time, as before; .astimezone() only makes the tz explicit.
    base = datetime.now().astimezone().strftime("%Y%m%d-%H%M%S")
    run_id, n = base, 2
    while (RUNS_DIR / run_id).exists():
        run_id, n = f"{base}-{n}", n + 1
    return run_id


def new_session(card: NormalizedCard, player: PlayerProfile, run_id: str) -> SessionState:
    return SessionState(
        card_id=card.card_id,
        card_name=card.name,
        source_file=card.source_file,
        run_id=run_id,
        player=player,
    )


@asynccontextmanager
async def _stage(state: SessionState, name: str) -> AsyncIterator[StageStatus]:
    stage = state.stages[name]
    stage.status = "running"
    started = time.perf_counter()
    try:
        yield stage
    except Exception as exc:
        stage.status = "error"
        stage.detail = f"{type(exc).__name__}: {exc}"
        raise
    else:
        if stage.status == "running":
            stage.status = "done"
    finally:
        stage.seconds = round(time.perf_counter() - started, 2)


# --- cache for player-independent stages --------------------------------------


def _cache_path(card: NormalizedCard) -> Path:
    return CACHE_DIR / f"{card.card_id}.{prompts.PROMPT_VERSION}.json"


def _load_cache(
    card: NormalizedCard,
) -> tuple[CardAnalysis, list[CharacterRecord], list[LLMCall]] | None:
    path = _cache_path(card)
    if not path.exists():
        return None
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        analysis = CardAnalysis.model_validate(raw["analysis"])
        characters = [CharacterRecord.model_validate(c) for c in raw["characters"]]
        trace = [
            LLMCall.model_validate(t).model_copy(update={"cached": True}) for t in raw["trace"]
        ]
    except ValueError, KeyError:
        return None
    return analysis, characters, trace


def _save_cache(
    card: NormalizedCard,
    analysis: CardAnalysis,
    characters: list[CharacterRecord],
    trace: list[LLMCall],
) -> None:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    payload = {
        "analysis": analysis.model_dump(),
        "characters": [c.model_dump() for c in characters],
        "trace": [t.model_dump() for t in trace if t.stage in ("analyze", "characters")],
    }
    _cache_path(card).write_text(
        json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8"
    )


# --- helpers ------------------------------------------------------------------


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_") or "char"


def _cast_targets(card: NormalizedCard, analysis: CardAnalysis) -> list[tuple[str, str]]:
    """(name, role) pairs to build records for: primary first, then secondary, capped."""
    ordered = [c for c in analysis.cast if c.role == "primary"] + [
        c for c in analysis.cast if c.role == "secondary"
    ]
    targets: list[tuple[str, str]] = []
    seen: set[str] = set()
    for c in ordered:
        key = c.name.strip().lower()
        if key and key not in seen and key not in ("{{user}}", "user"):
            seen.add(key)
            targets.append((c.name.strip(), c.role))
    return targets[:MAX_CAST] or [(card.name, "primary")]


def _unique_id(name: str, taken: set[str]) -> str:
    base = _slug(name)
    candidate, n = base, 2
    while candidate in taken or candidate == PLAYER_ID:
        candidate, n = f"{base}_{n}", n + 1
    taken.add(candidate)
    return candidate


def _find_character(characters: list[CharacterRecord], key: str) -> CharacterRecord | None:
    key_l = key.strip().lower()
    for c in characters:
        if c.id == key_l or c.name.lower() == key_l:
            return c
    return None


# --- validation ---------------------------------------------------------------


def validate_state(state: SessionState) -> list[str]:
    warnings: list[str] = []
    char_ids = {c.id for c in state.characters}
    actor_ids = char_ids | {PLAYER_ID}
    thread_ids = {t.id for t in state.threads}

    if not state.characters:
        warnings.append("No character records were produced.")
    for c in state.characters:
        if not c.goals.immediate and not c.goals.long_term:
            warnings.append(f"Character '{c.name}' has no goals.")
        if not c.voice.sample_lines:
            warnings.append(f"Character '{c.name}' has no voice sample lines.")

    def check_ids(ids: list[str], where: str, valid: set[str], kind: str) -> None:
        warnings.extend(
            f"{where} references unknown {kind} id '{i}'." for i in ids if i not in valid
        )

    if state.player_integration:
        viewed = {v.character_id for v in state.player_integration.npc_views}
        warnings.extend(
            f"Player integration has no NPC view for '{cid}'." for cid in char_ids - viewed
        )
        pattern = player_agency_pattern(state.player.name)
        warnings.extend(
            f"Hook may decide the player's action: '{hook}'"
            for hook in state.player_integration.hooks
            if pattern.search(hook)
        )

    for t in state.threads:
        if not t.id or not t.title:
            warnings.append(f"Thread is missing an id or title: {t.model_dump_json()[:120]}")
        check_ids(t.involved_character_ids, f"Thread {t.id}", actor_ids, "character")
    if state.scene:
        check_ids(state.scene.present_character_ids, "Opening scene", actor_ids, "character")
        check_ids(state.scene.active_thread_ids, "Opening scene", thread_ids, "thread")
    if state.arc:
        if len(state.arc.milestones) < MIN_MILESTONES:
            warnings.append(f"Arc has only {len(state.arc.milestones)} milestones.")
        for m in state.arc.milestones:
            check_ids(m.involved_character_ids, f"Milestone {m.id}", actor_ids, "character")
            check_ids(m.thread_ids, f"Milestone {m.id}", thread_ids, "thread")
            if not m.completion_condition:
                warnings.append(f"Milestone {m.id} has no completion condition.")
        for s in state.arc.surprises:
            check_ids(
                [s.affected_thread_id] if s.affected_thread_id else [],
                f"Surprise {s.id}",
                thread_ids,
                "thread",
            )
            missing = [
                f
                for f in (
                    "cause_foreshadowing",
                    "cost",
                    "observable_consequence",
                    "player_choice_offered",
                )
                if not getattr(s, f)
            ]
            if missing:
                warnings.append(
                    f"Surprise {s.id} violates the surprise rule (missing {', '.join(missing)})."
                )
            if not s.affected_thread_id:
                warnings.append(f"Surprise {s.id} does not alter an existing thread.")
    for e in state.events:
        check_ids(e.actor_ids + e.witness_ids, f"Event {e.id}", actor_ids, "character")
    return warnings


# --- pipeline -----------------------------------------------------------------


async def _player_independent_stages(
    state: SessionState, card: NormalizedCard, llm: LLMClient, *, force_refresh: bool
) -> tuple[CardAnalysis, list[CharacterRecord]]:
    cached = None if force_refresh else _load_cache(card)
    if cached:
        analysis, characters, trace = cached
        state.trace.extend(trace)
        for name in ("analyze", "characters"):
            state.stages[name].status = "cached"
            state.stages[name].detail = "loaded from cache"
        return analysis, characters

    async with _stage(state, "analyze"):
        analysis = await llm.structured(
            stage="analyze",
            label="card analysis",
            system=prompts.ANALYZE_SYSTEM,
            user=prompts.analyze_user(card),
            output=CardAnalysis,
            trace=state.trace,
            require=("cast", "setting.name", "opening_situation"),
        )
    state.analysis = analysis

    async with _stage(state, "characters") as stage:
        targets = _cast_targets(card, analysis)
        stage.detail = f"{len(targets)} character(s): " + ", ".join(n for n, _ in targets)
        extractions = await asyncio.gather(
            *[
                llm.structured(
                    stage="characters",
                    label=f"character: {name}",
                    system=prompts.CHARACTER_SYSTEM,
                    user=prompts.character_user(card, analysis, name),
                    output=CharacterExtraction,
                    trace=state.trace,
                    require=("summary", "traits", "backstory"),
                )
                for name, _ in targets
            ]
        )
        taken: set[str] = set()
        characters = [
            CharacterRecord(
                **ex.model_dump() | {"name": ex.name or name},
                id=_unique_id(name, taken),
                source_card_id=card.card_id,
                role=role,
            )
            for (name, role), ex in zip(targets, extractions, strict=False)
        ]
    _save_cache(card, analysis, characters, state.trace)
    return analysis, characters


async def _opening_stages(
    state: SessionState,
    card: NormalizedCard,
    llm: LLMClient,
    analysis: CardAnalysis,
    characters: list[CharacterRecord],
) -> None:
    """Stages 4-5 for ``state.greeting``: fit the player in, then the Director's threads, opening scene and arc."""
    player = state.player
    async with _stage(state, "player"):
        integration = await llm.structured(
            stage="player",
            label="player integration",
            system=prompts.PLAYER_SYSTEM,
            user=prompts.player_user(card, analysis, characters, player, state.greeting),
            output=PlayerIntegration,
            trace=state.trace,
            temperature=0.6,
            require=("in_world_role", "npc_views", "hooks"),
        )
        for view in integration.npc_views:
            record = _find_character(characters, view.character_id)
            if record:
                view.character_id = record.id
                record.stance_toward_player = view.stance
                record.history_with_player = view.history_with_player
                record.beliefs_about_player = view.beliefs
        state.player_integration = substitute_player(integration, player.name)
        state.characters = [substitute_player(c, player.name) for c in characters]

    async with _stage(state, "director"):
        plan = await llm.structured(
            stage="director",
            label="director plan",
            system=prompts.DIRECTOR_SYSTEM,
            user=prompts.director_user(
                card,
                state.analysis or analysis,
                state.characters,
                state.player_integration,
                player,
                state.greeting,
            ),
            output=DirectorPlan,
            trace=state.trace,
            temperature=0.8,
            require=(
                "threads",
                "opening_scene.location",
                "arc.premise",
                "arc.milestones",
                "arc.surprises",
            ),
        )
        plan = substitute_player(plan, player.name)
        state.threads, state.scene, state.arc, state.events = (
            plan.threads,
            plan.opening_scene,
            plan.arc,
            plan.seed_events,
        )

    async with _stage(state, "validate") as stage:
        state.validation_warnings = validate_state(state)
        stage.detail = f"{len(state.validation_warnings)} warning(s)"


async def ingest_card(
    state: SessionState,
    card: NormalizedCard,
    llm: LLMClient,
    *,
    force_refresh: bool = False,
    run_dir: Path | None = None,
) -> SessionState:
    player = state.player
    if run_dir:
        clear_openings(run_dir, card.card_id)  # prepared from an earlier ingestion of this card
    try:
        async with _stage(state, "parse") as stage:
            stage.detail = f"{card.spec}, {card.total_chars():,} chars"

        analysis, characters = await _player_independent_stages(
            state, card, llm, force_refresh=force_refresh
        )
        if (
            sum(c.role == "primary" for c in analysis.cast) > 1
            and analysis.card_kind == "single_character"
        ):
            analysis.card_kind = "multi_character"  # the model tends to miss group cards
        state.analysis = substitute_player(analysis, player.name)
        state.characters = characters
        await _opening_stages(state, card, llm, analysis, characters)
    except Exception as exc:  # noqa: BLE001 - any stage failure is recorded on the session state
        state.error = f"{type(exc).__name__}: {exc}"
        for s in state.stages.values():
            if s.status == "pending":
                s.status = "skipped"
    finally:
        if run_dir:
            save_state(run_dir, state)
    return state


async def prepare_opening(
    base: SessionState,
    card: NormalizedCard,
    llm: LLMClient,
    greeting: int,
    *,
    trace: list[LLMCall] | None = None,
) -> SessionState:
    """The session state for one of the card's alternate openings: ``base`` (a complete ingestion of the card) with
    the player and director stages re-run for opening ``greeting``. Raises on failure (the caller reports it).
    ``trace``: where the LLM calls are recorded as they happen (default: a new list)."""
    card.greeting(greeting)  # IndexError for an opening the card does not have
    state = base.model_copy(deep=True)
    state.greeting, state.error, state.validation_warnings = greeting, None, []
    state.trace = trace if trace is not None else []
    for name, stage in state.stages.items():
        if name in ("player", "director", "validate"):
            state.stages[name] = StageStatus()
        else:
            stage.status, stage.detail = "cached", "from the run"
    if state.analysis is None:
        msg = "this card's ingestion is incomplete"
        raise ValueError(msg)
    await _opening_stages(state, card, llm, state.analysis, state.characters)
    return state


# --- runs -----------------------------------------------------------------------


def save_state(run_dir: Path, state: SessionState) -> None:
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / f"{state.card_id}.json").write_text(
        state.model_dump_json(indent=1), encoding="utf-8"
    )


def _openings_dir(run_dir: Path) -> Path:
    return (
        run_dir / "openings"
    )  # a subfolder: load_run reads every *.json in the run dir as a card state


def _opening_path(run_dir: Path, card_id: str, greeting: int) -> Path:
    return _openings_dir(run_dir) / f"{card_id}.{greeting}.json"


def save_opening(run_dir: Path, state: SessionState) -> None:
    path = _opening_path(run_dir, state.card_id, state.greeting)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(state.model_dump_json(indent=1), encoding="utf-8")


def load_opening(run_dir: Path, card_id: str, greeting: int) -> SessionState | None:
    """A prepared alternate opening of this run's card (None if not prepared yet or unreadable)."""
    path = _opening_path(run_dir, card_id, greeting)
    if not path.exists():
        return None
    try:
        return SessionState.model_validate_json(path.read_text(encoding="utf-8"))
    except ValueError:
        return None


def clear_openings(run_dir: Path, card_id: str) -> None:
    for path in _openings_dir(run_dir).glob(f"{card_id}.*.json"):
        path.unlink(missing_ok=True)


def start_run(player: PlayerProfile, run_id: str) -> Path:
    run_dir = RUNS_DIR / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "player.json").write_text(player.model_dump_json(indent=1), encoding="utf-8")
    return run_dir


def list_runs() -> list[dict]:
    if not RUNS_DIR.exists():
        return []
    runs = []
    for d in sorted(RUNS_DIR.iterdir(), reverse=True):
        if d.is_dir() and (d / "player.json").exists():
            player = json.loads((d / "player.json").read_text(encoding="utf-8"))
            runs.append(
                {
                    "run_id": d.name,
                    "player_name": player.get("name", ""),
                    "player": player,
                    "cards": len([p for p in d.glob("*.json") if p.name != "player.json"]),
                }
            )
    return runs


def run_dir_of(run_id: str) -> Path:
    return RUNS_DIR / run_id


def run_player(run_id: str) -> PlayerProfile | None:
    """The player profile a run was ingested for (None if the run does not exist)."""
    path = RUNS_DIR / run_id / "player.json"
    if not re.fullmatch(r"[\w-]+", run_id) or not path.exists():
        return None
    return PlayerProfile.model_validate_json(path.read_text(encoding="utf-8"))


def load_run(run_id: str) -> dict:
    run_dir = RUNS_DIR / run_id
    if not re.fullmatch(r"[\w-]+", run_id) or not run_dir.is_dir():
        raise FileNotFoundError(run_id)
    player = json.loads((run_dir / "player.json").read_text(encoding="utf-8"))
    states = [
        SessionState.model_validate_json(p.read_text(encoding="utf-8"))
        for p in sorted(run_dir.glob("*.json"))
        if p.name != "player.json"
    ]
    return {"run_id": run_id, "player": player, "states": states}


async def ingest_all(
    cards: list[NormalizedCard],
    states: dict[str, SessionState],
    llm: LLMClient,
    *,
    force_refresh: bool,
    run_dir: Path,
) -> None:
    sem = asyncio.Semaphore(CARD_CONCURRENCY)

    async def one(card: NormalizedCard) -> None:
        async with sem:
            await ingest_card(
                states[card.card_id], card, llm, force_refresh=force_refresh, run_dir=run_dir
            )

    await asyncio.gather(*(one(c) for c in cards))


# --- CLI --------------------------------------------------------------------------


def _cli() -> None:
    parser = argparse.ArgumentParser(
        description="Ingest character cards into session states (headless)."
    )
    parser.add_argument("--player", type=Path, help="player profile JSON file")
    parser.add_argument(
        "--card", action="append", default=[], help="card id (or prefix) to ingest; repeatable"
    )
    parser.add_argument(
        "--force", action="store_true", help="ignore cached analysis/character stages"
    )
    args = parser.parse_args()

    player = (
        PlayerProfile.model_validate_json(args.player.read_text(encoding="utf-8"))
        if args.player
        else PlayerProfile()
    )
    cards, errors = load_cards(DATA_DIR)
    for _name, _err in errors.items():
        pass
    if args.card:
        cards = [c for c in cards if any(c.card_id.startswith(p) for p in args.card)]
    run_id = new_run_id()
    run_dir = start_run(player, run_id)
    states = {c.card_id: new_session(c, player, run_id) for c in cards}
    llm = LLMClient(load_llm_config())
    asyncio.run(ingest_all(cards, states, llm, force_refresh=args.force, run_dir=run_dir))
    for s in states.values():
        " ".join(f"{k}={v.status}" for k, v in s.stages.items())


if __name__ == "__main__":
    _cli()
