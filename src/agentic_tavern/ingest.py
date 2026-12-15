"""Per-card ingestion pipeline: card -> SessionState (world, cast, player, director arc).

Stages: parse -> analyze -> characters -> player -> director -> validate.
``analyze`` and ``characters`` are player-independent and cached per card content hash (step 1). TASK-104.1:
``prepare_card`` also takes ``player``, ``director`` and ``validate`` (step 2) from a cache of their own, per card,
player and opening; ``ingest_card`` (a run, for the harness and the CLI) runs step 2 every time.

TASK-117: either step may have been edited on the card screen; an edited step is used as it is, ``force_refresh``
included (it runs again what the models made). ``step_one_problems`` and ``step_two_problems`` are ingestion's checks
an edit is held to.
"""

import argparse
import asyncio
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import TYPE_CHECKING

from . import defaults, prompts
from .cards import NormalizedCard, load_cards
from .game.card_calendar import clean, extraction_problems, fix_plan, plan_problems
from .game.card_layout import clean_layout, layout_problems
from .game.gauges import clean as clean_gauges
from .game.gauges import extraction_problems as gauge_problems
from .llm.client import LLMClient
from .models import (
    PLAYER_ID,
    CardAnalysis,
    CardCalendar,
    CardGauges,
    CardKind,
    CardLayout,
    CastRole,
    CharacterExtraction,
    CharacterRecord,
    DatedDirectorPlan,
    DirectorPlan,
    IngestStage,
    IngestStatus,
    PlayerIntegration,
    PlayerProfile,
    SessionState,
    StageStatus,
)
from .settings import load_settings
from .storage import Storage
from .storage.cache import CACHED_STAGES
from .storage.prepared import player_key
from .util import player_agency_pattern, substitute_player, unique_id

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

    from .llm.trace import LLMCall
    from .storage import CardCache, PreparedCache, RunDir

MAX_CAST = 6
MIN_MILESTONES = 3
CARD_CONCURRENCY = 3


def new_session(
    card: NormalizedCard, player: PlayerProfile, run_id: str, greeting: int = 0
) -> SessionState:
    return SessionState(
        card_id=card.card_id,
        card_name=card.name,
        source_file=card.source_file,
        run_id=run_id,
        player=player,
        greeting=greeting,
    )


@asynccontextmanager
async def _stage(state: SessionState, name: IngestStage) -> AsyncIterator[StageStatus]:
    stage = state.stages[name]
    stage.status = IngestStatus.RUNNING
    started = time.perf_counter()
    try:
        yield stage
    except Exception as exc:
        stage.status = IngestStatus.ERROR
        stage.detail = f"{type(exc).__name__}: {exc}"
        raise
    else:
        if stage.status == IngestStatus.RUNNING:
            stage.status = IngestStatus.DONE
    finally:
        stage.seconds = round(time.perf_counter() - started, 2)


# --- helpers ------------------------------------------------------------------


def session_of(state: SessionState) -> str:
    """The session id of the ingestion's calls (a gateway routes and caches by it; opencode go refuses a call without
    one): the run's, or for a preparation (TASK-104.1, no run) the card's, the player's and the opening's."""
    return state.run_id or f"prep-{state.card_id}-{player_key(state.player)}-{state.greeting}"


def _cast_targets(card: NormalizedCard, analysis: CardAnalysis) -> list[tuple[str, str]]:
    """(name, role) pairs to build records for: primary first, then secondary, capped."""
    ordered = [c for c in analysis.cast if c.role == CastRole.PRIMARY] + [
        c for c in analysis.cast if c.role == CastRole.SECONDARY
    ]
    targets: list[tuple[str, str]] = []
    seen: set[str] = set()
    for c in ordered:
        key = c.name.strip().lower()
        if key and key not in seen and key not in ("{{user}}", "user"):
            seen.add(key)
            targets.append((c.name.strip(), c.role))
    return targets[:MAX_CAST] or [(card.name, CastRole.PRIMARY)]


def _find_character(characters: list[CharacterRecord], key: str) -> CharacterRecord | None:
    key_l = key.strip().lower()
    for c in characters:
        if c.id == key_l or c.name.lower() == key_l:
            return c
    return None


