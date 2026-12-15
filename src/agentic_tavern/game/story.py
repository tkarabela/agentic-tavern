"""A story's life outside the player turns (``turn.run_turn``): the new game, its opening, and at the end of a
chapter either the epilogue or the next chapter."""

import asyncio
from typing import TYPE_CHECKING

from agentic_tavern import ingest
from agentic_tavern.llm.client import LLMError
from agentic_tavern.models import PLAYER_ID, DirectorArc, SceneSnapshot, SessionState
from agentic_tavern.util import local_time

from . import budget as B
from . import card_calendar as cal
from . import entities as E
from . import facts as F
from . import gauges as G
from . import handoff as H
from . import places as PL
from . import play_layer as PLY
from . import prompts as P
from . import record_lane as R
from . import scene_clock as SC
from .entities import place_of, seed, set_place
from .enums import (
    OPEN_MILESTONES,
    PROSE_KINDS,
    ArcState,
    BeatStatus,
    EntityKind,
    EntryKind,
    EventSource,
    GameMode,
    MilestoneStatus,
    Purpose,
    StepKind,
    ThreadStatus,
)
from .ids import resolve
from .llm_schemas import (
    ChapterCameOut,
    ChapterPlan,
    ChoiceCheck,
    OpenTerms,
    PlayLayerMarks,
    StoryDirection,
    chapter_output,
)
from .narration import plan_narration, write_prose
from .planner_checks import strip_triggers
from .stages import outcome
from .state import (
    VERSION,
    CameOut,
    Chapter,
    EventRecord,
    GameState,
    KeptChoice,
    NPCRuntime,
    PlayLayer,
)
from .steps import SeedStep
from .transcript import add, add_system, step
from .world import add_threads, chapter_end_offered, climax, reset_finale, settle_items

if TYPE_CHECKING:
    from collections.abc import Sequence

    from agentic_tavern.cards import NormalizedCard
    from agentic_tavern.llm.trace import LLMCall

    from .context import TurnContext


# What a new chapter cannot do without (devel/docs/experiments/0.4.x-phase0-final-run.md: Gemma 31B with schema output
# left a chapter's title, premise, central question and every milestone and ending title empty, and nothing failed)
CHAPTER_PLAN_REQUIRED = (
    "title",
    "previous_summary",
    "scene.location",
    "arc.premise",
    "arc.central_question",
    "arc.milestones",
    "arc.milestones[].title",
    "arc.milestones[].completion_condition",
    "arc.possible_endings[].title",
)


def new_game(
    base: SessionState, card_first_mes: str = "", greeting: int = 0, *, game_id: str = "game"
) -> GameState:
    """Build the initial game state from an ingested session (deterministic, no LLM).

    ``greeting``: the card opening to play (0 = its first message); ``card_first_mes`` is that opening's text. For an
    alternate opening ``base`` may still be the first message's ingestion: ``start_game`` then prepares the opening.
    """
    game = GameState(
        game_id=game_id,
        title=f"{base.card_name} · {base.player.name}",
        created_at=local_time(),
        card_id=base.card_id,
        run_id=base.run_id,
        player=base.player,
        base=base,
        card_first_mes=card_first_mes,
        greeting=greeting,
        version=VERSION,
    )
    apply_base(game, base)
    return game


