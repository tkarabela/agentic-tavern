"""A game as it is saved: its world, the transcript with every step's record, and the ledger.

Older saves are brought to this shape when they are read (``migrations``); the models here only
describe the current one."""

from collections.abc import Callable
from typing import Literal

from pydantic import Field, PrivateAttr, SerializationInfo, field_serializer

from agentic_tavern.cards import NormalizedCard
from agentic_tavern.chat.book import Book
from agentic_tavern.llm.trace import LLMCall
from agentic_tavern.models import (
    BaseModel,
    CardCalendar,
    CharacterRecord,
    DirectorArc,
    GaugeThreshold,
    PlayerProfile,
    SceneSnapshot,
    SessionState,
    Thread,
    _f,
)

from .enums import (
    ActionKind,
    ArcState,
    AskStatus,
    BeatKind,
    BeatStatus,
    ChapterChoice,
    EntityKind,
    EntitySource,
    EntryKind,
    EventScope,
    EventSource,
    GameMode,
    GaugeDirection,
    GaugeSource,
    GaugeStep,
    GoalEnd,
    LinkState,
    MilestoneStatus,
    Pressure,
    StepStatus,
    ThreadStatus,
    UnshownKind,
)
from .llm_schemas import (
    BeatCandidate,
    CarriedItem,
    FinaleRead,
    PendingAct,
    PlannedEntry,
    StoryDirection,
)

# The version a game was last played with; ``migrations`` upgrades saves of older ones when they are read.
VERSION = "0.6.25"


class PlaceLink(BaseModel):
    """TASK-037: a way from a place to another, and how it stands."""

    to: str  # the other place's id
    state: LinkState = LinkState.OPEN
    how: str = ""  # 'the ladder up', 'the inner hatch'; empty: plain


class Entity(BaseModel):
    """TASK-035: one place, thing or faction of the story, with every name it goes by. Characters are entities by
    their ids (``ids.cast``) and are not repeated here."""

    id: str  # 'p3' a place, 'i2' an item (a carried item keeps its id), 'f1' a faction
    kind: EntityKind
    name: str  # short: "the Standing Stone, common room"
    aliases: list[
        str
    ] = []  # other names it was written under; the cascade matches them exactly (``entities.key``)
    description: str = ""  # the line a viewer who does not know the name gets (RES-010.F3)
    source: EntitySource = EntitySource.PLAY
    first_turn: int = 0
    last_turn: int = (
        0  # the last turn it was named or the scene was in it (the prompts list the recent ones)
    )
    # --- TASK-037: a place's record (empty for the other kinds) ---
    parent_id: str = ""  # the place it is part of (the galley is on Deck 2)
    note: str = ""  # what the planners alone are told of it (the card's secret about it)
    links: list[
        PlaceLink
    ] = []  # the ways from it to other places; a parent and its parts need none
    thing_ids: list[str] = []  # the things in it, in their order: each item is in one place at most
    visited_turn: int = -1  # the last turn the scene was in it (-1: never)
    previous_visit: int = (
        -1
    )  # the last turn it was played before the scene's present stay in it (-1: none)
    arrived_turn: int = (
        -1
    )  # TASK-040.2: the turn the scene's present stay in it began (-1: none known)
    left_minute: int = (
        -1
    )  # TASK-040.1: the clock's minute when the scene last left it (-1: never, or unknown)
    away_minutes: int = -1  # TASK-040.1: how long it was left before the present stay (-1: unknown)
    # TASK-040.2: the things the adjudicator's list named on the turn the scene arrived here; the scene has them as
    # they are now, so the time away leaves them alone (rung 3: a mare listed at the door, then 'ridden out')
    listed_ids: list[str] = []
    # --- TASK-037: a thing's end; it is in a place (``thing_ids``), carried (``GameWorld.inventory``) or gone ---
    gone: str = ""  # why it is in no place and not carried: 'left out at turn 12', 'used up'