# --- validation ---------------------------------------------------------------


def _duplicates(ids: list[str], kind: str) -> list[str]:
    seen: set[str] = set()
    found = []
    for i in ids:
        if i in seen and i not in found:
            found.append(i)
        seen.add(i)
    return [f"Two {kind}s have the id '{i}'." for i in found]


def step_one_problems(
    card: NormalizedCard, analysis: CardAnalysis, characters: list[CharacterRecord]
) -> list[str]:
    """TASK-117.1: what ingestion's own checks find in a step 1: the calendar's, the layout's and the gauges' (what
    is not word for word from the card), the characters' ids (each given, its own, not the player's), and what
    ``validate_state`` reads of the records."""
    text = prompts.card_text(card)
    problems = []
    if analysis.calendar is not None:
        problems += [f"Calendar: {p}" for p in extraction_problems(analysis.calendar, text)]
    if analysis.layout is not None:
        problems += [f"Layout: {p}" for p in layout_problems(analysis.layout, text)]
    if analysis.gauges is not None:
        problems += [f"Gauges: {p}" for p in gauge_problems(analysis.gauges, text)]
    for i, c in enumerate(characters):
        if not c.id.strip() or c.id != c.id.strip():
            problems.append(f"Character {i + 1} ('{c.name}') has no id, or spaces around it.")
        elif c.id == PLAYER_ID:
            problems.append(f"Character '{c.name}' has the player's id '{PLAYER_ID}'.")
        if not c.name.strip():
            problems.append(f"Character {i + 1} ('{c.id}') has no name.")
    problems += _duplicates([c.id for c in characters], "character")
    state = SessionState(
        card_id=card.card_id,
        card_name=card.name,
        source_file=card.source_file,
        player=PlayerProfile(),
        analysis=analysis,
        characters=characters,
    )
    return problems + validate_state(state)


def step_two_problems(state: SessionState) -> list[str]:
    """TASK-117.2: what ingestion's own checks find in a step 2: ``validate_state``, the ids of the threads,
    milestones, surprises and seed events (each its own), and the milestones' days on a card with a calendar."""
    problems = validate_state(state)
    problems += _duplicates([t.id for t in state.threads], "thread")
    if state.arc:
        problems += _duplicates([m.id for m in state.arc.milestones], "milestone")
        problems += _duplicates([s.id for s in state.arc.surprises], "surprise")
        calendar = state.analysis.calendar if state.analysis else None
        problems += plan_problems(calendar, 0, state.arc.milestones)
    problems += _duplicates([e.id for e in state.events if e.id], "seed event")
    return problems


def apply_npc_views(integration: PlayerIntegration, characters: list[CharacterRecord]) -> None:
    """Each NPC view's stance, history and beliefs onto its character's record, the view taking the record's id
    (the player stage; TASK-117.2: an edited step 2)."""
    for view in integration.npc_views:
        record = _find_character(characters, view.character_id)
        if record:
            view.character_id = record.id
            record.stance_toward_player = view.stance
            record.history_with_player = view.history_with_player
            record.beliefs_about_player = view.beliefs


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


async def _calendar(state: SessionState, card: NormalizedCard, llm: LLMClient) -> CardCalendar:
    """TASK-034: the card's calendar (no days: it states none). One set in the card's extension field
    (``extensions.agentic_tavern.calendar``, in the stored form) is taken as it is; else a call of its own extracts it
    word for word, and what is not word for word from the card is left out."""
    if card.calendar is not None:
        return CardCalendar.model_validate(card.calendar)
    text = prompts.card_text(card)
    extracted = await llm.structured(
        stage="analyze",  # player-independent: cached with the analysis
        label="card calendar",
        system=prompts.CALENDAR_SYSTEM,
        user=prompts.calendar_user(card),
        output=CardCalendar,
        trace=state.trace,
        check=lambda c: extraction_problems(c, text),
        session=session_of(state),
    )
    return clean(extracted, text)