def apply_base(game: GameState, base: SessionState) -> None:
    """(Re)set everything the ingestion decided: scene, arc, threads, NPC state and the seed ledger."""
    game.base = base
    game.scene = base.scene.model_copy(deep=True) if base.scene else SceneSnapshot()
    game.arc = base.arc.model_copy(deep=True) if base.arc else DirectorArc()
    game.threads = [t.model_copy(deep=True) for t in base.threads]
    game.thread_status = {t.id: ThreadStatus.OPEN for t in base.threads}
    game.thread_moved = {t.id: game.turn for t in base.threads}
    game.shelved_threads = []
    game.milestone_status = {
        m.id: MilestoneStatus.PENDING for m in (base.arc.milestones if base.arc else [])
    }
    game.scene.present_character_ids = resolve(game, game.scene.present_character_ids)
    if PLAYER_ID not in game.scene.present_character_ids:
        game.scene.present_character_ids.append(PLAYER_ID)
    cal.start(game, base.analysis.calendar if base.analysis else None)  # TASK-034
    game.entities, game.entity_merges = [], {}
    seed(game)
    PL.seed_layout(game)  # TASK-037.4
    # TASK-043.1: the opening's place is the card's own when its string names it
    E.settle_opening(game)
    G.start(game, base.analysis.gauges if base.analysis else None)  # TASK-036
    game.last_seen = {}
    game.on_line = {}  # TASK-122
    # TASK-037: the opening scene's objects are the things of its place
    PL.add_things(game, game.scene.place_id, game.scene.notable_objects)
    PL.arrive(game, game.scene.place_id)
    PL.sync(game)
    SC.start(game)  # TASK-042: the clock, from the opening's time
    game.npc_state = {
        c.id: NPCRuntime(
            current_intent=c.goals.immediate[0] if c.goals.immediate else "",
            stance_toward_player=c.stance_toward_player,
        )
        for c in base.characters
    }
    game.knowledge = {cid: [] for cid in [*(c.id for c in base.characters), PLAYER_ID]}
    game.ledger = []
    for i, e in enumerate(base.events, 1):
        rec = EventRecord(
            id=e.id or f"e{i}",
            turn=0,
            scene=0,
            location=e.where,
            place_id=place_of(game, e.where) if e.where.strip() else "",
            actor_ids=resolve(game, e.actor_ids),
            description=e.description,
            witness_ids=resolve(game, e.witness_ids),
            public=False,
            source=EventSource.SEED,
        )
        game.ledger.append(rec)
        for cid in {*rec.witness_ids, *rec.actor_ids}:
            game.knowledge.setdefault(cid, []).append(rec.id)


def opening_missing(game: GameState) -> bool:
    """True while the story has no opening yet (it failed, or has not finished): only a retry makes sense then."""
    return (
        game.mode
        == GameMode.STAGED  # TASK-047: a chat game opens on its greeting, or on the player's message
        and game.turn == 0
        and game.chapter == 1
        and not any(e.kind in PROSE_KINDS and e.text and not e.streaming for e in game.transcript)
    )


async def _prepare_opening(game: GameState, ctx: TurnContext, card: NormalizedCard) -> None:
    """Run the player and director ingestion stages for the game's alternate opening, cache it in the run."""
    async with step(game, "prepare", title=f"Prepare opening {game.greeting + 1}") as st:
        state = await ingest.prepare_opening(
            game.base, card, ctx.planner, game.greeting, trace=st.calls
        )
        ctx.keep_opening(state)
        apply_base(game, state)
        st.summary = (
            f"{len(state.threads)} threads · {len(state.arc.milestones) if state.arc else 0} milestones · "
            f"opens at {state.scene.location if state.scene else '?'}"
        )


async def start_game(game: GameState, ctx: TurnContext, card: NormalizedCard | None = None) -> None:
    """Write the story's opening. ``card``: needed only when an alternate opening still has to be prepared."""
    if game.base.greeting != game.greeting:
        if card is None:
            msg = f"opening {game.greeting} is not prepared and the card is not available"
            raise ValueError(msg)
        await _prepare_opening(game, ctx, card)
    # the seed step records each model's context, which sets the answer caps: ask the servers first (once per
    # process), so a replay caps a routed or local model's calls as they were played (TASK-008)
    await ctx.models.detect_context()
    async with step(game, StepKind.SEED) as st:
        st.summary = f"{len(game.ledger)} seed events; " + ", ".join(
            f"{P.name_of(game, cid)} knows {len(ev)}" for cid, ev in game.knowledge.items()
        )
        st.data = SeedStep(
            events=game.ledger,
            knowledge=game.knowledge,
            scene=game.scene,
            npc_state=game.npc_state,
            models=ctx.models.describe(),
        ).model_dump()
    plan = await plan_narration(game, ctx, Purpose.OPENING, P.opening_user(game), StepKind.OPENING)
    await write_prose(game, ctx, plan.beat_sheet, purpose=Purpose.OPENING)
    # TASK-062: the seed events' facts, read by the record lane once the opening's prose is shown
    R.queue_seed(game, ctx, F.OPENING)
    game.current_step = ""


CLOSABLE = (ArcState.ACTIVE, ArcState.FINALE)  # TASK-116.2: the states a chapter can be closed from