class GaugeDef(BaseModel):
    """TASK-036: a number the game keeps (O₂ on The Orison), declared at ingestion from the card's status line."""

    id: str  # 'o2', 'hull'
    label: str  # as the card's status line writes it: 'O₂'
    unit: str = ""
    minimum: int = 0
    maximum: int = 100
    measures: str = ""  # what it is in the story, for a viewer who does not know the label
    driver: str = ""  # the card's own rule, word for word ('Oxygen falls when MARGUERITE is displeased.'); '' none
    direction: GaugeDirection | None = None  # which way the driver moves it; None without a driver
    thresholds: list[
        GaugeThreshold
    ] = []  # where it starts to matter, the last at the floor (with a driver only)
    perceived_by: list[
        str
    ] = []  # the character ids who can read the number; empty: everyone present
    removed: bool = False  # the player removed it: it is no longer kept, shown or moved


class GaugeChange(BaseModel):
    """TASK-036: one entry of a gauge's log; the value is a fold over the log (``gauges.value``). TASK-045: an entry
    ``played`` changes nothing: it records the accepted event that played what the gauge's floor means."""

    gauge_id: str
    turn: int
    source: GaugeSource
    set_to: int | None = (
        None  # an absolute value (the start, a player's edit); else ``delta`` is added
    )
    delta: int = 0  # as applied, after the clamp
    step: GaugeStep | None = None
    event_id: str = ""  # the ledger event that caused it ('T12.2')
    cause: str = ""  # that event's description, or the player's note
    clamped: bool = False  # the clamp cut it at the gauge's range or the turn's cap


class Gauges(BaseModel):
    """TASK-036: the game's gauges, the card's status line they are shown in, and the card's sentences about it
    (which the engine's prompts leave out of the card's style directives: the engine writes the line)."""

    format: str = ""
    defs: list[GaugeDef] = []
    card_sentences: list[str] = []


class EventRecord(BaseModel):
    id: str
    turn: int = 0
    scene: int = 0
    location: str = ""  # the place's name when it happened
    place_id: str = ""  # TASK-035: the place's id (empty in saves from before)
    actor_ids: list[str] = []
    description: str = ""
    witness_ids: list[str] = []
    public: bool = True
    source: EventSource = EventSource.GM
    # TASK-058: physical (the others could not perceive it) or confidential (the actor chose who would know); a public
    # event is always physical. Saves from before carry only the player's whispers as confidential (migrations.py)
    scope: EventScope = EventScope.PHYSICAL


class StruckEvent(BaseModel):
    """TASK-060: an accepted event the player was there for that the prose does not show in full (the continuity review
    named it). With ``shown`` the ledger's event was corrected to that text; without, it was struck from the ledger and
    every character's knowledge. ``event`` is the event as the adjudicator wrote it, kept for the record; no role is
    shown it."""

    event: EventRecord
    kind: UnshownKind = UnshownKind.ADDS
    quote: str = ""  # the event's words the prose does not show
    shown: str = ""  # the corrected text now in the ledger; empty: the event was struck
    knowers: list[str] = []  # who knew it before it was struck (``game.knowledge``)


class MemoryRecord(BaseModel):
    """TASK-055: what a character carries from a closed scene, written by the record lane from the events it knew of
    that scene and checked in code (``memory``). Keyed by the scene and its source events, in the save's memory log."""

    id: str  # 'M3.katya.1': the scene, the character, the memory's number
    character_id: str
    scene: int  # the scene it is a memory of
    turn: int  # the turn that scene closed on
    text: str
    importance: int = 5  # 1 to 10
    source_event_ids: list[
        str
    ] = []  # the ledger events it rests on: every one known to the character
    about: list[str] = []  # the people it is about (character ids, 'player')
    claim_by: str = (
        ""  # it rests on what this person said, unconfirmed; empty: it is what the character saw
    )


class DroppedMemory(BaseModel):
    """TASK-055: a memory the lane's checks refused after the repair, kept with the reasons (never shown to a role)."""

    character_id: str
    scene: int
    turn: int
    text: str
    source_event_ids: list[str] = []
    reasons: list[str] = []


