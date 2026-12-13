"""The game loop's fixed vocabularies.

They are ``StrEnum``s: a member is its string value, so saves, the API and the prompts carry the same strings as
before, and a member compares equal to its value. The planner sees each one as a list of its values
(``llm.client.schema_hint``), so the member order is the order it reads them in.
"""

from enum import StrEnum

# --- the transcript ---------------------------------------------------------------------------------------------


class EntryKind(StrEnum):
    PLAYER = "player"
    PROSE = "prose"
    NARRATION = "narration"  # 0.1.0: the narrator's prose (read as prose)
    DIALOGUE = "dialogue"  # 0.1.0: an NPC's line (read as prose)
    STEP = "step"
    SYSTEM = "system"
    CHAPTER = "chapter"


# What the story consists of, for the prompts' histories; the prose passages among it (0.1.0 saves: narration).
STORY_KINDS = frozenset(
    {EntryKind.PLAYER, EntryKind.PROSE, EntryKind.NARRATION, EntryKind.DIALOGUE}
)
PROSE_KINDS = frozenset({EntryKind.PROSE, EntryKind.NARRATION})


class StepKind(StrEnum):
    """What a pipeline step records (``steps``); the step's name, apart from ``actor:<id>``."""

    SEED = "seed"
    OPENING = "opening"
    CHAPTER_OPENING = "chapter_opening"
    EPILOGUE = "epilogue"
    ARC_PLANNER = "arc_planner"
    OUTCOME = "outcome"  # 0.4.2: how the chapter ended, written from its record when it ends
    TIME_AWAY = "time_away"  # TASK-040.2: what the time away did to a place's things, on a return
    INTERPRETER = "interpreter"
    DIRECTOR = "director"
    SCHEDULER = "scheduler"
    ACTOR = "actor"
    ADJUDICATOR = "adjudicator"
    COMMIT = "commit"
    WRITER = "writer"
    CONTINUITY = "continuity"
    VALIDATE = "validate"
    PROMOTE = "promote"  # 0.4.1: a person introduced in play becomes an actor
    ASKS = "asks"  # TASK-022: the list of what each NPC has asked for, and what came of it
    CONSOLIDATE = (
        "consolidate"  # TASK-055: one character's memories of a closed scene (the record lane)
    )
    CHRONICLE = "chronicle"  # TASK-056: the facts of a turn or a closed scene (the record lane)
    CHAT = "chat"  # TASK-047: a chat game's writer call
    EDIT = "edit"  # TASK-047.8: a message of a chat game edited by the player
    KEEPER = "keeper"  # TASK-048.2: the chat's book kept after a reply
    BOOK = "book"  # TASK-048.7: an entry of the chat's book changed by the player
    EMPTY = "empty"  # nothing recorded (yet)
    RAW = "raw"  # a record that fits no model


class StepStatus(StrEnum):
    RUNNING = "running"
    DONE = "done"
    SKIPPED = "skipped"
    ERROR = "error"


class EntityKind(StrEnum):
    """What an entity of the registry is (TASK-035): one kind never matches another."""

    CHARACTER = "character"
    PLACE = "place"
    ITEM = "item"
    FACTION = "faction"


class EntitySource(StrEnum):
    """Where an entity of the registry came from."""

    CARD = "card"  # named on the card, taken by the ingestion
    PLAY = "play"  # a model named it in play, or an old save's location string (provisional)


class LinkState(StrEnum):
    """TASK-037: how a way from one place to another stands."""

    OPEN = "open"
    BLOCKED = "blocked"  # locked, sealed, jammed: known, but not passable now
    HIDDEN = "hidden"  # there, but only the planners know of it


class EventSource(StrEnum):
    """Who put an event in the ledger."""

    SEED = "seed"  # ingestion: backstory and the opening
    PLAYER = "player"
    NPC = "npc"
    GM = "gm"  # the adjudicator
    REVEAL = "reveal"  # an NPC told someone a secret