async def take_offer(game: GameState, ctx: TurnContext, *, forced: bool = False) -> None:
    """The player takes the chapter's end while the finale scene plays on (``chapter_end_offered``): the chapter
    ends here, with its outcome written from the record. Nothing to do for a chapter that has already ended.
    ``forced`` (TASK-116.2): the player closed it, offered or not."""
    if not (chapter_end_offered(game) or (forced and game.arc_state in CLOSABLE)):
        return
    top = climax(game)
    game.finale_ending = game.finale_ending or (
        f"{top.title} ({game.milestone_status.get(top.id)})" if top else "the finale"
    )
    game.arc_state = ArcState.AWAITING_CHOICE
    await outcome.settle(game, ctx)
    add(
        game,
        EntryKind.CHAPTER,
        text=f"Chapter {game.chapter} complete"
        + (f" — {game.finale_ending}" if game.finale_ending else ""),
    )


# TASK-116.2: the transcript's line for a chapter the player closed (the replay reads the action back from it)
CLOSED_BY_PLAYER = "/close-chapter: the player closed the chapter here."
CLOSED_ENDING = (
    "closed at the player's request"  # the outcome's line until it is written, or if that fails
)


async def close_chapter(game: GameState, ctx: TurnContext) -> None:
    """TASK-116.2: the player ends the chapter now (``/close-chapter``), whether or not its end is offered: its
    outcome is written from the record and the chapter mark added, and the player chooses the epilogue or the next
    chapter. No prose: the last written stands as the chapter's end. A turn of its own, so undo reopens the chapter.
    Milestones still open are the next chapter's plan's to take up, as at a close the player asked for in words."""
    game.turn += 1
    add_system(game, CLOSED_BY_PLAYER)
    if not chapter_end_offered(game):
        game.finale_ending = CLOSED_ENDING
    await take_offer(game, ctx, forced=True)
    game.current_step = ""


async def end_story(game: GameState, ctx: TurnContext) -> None:
    """The player chose to end: plan and write an epilogue, then lock the game."""
    game.turn += 1
    await take_offer(game, ctx)
    add(game, EntryKind.CHAPTER, text="Epilogue")
    plan = await plan_narration(
        game, ctx, Purpose.EPILOGUE, P.epilogue_user(game), StepKind.EPILOGUE
    )
    await write_prose(game, ctx, plan.beat_sheet, purpose=Purpose.EPILOGUE)
    game.arc_state = ArcState.ENDED
    add(game, EntryKind.CHAPTER, text="The End")
    game.current_step = ""


async def continue_story(game: GameState, ctx: TurnContext) -> None:
    """The player chose to continue: plan a new chapter arc from the current world, then open it."""
    game.turn += 1
    await take_offer(game, ctx)
    async with step(game, StepKind.ARC_PLANNER) as st:
        calendar = cal.active(game)
        opens_on = cal.opening_day(
            game
        )  # TASK-034: the day the new chapter's milestones start from
        terms = None if ctx.facts.enabled else await kept_terms(game, ctx, st.calls)
        # TASK-092: the card's secrets the chapter let out and goals it ended, for the planners and the check
        game.play_layer = await marked_play_layer(game, ctx, st.calls)
        told = P.chapter_ending(game, terms)
        # TASK-091: the direction above the chapters, revised from how this one ended; the plan is made under it
        game.direction = await revised_direction(game, ctx, st.calls, terms)
        # TASK-121.3: what came out or was done in the chapter, kept as written; the plan reads it all
        await keep_came_out(game, ctx, st.calls, terms)
        calls = st.calls

        async def problems(plan: ChapterPlan) -> list[str]:
            dated = (
                []
                if calendar is None
                else cal.plan_problems(calendar, opens_on, plan.arc.milestones)
            )
            # TASK-120.1: a person waiting to come in has a way in, checked in code before the model's check
            return [
                *dated,
                *H.plan_problems(game, plan),
                *await choice_problems(game, ctx, calls, told, plan),
            ]

        plan = await ctx.planner.structured(
            stage="arc_planner",
            label="plan next chapter",
            system=P.system(game, P.ARC_PLANNER_SYSTEM),
            user=P.chapter_user(game, terms),
            output=chapter_output(dated=calendar is not None, waiting=bool(H.to_plan(game))),
            trace=st.calls,
            temperature=0.8,
            require=CHAPTER_PLAN_REQUIRED,
            check=problems,
            session=game.game_id,
        )
        dated = cal.fix_plan(calendar, opens_on, plan.arc.milestones)
        changes = apply_chapter(game, plan, terms or []) + dated
        st.summary = (
            f"Chapter {game.chapter}: {plan.title} · {len(plan.arc.milestones)} milestones · {', '.join(changes)}"
            + (
                f" · carried over {len(plan.carried_over)}, dropped {len(plan.dropped)}"
                if plan.carried_over or plan.dropped
                else ""
            )
        )
        st.data = plan.model_dump()
    add(
        game,
        EntryKind.CHAPTER,
        text=f"Chapter {game.chapter}" + (f": {game.chapter_title}" if game.chapter_title else ""),
    )
    plan_open = await plan_narration(
        game,
        ctx,
        Purpose.CHAPTER,
        P.chapter_opening_user(game, plan.time_skip),
        StepKind.CHAPTER_OPENING,
    )
    # the continuity check holds the opening to how the last chapter ended, as the planner was told to
    ending = [
        f"(from the end of the last chapter) how it ended: {P.last_ending(game)}",
        f"(from the end of the last chapter) the player's last turns:\n{P.last_player_turns(game)}",
    ]
    await write_prose(game, ctx, plan_open.beat_sheet, purpose=Purpose.CHAPTER, facts=ending)
    game.current_step = ""