class FactRecord(BaseModel):
    """TASK-056 (RES-006 §6): one lasting fact an accepted event established, written by the record lane's chronicler
    and checked in code (``facts``). The log is in the save, appended to in ledger order and keyed by the event, so undo,
    swipes and forks cut it with the state. Who holds it is never stored: it is whoever knows ``event_id``
    (``game.knowledge``), so a character who missed the event that ends or replaces it still holds this version."""

    id: str  # 'F12.3': the turn of its event, then its number in the log of that turn
    subject_id: str = ""  # a character id, 'player', or a registry id; empty: ``subject_name`` (not in the registry)
    subject_name: str = ""
    predicate: str  # one of ``facts.PREDICATES``
    object_id: str = ""  # for the predicates that take one
    value: str = ""  # the detail: names, numbers and codes as the event has them
    text: str = ""  # the fact as one line, written in code from the fields above
    valid_from: int = 0  # the turn of its event
    valid_to: int | None = (
        None  # the turn a later fact replaced it or an event ended it; None: it holds
    )
    closed_by: str = ""  # the id of that fact
    event_id: str  # the ledger event that established it
    kind: Literal["established", "claim", "ends"] = (
        "established"  # 'ends': it records the end of earlier facts
    )
    speaker: str = ""  # a claim's speaker
    provenance: Literal["saw", "told_by", "inferred"] = "saw"  # how its holders came to it


class RefusedFact(BaseModel):
    """TASK-056: a fact of the chronicler's answer that code refused after the retry, kept with the reason (never shown
    to a role)."""

    turn: int
    unit: str  # 't12' or 's3': the span of play it was read from
    raw: dict = {}
    reason: str = ""


class NPCRuntime(BaseModel):
    mood: str = ""
    current_intent: str = ""
    stance_toward_player: str = ""
    last_spoke_turn: int = -1
    # --- 0.4.1: people introduced in play (``GameWorld.extras``) ---
    seen_turns: list[int] = []  # turns they acted or spoke in (promotion to an actor counts these)
    promotion_failed_turn: int = -1
    # --- TASK-116.3: a person the player added (``/add-character``) ---
    added_turn: int = -1  # the turn after which they were added; -1: not added by the player
    whereabouts: str = ""  # where they were when added, out of the story's sight
    # --- TASK-120: their way in (``handoff``) ---
    entry_held_chapter: int = 0  # the chapter whose plan held them (0: never held)
    entry_played_turn: int = (
        -1
    )  # the turn the director's chosen beat played their way in (-1: not yet)
    entry_passed: list[
        int
    ] = []  # the turns of the director's calls that passed them over while they were due


class AskItem(BaseModel):
    """TASK-022: something an NPC asked for, demanded or offered, and what came of it (``stages.asks``)."""

    what: str
    first_turn: int
    times_since: int = 0  # how many more times it was put since
    status: AskStatus = AskStatus.OPEN
    outcome: str = ""


class ClockStep(BaseModel):
    """TASK-042.1: one advance of the scene's clock, by the turn and what caused it."""

    turn: int
    minutes: int  # what the clock moved by (after the rules held it back)
    step: str = ""  # as labelled: 'a_while', 'until dawn', 'default (material)', "chapter: 'two days later'"
    by: str = ""  # 'adjudicator', 'default', 'player' (their wait, rest, sleep or skip), 'chapter', 'start'
    held: int = (
        0  # the minutes the rules held back: the night's end without the player's skip, or the cap
    )
    # TASK-046.1: the step ran on past the end of the night without the player's skip, so the day did not turn (a
    # scene played through dawn); False on every step of an older save, where no such step could cross it
    night: bool = False


class Appointment(BaseModel):
    """TASK-042.4: a time set in the story (a meeting, the start of an event, a countdown), held on the clock."""

    id: str  # 'a1'
    what: str
    at: int  # the clock's minute it is set for (``SceneClock``); for a time in words, the minute it was set
    # TASK-090: the time as the story set it, when the clock cannot place it ('tonight, after the fan-sign', 'the
    # twenty-fifth'); empty for a time on the clock
    words: str = ""
    set_turn: int = 0
    done_turn: int = -1  # the turn it was kept, called off or passed (-1: still ahead or running)
    due_turn: int = -1  # TASK-065.1: the turn the clock reached it (-1: not yet)


class SceneClock(BaseModel):
    """TASK-042: the scene's time as engine state. Its minutes count from midnight of the day the game opened on;
    the time now is the opening's minute plus every step (``scene_clock.now``), so undo, swipes and forks, which
    restore the state, cut it at their turn. It never goes back. ``scene.time`` is rendered from it."""

    start: int = 0  # the opening's minute of the day
    precision: str = (
        "part"  # time_labels.Precision: how the label gives the time, fixed for the game
    )
    style: str = ""  # how a clock time in digits is written ('24', '024', 'p.m.', 'PM')
    approximate: bool = (
        False  # the opening named no time: the start is a guess from its part of the day or none
    )
    opening: str = (
        ""  # the opening's label as written (kept while the rendered label would say the same)
    )
    weekday: int = -1  # the weekday of the opening day (0 = Monday) when the opening named one
    era: str = ""  # 'November 1927': kept on every label
    first_day: int = 0  # TASK-034: the calendar's day the clock's first day is
    scene_start: int = 0  # the clock's minute when the present scene began
    steps: list[ClockStep] = []
    shown: str = ""  # the label last rendered
    appointments: list[Appointment] = []