async def _layout(state: SessionState, card: NormalizedCard, llm: LLMClient) -> CardLayout:
    """TASK-037.4: the card's layout (no places: it states none), from a call of its own; what is not word for word
    from the card is left out (``card_layout.clean_layout``), but for TASK-037.8's rulings on what it leaves open."""
    text = prompts.card_text(card)
    extracted = await llm.structured(
        stage="analyze",  # player-independent: cached with the analysis
        label="card layout",
        system=prompts.LAYOUT_SYSTEM,
        user=prompts.layout_user(card),
        output=CardLayout,
        trace=state.trace,
        check=lambda lay: layout_problems(lay, text),
        session=session_of(state),
    )
    return clean_layout(extracted, text)


async def _gauges(state: SessionState, card: NormalizedCard, llm: LLMClient) -> CardGauges:
    """TASK-036: the card's gauges (none: it states none). One set in the card's extension field
    (``extensions.agentic_tavern.gauges``, in the stored form) is taken as it is; else a call of its own extracts
    them, and what is not word for word from the card is left out (``gauges.clean``), but for what each threshold
    changes, which is authored from the card."""
    if card.gauges is not None:
        return CardGauges.model_validate(card.gauges)
    text = prompts.card_text(card)
    extracted = await llm.structured(
        stage="analyze",  # player-independent: cached with the analysis
        label="card gauges",
        system=prompts.GAUGES_SYSTEM,
        user=prompts.gauges_user(card),
        output=CardGauges,
        trace=state.trace,
        check=lambda g: gauge_problems(g, text),
        session=session_of(state),
    )
    return clean_gauges(extracted, text)


async def _player_independent_stages(
    state: SessionState,
    card: NormalizedCard,
    llm: LLMClient,
    *,
    cache: CardCache | None,
    force_refresh: bool,
) -> tuple[CardAnalysis, list[CharacterRecord]]:
    # TASK-117.1: an edited step 1 is used, even with force_refresh (which runs what the models made again)
    edited = None if cache is None else cache.load_edited(card.card_id)
    cached = edited or (
        None if force_refresh or cache is None else cache.load_original(card.card_id)
    )
    if cached:
        analysis, characters, trace = cached
        state.trace.extend(trace)
        for name in CACHED_STAGES:
            state.stages[name].status = IngestStatus.CACHED
            state.stages[name].detail = (
                "edited on the card screen" if edited else "loaded from cache"
            )
        stale = False
        if (
            analysis.calendar is None
        ):  # cached before TASK-034: the calendar alone is extracted, and kept
            analysis.calendar, stale = await _calendar(state, card, llm), True
        if (
            analysis.layout is None
        ):  # cached before TASK-037: the layout alone is extracted, and kept
            analysis.layout, stale = await _layout(state, card, llm), True
        if (
            analysis.gauges is None
        ):  # cached before TASK-036: the gauges alone are extracted, and kept
            analysis.gauges, stale = await _gauges(state, card, llm), True
        if stale and cache is not None:
            (cache.save_edited if edited else cache.save)(
                card.card_id, analysis, characters, state.trace
            )
        return analysis, characters

    async with _stage(state, IngestStage.ANALYZE) as stage:
        analysis = await llm.structured(
            stage="analyze",
            label="card analysis",
            system=prompts.ANALYZE_SYSTEM,
            user=prompts.analyze_user(card),
            output=CardAnalysis,
            trace=state.trace,
            require=("cast", "setting.name", "opening_situation"),
            session=session_of(state),
        )
        analysis.calendar = await _calendar(state, card, llm)
        analysis.layout = await _layout(state, card, llm)
        analysis.gauges = await _gauges(state, card, llm)
        # the entity registry's seeds (TASK-035.7), each as the card writes it
        stage.detail = (
            "; ".join(
                f"{label}: {', '.join(n.name for n in named) or 'none'}"
                for label, named in (
                    ("places", analysis.places),
                    ("things", analysis.things),
                    ("factions", analysis.factions),
                    ("layout", analysis.layout.places if analysis.layout else []),
                )
            )
            + "".join(
                f"; ruled: {r.ruling}" for r in (analysis.layout.rulings if analysis.layout else [])
            )
            + "".join(
                f"; gauge: {g.label} {g.start}{g.unit}" + (f' ("{g.driver}")' if g.driver else "")
                for g in (analysis.gauges.gauges if analysis.gauges else [])
            )
        )
    state.analysis = analysis

    async with _stage(state, IngestStage.CHARACTERS) as stage:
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
                    session=session_of(state),
                )
                for name, _ in targets
            ]
        )
        taken: set[str] = set()
        characters = [
            CharacterRecord(
                **ex.model_dump() | {"name": ex.name or name},
                id=unique_id(name, taken),
                source_card_id=card.card_id,
                role=role,
            )
            for (name, role), ex in zip(targets, extractions, strict=False)
        ]
    if cache is not None:
        cache.save(card.card_id, analysis, characters, state.trace)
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
    async with _stage(state, IngestStage.PLAYER):
        integration = await llm.structured(
            stage="player",
            label="player integration",
            system=prompts.PLAYER_SYSTEM,
            user=prompts.player_user(card, analysis, characters, player, state.greeting),
            output=PlayerIntegration,
            trace=state.trace,
            temperature=0.6,
            require=("in_world_role", "npc_views", "hooks"),
            session=session_of(state),
        )
        apply_npc_views(integration, characters)
        state.player_integration = substitute_player(integration, player.name)
        state.characters = [substitute_player(c, player.name) for c in characters]

    async with _stage(state, IngestStage.DIRECTOR):
        calendar = (state.analysis or analysis).calendar
        dated = calendar is not None and bool(
            calendar.days
        )  # TASK-034: each milestone carries its day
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
            output=DatedDirectorPlan if dated else DirectorPlan,
            trace=state.trace,
            temperature=0.8,
            require=(
                "threads",
                "opening_scene.location",
                "arc.premise",
                "arc.milestones",
                "arc.surprises",
            ),
            check=(lambda p: plan_problems(calendar, 0, p.arc.milestones)) if dated else None,
            session=session_of(state),
        )
        fix_plan(calendar, 0, plan.arc.milestones)
        plan = substitute_player(plan, player.name)
        state.threads, state.scene, state.arc, state.events = (
            plan.threads,
            plan.opening_scene,
            plan.arc,
            plan.seed_events,
        )

    async with _stage(state, IngestStage.VALIDATE) as stage:
        state.validation_warnings = validate_state(state)
        stage.detail = f"{len(state.validation_warnings)} warning(s)"