class EventScope(StrEnum):
    """TASK-058: why an event is known only to some (RES-008 §3.2). A public event is always physical."""

    PHYSICAL = "physical"  # the others could not perceive it (out of sight or hearing), or no one chose: said openly
    CONFIDENTIAL = "confidential"  # the actor chose who would know: a whisper, a word aside, a note shown to one


# --- the story's arc --------------------------------------------------------------------------------------------


class GoalEnd(StrEnum):
    """TASK-092: how a card goal is over, as the close's play-layer call marks it (``state.PlayLayer``)."""

    MET = "met"
    IMPOSSIBLE = "impossible"


class ArcState(StrEnum):
    ACTIVE = "active"
    FINALE = "finale"  # only the climax is left: pressure builds until it is reached or abandoned
    AWAITING_CHOICE = "awaiting_choice"  # the chapter ended: the player chooses to end or continue
    ENDED = "ended"


class GameMode(StrEnum):
    """TASK-047.1: how a game is played, chosen when it is created."""

    STAGED = "staged"  # the turn's stages: interpreter, director, actors, adjudicator, writer, ...
    CHAT = "chat"  # the raw chat and one writer call, built as SillyTavern builds it (``chat``)


class ActionKind(StrEnum):
    """What produced a turn (``LastAction``, replayed by a swipe)."""

    TURN = "turn"
    CHAPTER = "chapter"
    CLOSE = "close"  # TASK-116.2: the player closed the chapter (``/close-chapter``)


class ChapterChoice(StrEnum):
    END = "end"  # epilogue, then the game is over
    CONTINUE = "continue"  # plan the next chapter


class ThreadStatus(StrEnum):
    OPEN = "open"
    ADVANCED = "advanced"
    RESOLVED = "resolved"
    DROPPED = "dropped"


class MilestoneStatus(StrEnum):
    PENDING = "pending"
    ACTIVE = "active"
    REACHED = "reached"
    ABANDONED = "abandoned"


# --- what the planner answers -----------------------------------------------------------------------------------


class Feasibility(StrEnum):
    OK = "ok"
    QUESTIONABLE = "questionable"
    IMPOSSIBLE = "impossible"


class Materiality(StrEnum):
    MINOR = "minor"
    MATERIAL = "material"
    SCENE_CHANGE = "scene_change"


class Elapsed(StrEnum):
    """TASK-042.2: how much in-world time a beat takes, as the adjudicator labels it; the code gives the minutes
    (``scene_clock.STEP_MINUTES``)."""

    MOMENTS = "moments"
    MINUTES = "minutes"
    A_WHILE = "a_while"
    AN_HOUR = "an_hour"
    HOURS = "hours"
    UNTIL = "until"


class OOCRequest(StrEnum):
    """What a player's out-of-character remark asks for."""

    NONE = "none"
    END_CHAPTER = "end_chapter"
    END_SCENE = "end_scene"
    SKIP_TIME = "skip_time"
    STEER = "steer"


class AskStatus(StrEnum):
    """What came of something an NPC asked for, demanded or offered (``state.AskItem``)."""

    ANSWERED = "answered"  # someone gave the answer or did what was asked
    REFUSED = "refused"  # it was declined
    DONE = "done"  # the character got it or did it
    DROPPED = "dropped"  # the character let it go
    OPEN = "open"  # none of these yet


class PendingKind(StrEnum):
    """How the player put an act they have not done (``llm_schemas.PendingAct``, TASK-004)."""

    ANNOUNCED = "announced"  # they say they will do it ("I'll check the safe")
    CONDITIONAL = "conditional"  # they will do it if something happens ("if he lies, I leave")
    PROPOSED = "proposed"  # they propose it to others ("shall we look at the door?", "let's wait")
    ASKED = "asked"  # they ask leave for it ("may I hold it?")
    OFFERED = "offered"  # they offer it ("I can pay you tomorrow")