class PendingRecord(PendingAct):
    """TASK-004: an open act of the player's, kept from the turn it was put (``GameWorld.pending_acts``)."""

    turn: int = 0


# TASK-066: what a save keeps of a step's record (``StepInfo.data``), by step name; the whole record is in the trace
# file. These are the parts the engine reads back from a loaded state: the adjudicator's scene_update
# (``planner_checks._seen_text``) and its beat sheet's closing_hook (``prompts.hook_motifs``; "gm" before 0.2), the
# seed's models (``replay.recorded_models``). The player's edits, book changes and "Make actor" requests are kept
# whole (``replay.actions``); they are small. Any other step keeps none of its record.
_KEPT_PATHS: dict[str, tuple[tuple[str, ...], ...]] = {
    "adjudicator": (("scene_update",), ("beat_sheet", "closing_hook")),
    "gm": (("scene_update",), ("beat_sheet", "closing_hook")),
    "seed": (("models",),),
}
_KEPT_WHOLE = frozenset({"edit", "book", "promote"})


def kept_data(name: str, data: dict) -> dict:
    """The part of a step's record a save keeps (see ``_KEPT_PATHS``)."""
    kind = name.split(":", 1)[0]
    if kind in _KEPT_WHOLE:
        return data
    out: dict = {}
    for path in _KEPT_PATHS.get(kind, ()):
        value: object = data
        for key in path:
            value = value.get(key) if isinstance(value, dict) else None
        if value is None:
            continue
        into = out
        for key in path[:-1]:
            into = into.setdefault(key, {})
        into[path[-1]] = value
    return out


class StepInfo(BaseModel):
    name: str
    title: str = ""
    status: StepStatus = StepStatus.RUNNING
    summary: str = ""
    # the step's record. TASK-066: once ``data_in_trace``, the whole record is in the turn's trace file, on the
    # step's line (``trace``), and saves keep only ``kept_data`` of it; a step read from a save holds only that part
    # (``data_cut``), and ``storage.traces.data`` reads the whole one. Saves from before keep it whole here.
    data: dict = {}
    data_in_trace: bool = False
    # in memory only: a hash of the record as this process last wrote it to the trace file (None: not written here)
    data_saved: int | None = Field(default=None, exclude=True)
    # the step's LLM calls, in memory only: saves keep them in the game's trace files (``storage.traces``), under
    # the key ``trace``; ``call_count`` says how many there are. Saves from before 0.4.1 have them here instead.
    calls: list[LLMCall] = Field(default=[], exclude=True)
    trace: str = ""
    call_count: int = 0
    seconds: float | None = None

    @property
    def data_cut(self) -> bool:
        """Only the kept part of the record is here (the step was read from a save); the whole one is in the trace."""
        return self.data_in_trace and self.data_saved is None

    @field_serializer("data")
    def _saved_data(self, data: dict, info: SerializationInfo) -> dict:
        """A save (``context={"save": True}``) writes only the kept part of a record that is in the trace file."""
        if self.data_in_trace and isinstance(info.context, dict) and info.context.get("save"):
            return kept_data(self.name, data)
        return data


class Entry(BaseModel):
    id: int
    seq: int
    turn: int
    scene: int = 0
    kind: EntryKind
    speaker_id: str = ""
    speaker_ids: list[str] = _f("prose: characters who speak or act in it", [])
    prompt: str = (
        ""  # prose: the exact final user message the writer answered (replayed in later histories)
    )
    streaming: bool = False
    text: str = ""
    mood: str = ""
    audience: list[str] = _f("ids (incl. 'player') who perceived this entry", [])
    perceived: dict[str, str] = {}  # player entries (0.3.1+): what each NPC perceived of the input
    step: StepInfo | None = None


class ArcRevision(BaseModel):
    turn: int
    reason: str
    replaced_milestones: list[str] = []