async def kept_terms(game: GameState, ctx: TurnContext, trace: list[LLMCall]) -> list[str]:
    """TASK-089: with the fact store off, the set times, deadlines, standing terms and promises still open as the
    chapter ends, one line each, soonest or most binding first within ``P.OPEN_TERMS_KEPT_TOKENS``; read from the
    chapter's turns, its last turns, the clock and the list kept at the close before. A failed call keeps the list
    from the close before."""
    kept = game.chapters[-1].open_terms if game.chapters else []
    try:
        found = await ctx.planner.structured(
            stage="terms",
            label="open terms at the close",
            system=P.TERMS_SYSTEM,
            user=P.terms_user(game),
            output=OpenTerms,
            trace=trace,
            temperature=0.2,
            session=game.game_id,
        )
    except LLMError:
        return list(kept)
    lines = [P.term_line(t.what, t.when, t.binds) for t in found.terms if t.what.strip()]
    # the first lines that fit: what is due soonest or binds most comes first
    return lines[: len(lines) - B.drop_oldest(lines[::-1], P.OPEN_TERMS_KEPT_TOKENS)]


async def marked_play_layer(game: GameState, ctx: TurnContext, trace: list[LLMCall]) -> PlayLayer:
    """TASK-092: the play layer with the ended chapter's marks: the card secrets it let out, with who learned them,
    and the card goals it met or made impossible, read from the chapter as played against the items of the characters
    who acted in it (``play_layer.principals``). Ids the call was not shown are dropped in code, and nothing is taken
    back. ``[game] play_layer``: "secrets" drops the call's goal marks (its input stays the one checked), "off" makes
    no call. No call when no one has an item left to mark; a failed call keeps the layer as it was."""
    level = ctx.settings.game.play_layer
    listed = PLY.listed_ids(game)
    if level == "secrets":
        listed = {i for i in listed if PLY.is_secret(i)}
    if level == "off" or not listed:
        return game.play_layer
    # TASK-102: one call for each principal with an item left, its items alone in the list (one call for the whole
    # cast marked about half the due items in play, EXP-120.F6); a failed call leaves that principal's items as they were
    who = [c.id for c in PLY.principals(game) if any(i.startswith(f"{c.id}.") for i in listed)]

    async def one(character_id: str) -> PlayLayerMarks | None:
        try:
            return await ctx.planner.structured(
                stage="play_layer",
                label=f"the card's goals and secrets at the close: {character_id}",
                system=P.PLAY_LAYER_SYSTEM,
                user=P.play_layer_user(game, character_id),
                output=PlayLayerMarks,
                trace=trace,
                temperature=0.2,
                session=game.game_id,
            )
        except LLMError:
            return None

    answers = [a for a in await asyncio.gather(*(one(c) for c in who)) if a is not None]
    found = PlayLayerMarks(
        secrets_out=[s for a in answers for s in a.secrets_out],
        goals_over=[] if level == "secrets" else [g for a in answers for g in a.goals_over],
    )
    return PLY.apply(game, found)