async def _both_steps(
    state: SessionState,
    card: NormalizedCard,
    llm: LLMClient,
    *,
    force_refresh: bool,
    cache: CardCache | None,
) -> None:
    """Parse, step 1 (from ``cache`` when there, unless ``force_refresh``) and step 2 into ``state``; raises."""
    player = state.player
    async with _stage(state, IngestStage.PARSE) as stage:
        stage.detail = f"{card.spec}, {card.total_chars():,} chars"

    analysis, characters = await _player_independent_stages(
        state, card, llm, cache=cache, force_refresh=force_refresh
    )
    if (
        sum(c.role == CastRole.PRIMARY for c in analysis.cast) > 1
        and analysis.card_kind == CardKind.SINGLE_CHARACTER
    ):
        analysis.card_kind = CardKind.MULTI_CHARACTER  # the model tends to miss group cards
    state.analysis = substitute_player(analysis, player.name)
    state.characters = characters
    await _opening_stages(state, card, llm, analysis, characters)


def _failed(state: SessionState, exc: BaseException) -> None:
    """Record a failed (or cancelled) ingestion on ``state``: the stages not reached are skipped."""
    state.error = (
        "cancelled" if isinstance(exc, asyncio.CancelledError) else f"{type(exc).__name__}: {exc}"
    )
    for s in state.stages.values():
        if s.status == IngestStatus.PENDING:
            s.status = IngestStatus.SKIPPED
        elif s.status == IngestStatus.RUNNING:
            s.status, s.detail = IngestStatus.ERROR, state.error


async def ingest_card(
    state: SessionState,
    card: NormalizedCard,
    llm: LLMClient,
    *,
    force_refresh: bool = False,
    cache: CardCache | None = None,
    run: RunDir | None = None,
) -> SessionState:
    """Ingest ``card`` into ``state``, saved into ``run``; ``cache`` keeps the player-independent stages."""
    if run:
        run.clear_openings(card.card_id)  # prepared from an earlier ingestion of this card
    try:
        await _both_steps(state, card, llm, force_refresh=force_refresh, cache=cache)
    except Exception as exc:  # noqa: BLE001 - any stage failure is recorded on the session state
        _failed(state, exc)
    except asyncio.CancelledError as exc:  # TASK-104.2: the job was cancelled
        _failed(state, exc)
        raise
    finally:
        if run:
            run.save_state(state)
    return state