class Chapter(BaseModel):
    number: int
    title: str = ""
    summary: str = ""
    ending: str = ""
    arc: DirectorArc = Field(default_factory=DirectorArc)
    milestone_status: dict[str, MilestoneStatus] = {}
    # TASK-089: with the fact store off, the set times, deadlines, standing terms and promises still open as it ended
    open_terms: list[str] = []


class LastAction(BaseModel):
    kind: ActionKind = ActionKind.TURN
    text: str = ""  # turn: the player's input
    choice: ChapterChoice | Literal[""] = ""  # chapter: what the player chose; a turn has none


class ChatState(BaseModel):
    """TASK-047.2: what a chat game plays from: the card's own text and the persona's, kept from its start. The chat is
    the transcript's player and prose entries."""

    card: NormalizedCard
    persona: str = ""  # the persona's text, as ``{{persona}}`` reads it
    cut: int = 0  # TASK-047.6: the chat's oldest messages the last request left out to fit the cap
    book: Book = Field(default_factory=Book)  # TASK-048: the book of people, places and things


class KeptChoice(BaseModel):
    """TASK-096: a choice the player made, as the direction call wrote it at the close of its chapter. The engine keeps
    it as written: no later call rewrites, reorders or drops it (only ``prompts.capped_choices`` leaves it out)."""

    chapter: int
    choice: str


class CameOut(BaseModel):
    """TASK-121.3: a thing that came out or was done in a chapter (a truth told, a secret out, a person met, a thing
    found, built, read out, paid or ruled), as the close's own call wrote it. Kept as written, like ``KeptChoice``: no
    later call rewrites it (only ``prompts.capped_came_out`` leaves it out). The arc planner reads them so that no
    milestone asks for one again (TASK-121: 20 of 42 later closes planned something already out or done)."""

    chapter: int
    text: str


class SecretMark(BaseModel):
    """TASK-092: a card secret the story has let out: who knows it now (a character id, ``PLAYER_ID`` for the player,
    or the story's own words for a group the cast has no id for) and from which turn. The keeper is never listed."""

    known_by: dict[str, int] = {}


class GoalMark(BaseModel):
    """TASK-092: a card goal the story has met or made impossible, and the turn that shows it."""

    how: GoalEnd
    turn: int


class PlayLayer(BaseModel):
    """TASK-092: the play layer over the card's goals and secrets, which are never written after ingestion or
    promotion. Keyed by the item's id by its place in the record (``play_layer.goal_items``, ``secret_items``):
    'ruth_abara.G2', 'ruth_abara.S1'. Marked at each close (``story.marked_play_layer``); a mark is never taken back,
    and a secret's later close only adds who knows it. The arc planner, the director and the continuity check read
    it; the actor does not."""

    secrets: dict[str, SecretMark] = {}
    goals: dict[str, GoalMark] = {}