async def revised_direction(
    game: GameState, ctx: TurnContext, trace: list[LLMCall], terms: Sequence[str] | None
) -> StoryDirection | None:
    """TASK-091: the direction above the chapters as it stands after this close: the story's premise, central question
    and possible endings and the next chapter's job, within ``P.DIRECTION_TOKENS``. Read from the choices made so far,
    its last version (at the first close, the card's arc), the card's intent, how the chapter ended and its scenes.
    Made with the fact store on or off. A choice check reads its question and endings, and any that reopen a choice
    made are shown back once to fix (as TASK-088.3 does for the chapter plan). A failed call, or an empty answer (a
    replay of an older recording), keeps the version before.
    TASK-096: the answer lists the ended chapter's choices only; they are appended to ``game.kept_choices`` under the
    chapter's number as written (the fixed answer's, when the check sent it back), and the list is capped in code
    (``P.capped_choices``). Older choices are never rewritten."""
    ending = P.chapter_ending(game, terms)

    async def reopened(d: StoryDirection) -> list[str]:
        if not d.premise.strip() and not d.central_question.strip():
            return []  # an empty answer is kept out below, not fixed
        return await direction_choice_problems(game, ctx, trace, ending, P.capped_direction(d))

    try:
        found = await ctx.planner.structured(
            stage="direction",
            label="the story's direction",
            system=P.DIRECTION_SYSTEM,
            user=P.direction_user(game, terms),
            output=StoryDirection,
            trace=trace,
            temperature=0.4,
            check=reopened,
            session=game.game_id,
        )
    except LLMError:
        return game.direction
    if not found.premise.strip() and not found.central_question.strip():
        return game.direction
    found = P.capped_direction(found)
    game.kept_choices = P.capped_choices(
        [
            *game.kept_choices,
            *(KeptChoice(chapter=game.chapter, choice=c) for c in found.choices_made),
        ]
    )
    return found


async def keep_came_out(
    game: GameState, ctx: TurnContext, trace: list[LLMCall], terms: Sequence[str] | None
) -> None:
    """TASK-121.3: what came out or was done in the ended chapter (a truth told, a secret out, a person met, a thing
    found, built, read out, paid or ruled), read by one call from what the earlier closes kept, the chapter's record
    (``P.ended_chapter_record``) and its unfinished milestones, and appended to ``game.came_out`` under the chapter's
    number as written, at most ``P.CAME_OUT_A_CLOSE``; the list is capped in code (``P.capped_came_out``). Older items
    are never rewritten. TASK-121.2: the unfinished milestones the call finds already happened are marked reached, so
    the arc planner is not shown them as unfinished and does not carry them (by replay, a rule alone did not stop
    Haiku carrying them). Ids it was not shown are dropped. A failed call adds and marks nothing.
    TASK-121: at 20 of 42 later closes the plan asked for something the story had already brought out or done, 19 of
    them in a new milestone; no rule in the arc planner's prompt moved it, a list of what came out did (rung 1)."""
    unfinished = {
        m.id: m.model_dump(include={"id", "title", "summary", "completion_condition"})
        for m in game.arc.milestones
        if game.milestone_status.get(m.id, MilestoneStatus.PENDING) in OPEN_MILESTONES
    }
    try:
        found = await ctx.planner.structured(
            stage="came_out",
            label="what came out",
            system=P.CAME_OUT_SYSTEM,
            user=P.came_out_user(
                game.came_out, P.ended_chapter_record(game, terms), list(unfinished.values())
            ),
            output=ChapterCameOut,
            trace=trace,
            temperature=0.2,
            session=game.game_id,
        )
    except LLMError:
        return
    items = [t.strip() for t in found.truths if t.strip()][: P.CAME_OUT_A_CLOSE]
    game.came_out = P.capped_came_out(
        [*game.came_out, *(CameOut(chapter=game.chapter, text=t) for t in items)]
    )
    for mid in found.happened:
        if mid in unfinished:
            game.milestone_status[mid] = MilestoneStatus.REACHED


async def direction_choice_problems(
    game: GameState, ctx: TurnContext, trace: list[LLMCall], ending: str, d: StoryDirection
) -> list[str]:
    """TASK-091: the direction's central question or endings that put a choice the player made back to them as still
    open, as a model reads them against the choices made so far and how the chapter ended. A failed check finds
    nothing: the direction stands."""
    try:
        found = await ctx.planner.structured(
            stage="choice_check",
            label="choices kept by the direction",
            system=P.DIRECTION_CHECK_SYSTEM,
            user=P.direction_check_user(ending, d, game.kept_choices, game.chapter),
            output=ChoiceCheck,
            trace=trace,
            temperature=0.2,
            session=game.game_id,
        )
    except LLMError:
        return []
    return [
        f"{r.where} puts back as still open a choice already made ({r.choice}). Drop that ending, or write it to "
        "follow from the choice; the central question is not one a choice has answered."
        for r in found.reopened
    ]


