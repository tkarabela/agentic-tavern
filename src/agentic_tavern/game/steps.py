"""What each pipeline step records (``StepInfo.data``), as typed models, and how saved records are read back.

The engine builds a step's data from these models (or from the LLM output model they extend) and stores it as a
plain dict, so a save never fails to load over a step record. ``step_data`` reads a stored record back into the
model for its step (``kind``), filling fields that older versions did not record with their defaults and
translating the few that changed (``migrations.upgrade_step``); a record that still does not fit comes back as
``RawStep``.
"""

from typing import Annotated, Any, Literal, TypedDict

from pydantic import Field, TypeAdapter, ValidationError

from agentic_tavern.llm.status import ModelsInfo
from agentic_tavern.models import BaseModel, CharacterRecord, Milestone, SceneSnapshot, Thread

from .enums import BeatKind, FinaleMove, Pressure, Purpose, ReviewMode, StepKind, Verdict
from .llm_schemas import (
    ActorDirection,
    ActorProposal,
    Adjudication,
    BeatSheet,
    ChapterPlan,
    ContinuityIssue,
    MilestoneUpdate,
    NarrationPlan,
    OnLine,
    PlannedEntry,
    PlayerAction,
    UnshownEvent,
)
from .migrations import STEP_RENAMES, upgrade_step
from .state import (
    AskItem,
    DroppedMemory,
    EventRecord,
    FactRecord,
    MemoryRecord,
    NPCRuntime,
    RefusedFact,
)


class SeedStep(BaseModel):
    kind: Literal[StepKind.SEED] = StepKind.SEED
    events: list[EventRecord] = []
    knowledge: dict[str, list[str]] = {}
    scene: SceneSnapshot = Field(default_factory=SceneSnapshot)
    npc_state: dict[str, NPCRuntime] = {}
    models: ModelsInfo | None = None  # the models the game started with (None before 0.2.0)


class NarrationStep(NarrationPlan):
    """The plan for a passage without a player turn: the opening, a chapter's opening, the epilogue."""

    kind: Literal[StepKind.OPENING, StepKind.CHAPTER_OPENING, StepKind.EPILOGUE] = StepKind.OPENING


class ArcPlannerStep(ChapterPlan):
    kind: Literal[StepKind.ARC_PLANNER] = StepKind.ARC_PLANNER
    entries: list[PlannedEntry] = []  # pyrefly: ignore[bad-override-mutable-attribute] - TASK-120.1: shown in the step


class OutcomeStep(BaseModel):
    """How the chapter ended, written from the finale's record when the chapter ends."""

    kind: Literal[StepKind.OUTCOME] = StepKind.OUTCOME
    outcome: str = ""
    provisional: str = ""  # what the adjudicator noted on the turn the climax was settled


class TimeAwayStep(BaseModel):
    """TASK-040.2: what the time away did to the things of the place the scene came back to, before the prose."""

    kind: Literal[StepKind.TIME_AWAY] = StepKind.TIME_AWAY
    place: str = ""  # the place's id
    away_minutes: int = 0
    changes: list[str] = []  # the change notes, as the commit's (taken, and not taken with why)


class InterpreterStep(PlayerAction):
    kind: Literal[StepKind.INTERPRETER] = StepKind.INTERPRETER


class CandidateRecord(BaseModel):
    """A candidate beat as the director recorded it (``BeatCandidate``, as it was when recorded)."""

    description: str = ""
    kind: BeatKind = BeatKind.ADVANCE
    pressure: Pressure | None = None  # None: before 0.3.0, beats had no pressure
    thread_id: str = ""
    milestone_id: str = (
        ""  # 0.4.2: the open milestone the beat moves toward ("" before, or off the arc)
    )
    surprise_id: str = ""
    skips_time: bool = False  # 0.4.2: the beat jumps ahead in time or moves the player
    finale_move: FinaleMove = FinaleMove.NONE  # 0.4.2: what the beat changes in an open finale
    scores: dict[
        str, int
    ] = {}  # as scored then (0.2.0 had player_agency where 0.3.0 has player_fit)
    rationale: str = ""


class LeftOut(BaseModel):
    fact: str
    span: str
    reason: str