class BeatKind(StrEnum):
    ADVANCE = "advance"
    COMPLICATE = "complicate"
    SURPRISE = "surprise"
    BREATHER = "breather"


class Pressure(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class FinaleMove(StrEnum):
    """What a beat changes in a finale whose climax is open (the director labels it, ``director_problems`` checks)."""

    NONE = "none"  # nothing new: a demand restated, waiting
    QUESTION = "question"  # the chapter's question is put to the player (at staging, or re-framed in a new scene)
    CONSEQUENCE = (
        "consequence"  # something threatened earlier happens, or a deadline that was set runs out
    )
    OPPOSITION = (
        "opposition"  # someone with a stake acts on their own, without waiting for the player
    )
    STAKES = "stakes"  # a new fact or cost changes what the question means


class FinaleAnswer(StrEnum):
    """What the player did with the chapter's question on a finale turn (the adjudicator labels it)."""

    NONE = "none"  # not put to them yet, or they are working on it (asking, bargaining, acting toward an answer)
    DECIDED = "decided"
    REFUSED = "refused"
    DEFERRED = (
        "deferred"  # put off: asked for time, a provisional or conditional yes, changed the subject
    )


class BeatStatus(StrEnum):
    IN_PROGRESS = "in_progress"
    LANDED = "landed"
    BLOCKED = "blocked"


class ProseLength(StrEnum):
    SHORT = "short"
    MEDIUM = "medium"
    LONG = "long"


class IssueKind(StrEnum):
    """A continuity problem the editor found in the prose."""

    INVENTED_FACT = "invented_fact"
    CONTRADICTION = "contradiction"
    PLAYER_AGENCY = "player_agency"
    SECRET_LEAK = "secret_leak"  # noqa: S105 - an issue kind, not a password
    MISSING_MOMENT = "missing_moment"
    WRONG_SPEAKER = "wrong_speaker"
    POV_LEAK = "pov_leak"
    OTHER = "other"


class UnshownKind(StrEnum):
    """TASK-060: how an accepted event the player was there for fails to be in the prose."""

    ABSENT = "absent"  # nothing of it is in the prose
    ADDS = "adds"  # it states something of substance the prose does not show
    CONTRADICTS = "contradicts"  # the prose shows something incompatible with it


class Verdict(StrEnum):
    OK = "ok"
    MINOR = "minor"  # small issues, not worth a rewrite
    REWRITE = "rewrite"


# --- narration --------------------------------------------------------------------------------------------------


class Purpose(StrEnum):
    """What a passage of prose is for."""

    TURN = "turn"
    OPENING = "opening"
    CHAPTER = "chapter"  # a new chapter's opening
    EPILOGUE = "epilogue"


class ReviewMode(StrEnum):
    """When a continuity review may ask for a rewrite, in the order the reviews run."""

    ANY = "any"  # the first check: on any problem
    EDITOR = "editor"  # the re-check: only when the planner editor itself still says "rewrite"
    NONE = "none"  # the final check: never


# --- TASK-036: gauges ------------------------------------------------------------------------------------------


class GaugeDirection(StrEnum):
    DOWN = "down"
    UP = "up"


class GaugeStep(StrEnum):
    """How big a change of a gauge is: the adjudicator labels it, the gauge's definition gives the amount."""

    SMALL = "small"
    MODERATE = "moderate"
    MAJOR = "major"


class GaugeSource(StrEnum):
    """Who wrote a change of a gauge (``gauges.write``, the one write path)."""

    START = "start"  # the value the game starts with (ingestion)
    ADJUDICATOR = "adjudicator"  # a labelled step, with this turn's accepted event as its cause
    PLAYER = "player"  # the player's edit
    REMOVED = "removed"  # the player removed the gauge
    PLAYED = "played"  # TASK-045: no change: an accepted event played what the gauge's floor means (its cause)


# The milestones the story still works towards.
OPEN_MILESTONES = frozenset({MilestoneStatus.PENDING, MilestoneStatus.ACTIVE})