async def choice_problems(
    game: GameState, ctx: TurnContext, trace: list[LLMCall], ending: str, plan: ChapterPlan
) -> list[str]:
    """TASK-088.3: each place the plan puts a choice the player made in the ended chapter to them again, as a model
    reads it against how the chapter ended (``P.chapter_ending``); the arc planner is shown them once to fix. A
    failed check finds nothing: the plan stands."""
    try:
        found = await ctx.planner.structured(
            stage="choice_check",
            label="choices kept",
            system=P.CHOICE_CHECK_SYSTEM,
            user=P.choice_check_user(ending, plan.arc),
            output=ChoiceCheck,
            trace=trace,
            temperature=0.2,
            session=game.game_id,
        )
    except LLMError:
        return []
    return [
        f"{r.where} puts to the player again a choice already made ({r.choice}). No milestone, central question or "
        "possible ending offers it again; the chapter asks what follows from it."
        for r in found.reopened
    ]


def apply_chapter(game: GameState, plan: ChapterPlan, terms: Sequence[str] = ()) -> list[str]:
    game.chapters.append(
        Chapter(
            number=game.chapter,
            title=game.chapter_title,
            summary=plan.previous_summary,
            ending=game.finale_ending,
            arc=game.arc,
            milestone_status=dict(game.milestone_status),
            open_terms=list(terms),
        )
    )
    game.chapter += 1
    game.chapter_title = plan.title
    game.chapter_first_scene = len(game.scene_summaries)

    places = H.entry_milestones(
        game, plan
    )  # TASK-120.1: each entry's milestone, before the ids are given
    for m, mid in zip(plan.arc.milestones, H.milestone_ids(game, plan, game.chapter), strict=True):
        m.id = mid
    game.arc = plan.arc
    game.milestone_status = {m.id: MilestoneStatus.PENDING for m in plan.arc.milestones}
    new_threads = add_threads(game, plan.new_threads, prefix=f"t{game.chapter}")
    entries = H.keep_entries(game, plan, places)

    # the chapter's scene (TASK-043.1: a ChapterScene, with its place_id) as game state
    scene = SceneSnapshot.model_validate(plan.scene.model_dump())
    scene.present_character_ids = resolve(game, scene.present_character_ids)
    if PLAYER_ID not in scene.present_character_ids:
        scene.present_character_ids.append(PLAYER_ID)
    scene.notable_objects, _ = strip_triggers(scene.notable_objects)
    came_from = game.scene.place_id
    game.scene = scene
    game.on_line = {}  # TASK-122.3: the chapter's scene ends every call
    opened = cal.open_day(
        game
    )  # TASK-034: today, or the next day once today's events are played (TASK-101: unless the plan keeps today)
    # TASK-043.1: the place by the id the planner gives when it is known (also when the chapter goes on where it is),
    # else by its location string, as a new place unless it names a known one
    given = E.find(game, EntityKind.PLACE, scene.place_id) if scene.place_id.strip() else None
    set_place(game, given or place_of(game, scene.location))
    # TASK-037: a chapter opening in a known place finds what was left there; its own list adds to it
    PL.enter(game, game.scene.place_id, came_from)
    # TASK-053.4: what the chapter's people took along from the place the last one ended in goes with the scene
    moved = bool(came_from) and came_from != game.scene.place_id
    along = (
        PL.taken_along(game, came_from, {*scene.present_character_ids, PLAYER_ID}) if moved else {}
    )
    known = PL.arrive(game, game.scene.place_id) >= 0
    if known:
        PL.set_things(game, scene.notable_objects, arriving=True)
    else:
        PL.add_things(game, game.scene.place_id, scene.notable_objects)
        PL.sync(game)
    PL.go_along(game, along, came_from)
    clock = SC.open_chapter(game, plan.time_skip, scene.time)  # TASK-042.2: the chapter's step
    settle_items(game)  # a new chapter starts with nothing in hand
    game.scene_start_turn = game.chapter_start_turn = game.turn
    game.milestone_active_since = {}
    game.arc_state = ArcState.ACTIVE
    reset_finale(game)
    game.force_director, game.current_beat, game.beat_status = True, None, BeatStatus.IN_PROGRESS
    game.actor_directions = {}
    game.last_advance_turn = game.last_milestone_turn = game.last_arc_turn = game.turn
    game.chapter_first_beat = len(game.pressure_history)
    game.avoid_phrases = []
    game.pending_ooc = ""
    game.ooc_scene_notes = []
    return [
        f"new threads: {', '.join(new_threads) or 'none'}",
        f"opens at {scene.location}",
        *([opened] if opened else []),
        *clock,
        *entries,
    ]