class FactsShown(BaseModel):
    """What an actor was shown of the fact store on this call (TASK-067), for the trace viewer."""

    shown: list[str] = []  # fact ids, in the order shown
    listed: list[str] = []  # left out: the prompt lists the fact's event raw
    over_ceiling: list[str] = []  # selected, and cut by the ceiling
    guarded: list[LeftOut] = []  # left out by the leak guard
    asked_by: str = (
        ""  # TASK-070: what chose the facts the turn asks about: "words" or "similarity"
    )
    similarity: dict[
        str, float
    ] = {}  # TASK-070: those facts' similarity to the turn, by id, most similar first


class DirectorStep(BaseModel):
    """A director call (``DirectorTurn`` and why it ran); when it was skipped only ``pacing`` is filled."""

    kind: Literal[StepKind.DIRECTOR] = StepKind.DIRECTOR
    reason: str = ""  # why the director was called this turn
    pacing: str = ""  # the pacing report it was given
    candidates: list[CandidateRecord] = []
    chosen_index: int = 0
    scene_goal: str = ""
    actor_directions: list[ActorDirection] = []
    enter_character_ids: list[str] = []
    on_line: list[OnLine] = []  # TASK-122.1: who was brought in or kept on the line
    exit_character_ids: list[str] = []
    urgent_character_ids: list[str] = []
    milestone_updates: list[MilestoneUpdate] = []
    arc_revision_reason: str = ""
    new_milestones: list[Milestone] = []
    new_threads: list[Thread] = []
    finale_climax: str = ""
    finale_answers: list[str] = []
    finale_asker_id: str = ""  # TASK-002: who puts the question to the player in the staging beat
    finale_ending: str = ""  # until 0.4.1: the ending the director steered the finale toward
    floor_beat: str = (
        ""  # TASK-045: how the chosen beat stages a gauge's floor (kept only when set)
    )


class ScheduleScore(TypedDict):
    id: str
    name: str
    score: float
    parts: dict[str, float]


class SchedulerStep(BaseModel):
    kind: Literal[StepKind.SCHEDULER] = StepKind.SCHEDULER
    scores: list[ScheduleScore] = []
    picked: list[str] = []
    threshold: float = 0
    max_actors: int = 0


class MemoryTrace(BaseModel):
    """[memory] recall: the older events recalled for an actor."""

    recalled: list[str] = []
    candidates: int = 0
    ms: float = 0
    # TASK-082, [facts] in_place_of_recalled: the recalled events that gave way to WHAT YOU HOLD (not in the prompt)
    gave_way: list[str] = []


class ActorStep(ActorProposal):
    kind: Literal[StepKind.ACTOR] = StepKind.ACTOR
    memory: MemoryTrace | None = None
    facts: FactsShown | None = None  # TASK-067: kept only when the actor reads the facts


class AdjudicatorStep(Adjudication):
    kind: Literal[StepKind.ADJUDICATOR] = StepKind.ADJUDICATOR
    story_moved_recorded: bool = (
        True  # False before 0.3.0, which did not judge it (story_moved: the default)
    )
    objects_added: list[str] = []  # 0.2.0: scene objects were added and removed one by one
    objects_removed: list[str] = []


class CommitStep(BaseModel):
    """What a turn changed, as readable lines."""

    kind: Literal[StepKind.COMMIT] = StepKind.COMMIT
    # 0.4.1: people the beat brought in, registered as characters of their own
    introduced: list[str] = []
    events: list[str] = []
    reveals: list[str] = []
    scene: list[str] = []
    unknown_ids: list[
        str
    ] = []  # TASK-035.4: ids the adjudicator named that nothing resolves, left out
    threads: list[str] = []
    milestones: list[str] = []
    planned_exits: list[str] = []
    beat: str = ""
    scene_closed: str = ""  # the closed scene's summary
    arc: str = ""  # how the arc state changed
    calendar: list[str] = []  # TASK-034: the calendar's events played, and the day turning
    places: list[str] = []  # TASK-037: what changed in the places' records (things, links, parents)
    gauges: list[
        str
    ] = []  # TASK-036: the gauges' changes, each with its cause, and the thresholds crossed
    clock: list[str] = []  # TASK-042: the clock's step, the times set, and the label rendered
    nlp_names: dict[
        str, Any
    ] = {}  # before TASK-079 ([nlp] names): the NER run over the speech; now empty