class GameWorld(BaseModel):
    """Everything about a game except its ingested base and its transcript: what clients see as its world."""

    game_id: str
    title: str = ""
    created_at: str = ""
    card_id: str
    run_id: str
    player: PlayerProfile
    card_first_mes: str = ""  # the chosen opening's text (the writer's flavour sample)
    greeting: int = 0  # 0.3.3: the card's opening (0 = first_mes, n = alternate_greetings[n - 1])
    epoch: int = 0  # bumped on undo so clients know to reload
    turn: int = 0
    seq: int = 0
    scene: SceneSnapshot = Field(default_factory=SceneSnapshot)
    scene_index: int = 0
    scene_summaries: list[str] = []
    thread_status: dict[str, ThreadStatus] = {}
    milestone_status: dict[str, MilestoneStatus] = {}
    arc: DirectorArc = Field(default_factory=DirectorArc)
    arc_revisions: list[ArcRevision] = []
    # TASK-091: the direction above the chapters, the newest version (written at each close; None before the first).
    # Earlier versions are in the trace only. Planner state: the debug panels show it, the player's view does not
    direction: StoryDirection | None = None
    # TASK-096: the choices made, by chapter, as each close's direction call wrote them; read by the next direction
    # call and its choice check. Planner state, like the direction
    kept_choices: list[KeptChoice] = []
    # TASK-121.3: what came out or was done, by chapter, as each close wrote it; read by the arc planner. Planner
    # state, like the choices
    came_out: list[CameOut] = []
    # TASK-092: the card's secrets now out and goals now over, marked at each close (``PlayLayer``). Planner state
    play_layer: PlayLayer = Field(default_factory=PlayLayer)
    # TASK-120.1: the ways in the chapter's plan gave the people the player added who were waiting at its close
    # (``handoff``). Planner state
    planned_entries: list[PlannedEntry] = []
    current_beat: BeatCandidate | None = None
    actor_directions: dict[str, str] = {}
    ledger: list[EventRecord] = []
    knowledge: dict[str, list[str]] = {}
    struck_events: list[
        StruckEvent
    ] = []  # TASK-060: out of the ledger and knowledge, kept for the record
    npc_state: dict[str, NPCRuntime] = {}
    force_director: bool = True
    last_director_turn: int = -100
    last_milestone_turn: int = 0
    # --- 0.2.0: pacing, prose, chapters ---
    version: str = VERSION  # saves from before 0.2.0 have none (0.1.0)
    threads: list[Thread] = []
    # TASK-065.4: the turn an answer last moved each thread (or it was added), and the threads shelved (``threads``)
    thread_moved: dict[str, int] = {}
    shelved_threads: list[str] = []
    turn_summaries: dict[int, str] = {}
    scene_start_turn: int = 0
    last_advance_turn: int = 0
    beat_status: BeatStatus = BeatStatus.IN_PROGRESS
    beat_history: list[BeatKind] = []  # kinds of the beats chosen so far
    used_surprise_ids: list[str] = []
    avoid_phrases: list[str] = []
    chapter: int = 1
    chapter_title: str = ""
    chapters: list[Chapter] = []
    arc_state: ArcState = ArcState.ACTIVE
    finale_ending: str = ""  # how the chapter's central question resolved (empty until it does)
    finale_turn: int = 0  # the turn the finale began
    finale_staged: bool = False  # the director has staged the finale
    climax_restaged_turn: int = (
        0  # the turn the director last restaged the climax in the present (0: it did not)
    )
    climax_resolved_turn: int = (
        0  # the turn the climax was reached or abandoned in the finale (0: still open)
    )
    climax_answers: list[str] = Field(
        default_factory=list
    )  # the answers the restaged climax was put with, each an act (empty: not restaged)
    climax_location: str = ""  # the place id where the climax was last staged or re-framed (a move elsewhere re-frames it)
    climax_put_turn: int = (
        0  # the turn the director last staged or restaged the question (0: not yet)
    )
    finale_reads: dict[
        int, FinaleRead
    ] = {}  # the player's answers to the open climax by turn, read on each finale turn (none left out)
    chapter_first_scene: int = 0  # index into scene_summaries where the current chapter starts
    # --- 0.3.0: player-led pacing, OOC requests, inventory, swipes ---
    pressure_history: list[Pressure] = []  # pressure of the beats chosen so far
    last_arc_turn: int = (
        0  # last turn a milestone or thread moved (last_advance_turn: anything consequential)
    )
    ooc_notes: list[str] = []  # the player's standing out-of-character wishes
    ooc_scene_notes: list[
        str
    ] = []  # 0.4.1: OOC remarks about the present moment, dropped when the scene ends
    # TASK-020: a wish to slow down or stay with a moment; it holds the arc's pressure and the finale until the
    # player's own input moves on, whatever closes the scene meanwhile
    ooc_hold: str = ""
    ooc_hold_turn: int = 0  # the turn the hold was asked for
    pending_ooc: str = ""  # an OOC request (end_scene / skip_time) whose effect the next director call must respect
    inventory: list[
        CarriedItem
    ] = []  # what the player carries (0.4.1: with ids and momentary states)
    last_action: LastAction | None = None  # what produced the current turn (replayed by a swipe)
    swipe_index: int = 0
    swipe_count: int = 1
    busy: bool = False
    current_step: str = ""
    # --- 0.3.1 ---
    beat_turn: int = 0  # turn the current beat was chosen
    chapter_first_beat: int = 0  # index into pressure_history where the current chapter starts
    # --- 0.4.1 ---
    # people the story introduced (not on the card), in order: role 'mentioned' = voiced by the adjudicator,
    # 'secondary' = promoted to an actor. The cast is the base's characters followed by these (``ids.cast``).
    extras: list[CharacterRecord] = []
    # --- 0.4.2: chapter pacing ---
    chapter_start_turn: int = 0  # the turn the current chapter opened (its budget counts from here)
    milestone_active_since: dict[
        str, int
    ] = {}  # milestone id -> the turn it was last marked active (in view)
    # --- TASK-042: the scene's clock (``scene_clock``), from which ``scene.time`` is rendered; None only in a save
    # from before it, until it is read (``scene_clock.ensure``) ---
    clock: SceneClock | None = None
    # --- TASK-022: what each NPC has asked for, and what came of it (``stages.asks``), shown to its actor and the
    # director so a settled point is not put again ---
    asks: dict[
        str, list[AskItem]
    ] = {}  # character id -> items, the most recent or most pressed first
    asks_turn: int = -1  # the turn the list was last built at (-1: never)
    asks_failed_turn: int = -1  # the turn its last build failed (-1: never)
    asks_due: bool = (
        False  # TASK-084: a build is queued for the record lane (``stages.asks.queue``)
    )
    # --- TASK-004: what the player announced, made conditional, proposed, asked or offered and has not done; the
    # adjudicator may not carry it out for them (set by the interpreter, cleared when the scene closes) ---
    pending_acts: list[PendingRecord] = []
    # --- TASK-034: the card's calendar (``calendar``), its days with their events, and which day it is; None on a
    # card that states none, and in a game started before it, which plays as it did ---
    calendar: CardCalendar | None = None
    calendar_day: int = 0  # today: an index into calendar.days
    calendar_played: dict[str, int] = {}  # the calendar's events played, by id ('d2e1') -> the turn
    # --- TASK-035: the entity registry: every place, thing and faction with its aliases (``entities``), and the ids
    # merged into another (old id -> the id it became), so an id a model saw before the merge still resolves ---
    entities: list[Entity] = []
    entity_merges: dict[str, str] = {}
    # --- TASK-037: where each character was last in the scene (character id -> place id), so one added elsewhere
    # comes in by an entrance and the planners are shown who was left in a place ---
    last_seen: dict[str, str] = {}
    # --- TASK-122: the present people who are heard through a call, a hail, a comm or a screen and are not here in
    # body (character id -> how), until they arrive, go off the line or the scene ends (``on_line``) ---
    on_line: dict[str, str] = {}
    # --- TASK-036: the card's gauges and their log (``gauges``); None on a card that states none, and in a game
    # started before it, which plays as it did. ``gauge_alerts``: thresholds crossed since the director last ran
    gauges: Gauges | None = None
    gauge_log: list[GaugeChange] = []
    gauge_alerts: list[str] = []
    # --- TASK-047: the mode the game is played in, and a chat game's card and persona (None in a staged game) ---
    mode: GameMode = GameMode.STAGED
    chat: ChatState | None = None
    # --- TASK-055: the record lane (``record_lane``): the closed scenes whose record work is still to run, in order,
    # and the memory log it writes (``memory``), with the memories its checks dropped; empty in older saves ---
    record_due: list[int] = []
    memories: list[MemoryRecord] = []
    dropped_memories: list[DroppedMemory] = []
    # --- TASK-056: the fact store (``facts``): the turns whose facts are still to read (``[facts] cadence = "turn"``;
    # a scene's go in ``record_due``), the fact log and what its checks refused; empty in older saves. TASK-062: the
    # queue holds unit keys ('t12', the opening's 'o0', a promotion's 'b:<cid>'; an older save's turn numbers are read
    # as 't<n>'), and ``seed_facts_queued`` says the seed events' facts have been queued (False in an older save) ---
    facts_due: list[str] = []
    seed_facts_queued: bool = False
    facts: list[FactRecord] = []
    refused_facts: list[RefusedFact] = []

    @property
    def scene_turns(self) -> int:
        return self.turn - self.scene_start_turn


class GameState(GameWorld):
    """A saved game: its world, the ingested session it started from, and the transcript."""

    base: SessionState
    transcript: list[Entry] = []
    _on_change: Callable[[], object] | None = PrivateAttr(default=None)

    def follow(self, on_change: Callable[[], object] | None) -> None:
        """Have ``on_change`` called at every change clients should see (see ``touch``)."""
        self._on_change = on_change

    def touch(self) -> int:
        """Count a change clients should see (an entry added or updated); returns the new sequence number."""
        self.seq += 1
        if self._on_change is not None:
            self._on_change()
        return self.seq