def _take_prepared(state: SessionState, done: SessionState) -> None:
    """``state`` becomes the prepared ``done``, every stage and call marked as taken from the cache."""
    for name in SessionState.model_fields:
        setattr(state, name, getattr(done, name))
    for stage in state.stages.values():
        stage.status = IngestStatus.CACHED
    state.trace = [c.model_copy(update={"cached": True}) for c in state.trace]


async def prepare_card(
    state: SessionState,
    card: NormalizedCard,
    llm: LLMClient,
    *,
    cache: CardCache,
    prepared: PreparedCache,
    force_refresh: bool = False,
) -> SessionState:
    """TASK-104.1: ``state`` (a new session of the card for its player and opening ``state.greeting``) ready for a
    game: step 2 from ``prepared`` when the card was prepared for this player and opening before, else step 1 from
    ``cache`` (or run) and step 2 run and kept. ``force_refresh``: both steps run again. A failure is recorded on
    ``state``, as ``ingest_card`` does; a cancelled preparation is recorded and raised."""
    if not 0 <= state.greeting < len(card.greetings):
        _failed(state, ValueError(f"the card has no opening {state.greeting}"))
        return state
    key = player_key(state.player)
    done = (  # TASK-117.2: an edited step 2 is used, even with force_refresh
        prepared.load_edited(card.card_id, key, state.greeting)
        if force_refresh
        else prepared.load(card.card_id, key, state.greeting)
    )
    if done is not None:
        _take_prepared(state, done)
        return state
    try:
        await _both_steps(state, card, llm, force_refresh=force_refresh, cache=cache)
    except Exception as exc:  # noqa: BLE001 - any stage failure is recorded on the session state
        _failed(state, exc)
    except asyncio.CancelledError as exc:
        _failed(state, exc)
        raise
    else:
        prepared.save(state)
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
        if name in (IngestStage.PLAYER, IngestStage.DIRECTOR, IngestStage.VALIDATE):
            state.stages[name] = StageStatus()
        else:
            stage.status, stage.detail = IngestStatus.CACHED, "from the run"
    if state.analysis is None:
        msg = "this card's ingestion is incomplete"
        raise ValueError(msg)
    await _opening_stages(state, card, llm, state.analysis, state.characters)
    return state


async def ingest_all(
    cards: list[NormalizedCard],
    states: dict[str, SessionState],
    llm: LLMClient,
    *,
    force_refresh: bool,
    run: RunDir,
    cache: CardCache,
) -> None:
    sem = asyncio.Semaphore(CARD_CONCURRENCY)

    async def one(card: NormalizedCard) -> None:
        async with sem:
            await ingest_card(
                states[card.card_id],
                card,
                llm,
                force_refresh=force_refresh,
                cache=cache,
                run=run,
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
    settings = load_settings()
    planner, _ = settings.models()
    defaults.seed(settings.paths)
    storage = Storage.at(settings.paths)
    cards, errors = load_cards(settings.paths.cards)
    for name, err in errors.items():
        print(f"skipped {name}: {err}")  # noqa: T201 - command-line output
    if args.card:
        cards = [c for c in cards if any(c.card_id.startswith(p) for p in args.card)]
    run = storage.runs.start(player)
    states = {c.card_id: new_session(c, player, run.run_id) for c in cards}
    llm = LLMClient(planner)
    asyncio.run(
        ingest_all(cards, states, llm, force_refresh=args.force, run=run, cache=storage.cache)
    )
    print(f"run {run.run_id}")  # noqa: T201 - command-line output
    for s in states.values():
        stages = " ".join(f"{k}={v.status}" for k, v in s.stages.items())
        print(f"{s.card_id}: {stages}" + (f" ERROR {s.error}" if s.error else ""))  # noqa: T201 - command-line output


if __name__ == "__main__":
    _cli()