class WriterStep(BaseModel):
    kind: Literal[StepKind.WRITER] = StepKind.WRITER
    beat_sheet: BeatSheet = Field(default_factory=BeatSheet)
    model: str = ""
    purpose: Purpose | Literal[""] = ""  # empty: not recorded (early 0.2.0)
    correction: str = ""  # the rewrite notes this generation followed
    retry_reason: str = ""  # early 0.2.0: why the writer was retried
    warnings: list[str] = []  # 0.2.0


class ContinuityStep(BaseModel):
    kind: Literal[StepKind.CONTINUITY] = StepKind.CONTINUITY
    verdict: Verdict = Verdict.OK
    issues: list[ContinuityIssue] = []
    checks: list[str] = []  # deterministic checks that failed
    suspects: list[str] = []  # keyword hits handed to the editor
    rewrite: bool = False
    notes: str = ""  # the notes sent to the writer for its rewrite
    final: bool = False
    rewrite_on: ReviewMode | Literal[""] = ""  # empty: not recorded (before the re-check)
    llm: bool = True  # whether the planner editor ran (TAVERN_CONTINUITY_CHECK)
    nlp: dict[str, Any] = {}  # before TASK-079 ([nlp] agency, moments): their traces; now empty
    unshown: list[
        UnshownEvent
    ] = []  # TASK-060: the events the editor named as not shown in this draft


class ValidateStep(BaseModel):
    kind: Literal[StepKind.VALIDATE] = StepKind.VALIDATE
    warnings: list[str] = []


class PromoteStep(BaseModel):
    """0.4.1: a person introduced in play made an actor (or not, ``error``): on their own after enough turns, or at
    the player's request (``manual``, with an optional canon ``brief``)."""

    kind: Literal[StepKind.PROMOTE] = StepKind.PROMOTE
    manual: bool = False
    # TASK-116.3: a person the player added (``/add-character``), not one met in play; what the casting check found
    added: bool = False
    checked: list[str] = []
    brief: str = ""
    character: CharacterRecord | None = None  # the new record (None if the call failed)
    backstory: list[str] = []  # the seed events added, as readable lines
    seen_turns: list[int] = []
    events: list[str] = []  # the ledger events they took part in or witnessed
    mentions: list[str] = []  # the ledger events that name them without their knowing
    error: str = ""


class AsksStep(BaseModel):
    """TASK-022: the list of what each NPC has asked for, and what came of it, brought up to date from the lists as
    built at ``since`` and the turn log after it (TASK-064), or not (``error``: the list built before stays)."""

    kind: Literal[StepKind.ASKS] = StepKind.ASKS
    upto: int = 0  # the last turn of the log it was built from
    since: int = (
        -1
    )  # the turn of the lists it was given (its log starts after it); -1: none, the whole log
    asks: dict[str, list[AskItem]] = {}  # the new list (empty if the call failed)
    dropped_ids: list[str] = []  # ids in the answer that are no known character
    error: str = ""


class ConsolidateStep(BaseModel):
    """TASK-055: one character's memories of a closed scene, from the record lane: the events it was given, the
    memories kept and those the checks dropped (with why), or the call's ``error`` (it keeps its raw events)."""

    kind: Literal[StepKind.CONSOLIDATE] = StepKind.CONSOLIDATE
    scene: int = 0
    character_id: str = ""
    events: list[str] = []  # the scene's events it knows, as numbered in the request
    memories: list[MemoryRecord] = []
    dropped: list[DroppedMemory] = []
    # TASK-082: a kept memory longer than the prompt asks for, cut at a sentence end: its id and the words cut off
    cut: dict[str, str] = {}
    error: str = ""


class EndedFact(BaseModel):
    """TASK-072: a fact the closing call ended: which, the event that shows it, and how."""

    fact: str  # the fact's id
    event: str  # the event's id
    how: str


class ChronicleStep(BaseModel):
    """TASK-056: the chronicler's facts of a turn or a closed scene, from the record lane: the events it was given, the
    facts kept and those code refused (with why), or the call's ``error`` (no facts for that span)."""

    kind: Literal[StepKind.CHRONICLE] = StepKind.CHRONICLE
    unit: str = ""  # 't12' or 's3'; 'c3': the facts that ended in scene 3 (TASK-072)
    events: list[str] = []  # the span's accepted events, as numbered in the request
    facts: list[FactRecord] = []
    refused: list[RefusedFact] = []
    error: str = ""
    asked: list[
        str
    ] = []  # TASK-072, a closing call: the open facts it listed, as numbered in the request
    ended: list[EndedFact] = []  # and those it closed, each with the event that shows it
    unconfirmed: list[EndedFact] = []  # ends the check call said still stood: not closed
    repeated: list[str] = []  # TASK-076.3: the open facts the answer only said again (not added)


class ChatStep(BaseModel):
    """TASK-047: a chat game's writer call: the preset it was built from and what the request left out."""

    kind: Literal[StepKind.CHAT] = StepKind.CHAT
    model: str = ""
    preset: str = ""  # the preset's name ('built-in': the engine's own)
    preset_sha: str = ""  # the first 12 hex digits of its file's SHA-256
    messages: int = 0  # in the request
    tokens: int = 0  # the request's size as the cap estimated it
    cap: int = 0  # the cap it was held to (0: none)
    cut: int = 0  # the chat's oldest messages left out
    injections: list[str] = []  # what went into the chat at a depth, and where
    core: list[str] = []  # TASK-048.4: the book's entries in the core block (World Info before)
    core_tokens: int = 0
    core_cut: bool = False  # the core was chosen afresh at this request's cut
    book: list[str] = []  # TASK-048.5: the book's entries at depth
    book_tokens: int = 0


class KeeperStep(BaseModel):
    """TASK-048.2: the keeper's call after a reply, and what it changed in the book."""

    kind: Literal[StepKind.KEEPER] = StepKind.KEEPER
    model: str = ""
    turns: list[int] = []  # the exchanges it read
    present: list[str] = []
    added: list[str] = []
    changed: list[str] = []
    refused: list[str] = []  # what the merge would not take, and why
    entries: int = 0  # in the book after it


class BookStep(BaseModel):
    """TASK-048.7: the player changed an entry of the book (its text, which locks it, or a flag)."""

    kind: Literal[StepKind.BOOK] = StepKind.BOOK
    entry_id: int = -1
    name: str = ""
    changes: dict[str, Any] = {}  # field: the new value


class EditStep(BaseModel):
    """TASK-047.8: a message of a chat game edited by the player (later turns are built on the new text)."""

    kind: Literal[StepKind.EDIT] = StepKind.EDIT
    entry_id: int = -1  # the edited entry
    before: str = ""
    after: str = ""


class EmptyStep(BaseModel):
    """A step that recorded nothing (yet): still running, failed, or one with nothing to show."""

    kind: Literal[StepKind.EMPTY] = StepKind.EMPTY


class RawStep(BaseModel):
    """A record that fits no model (a save older than its reader expects): shown as JSON."""

    kind: Literal[StepKind.RAW] = StepKind.RAW
    data: dict[str, Any] = {}


StepData = Annotated[
    SeedStep
    | NarrationStep
    | ArcPlannerStep
    | OutcomeStep
    | TimeAwayStep
    | InterpreterStep
    | DirectorStep
    | SchedulerStep
    | ActorStep
    | AdjudicatorStep
    | CommitStep
    | WriterStep
    | ContinuityStep
    | ValidateStep
    | PromoteStep
    | AsksStep
    | ConsolidateStep
    | ChronicleStep
    | ChatStep
    | EditStep
    | KeeperStep
    | BookStep
    | EmptyStep
    | RawStep,
    Field(discriminator="kind"),
]
_STEP_DATA: TypeAdapter[StepData] = TypeAdapter(StepData)


_RECORDED = set(StepKind) - {StepKind.EMPTY, StepKind.RAW}  # the kinds a step name can have


def step_kind(name: str) -> StepKind:
    """The data kind a step records: its name, ``actor`` for ``actor:<id>``; ``raw`` for steps without a model."""
    kind = name.split(":", 1)[0]
    kind = STEP_RENAMES.get(kind, kind)
    return StepKind(kind) if kind in _RECORDED else StepKind.RAW


def step_data(name: str, data: dict) -> StepData:
    """A stored step record as the typed model for its step."""
    if not data:
        return EmptyStep()
    kind = step_kind(name)
    if kind == StepKind.RAW:
        return RawStep(data=data)
    try:
        return _STEP_DATA.validate_python({**upgrade_step(kind, data), "kind": kind})
    except ValidationError:
        return RawStep(data=data)
