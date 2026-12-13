"""Request and response bodies of the HTTP API: the contract the GUI is built against (see ``openapi.json``).

Responses reuse the domain models where the GUI shows them as they are. ``GameView.world`` is typed as
``GameWorld``, so the transcript and the ingested base inside a ``GameState`` never go out with it. Transcript
entries go out as ``EntryView``: what the game view shows, in the current shape whatever version saved them.
"""

from typing import Any, Literal

from pydantic import BaseModel as _PydanticBaseModel
from pydantic import ConfigDict, Field

from agentic_tavern.cards import NormalizedCard
from agentic_tavern.game.enums import ChapterChoice, EntryKind, GameMode, StepStatus
from agentic_tavern.game.readout import Readout
from agentic_tavern.game.state import Entry, GameWorld, StepInfo
from agentic_tavern.game.steps import StepData, step_data
from agentic_tavern.llm.status import ModelsInfo, RolesStatus
from agentic_tavern.llm.trace import LLMCall
from agentic_tavern.models import (
    CardAnalysis,
    CharacterRecord,
    PlayerIntegration,
    PlayerProfile,
    SessionState,
    Thread,
)


class BaseModel(_PydanticBaseModel):
    # responses always contain every field: defaulted fields are required in response schemas
    model_config = ConfigDict(json_schema_serialization_defaults_required=True)


class ErrorDetail(BaseModel):
    detail: str


# --- cards and models ---------------------------------------------------------------------------------------


class CardSummary(BaseModel):
    card_id: str
    name: str
    source_file: str
    spec: str
    tags: list[str]
    total_chars: int
    avatar: bool  # the card is a PNG, so /api/cards/{card_id}/avatar serves its image
    greetings: int  # number of openings: the first message plus the alternate greetings


class CardList(BaseModel):
    cards: list[CardSummary]
    errors: dict[str, str]  # file name -> why it could not be parsed


class RawCard(_PydanticBaseModel):
    """TASK-104.3: a card's JSON as SillyTavern stores it, in the V2 shape; every field it has is kept, those the
    engine does not read included (``data.extensions``, a V3 card's own fields)."""

    model_config = ConfigDict(extra="allow")

    spec: str = "chara_card_v2"
    spec_version: str = "2.0"
    data: dict[str, Any]


class CardSaved(BaseModel):
    """TASK-104.3: a card written; its id changes with its content."""

    card_id: str
    card: CardSummary


class CardDeleted(BaseModel):
    deleted: str


class CardDetail(NormalizedCard):
    counts: dict[str, int] = Field(serialization_alias="char_counts")  # characters per card field


class ModelsStatus(BaseModel):
    roles: RolesStatus
    models: ModelsInfo


# --- players, runs, ingestion -------------------------------------------------------------------------------


class PlayerEntry(BaseModel):
    slug: str
    profile: PlayerProfile
    updated: float  # file mtime, seconds since the epoch
    portrait: bool  # GET /api/players/{slug}/portrait serves the player's image


class PlayerSaved(BaseModel):
    slug: str


class PlayerDeleted(BaseModel):
    deleted: str


class PortraitSaved(BaseModel):
    slug: str  # the player whose portrait was set or removed


class IngestRequest(BaseModel):
    player: PlayerProfile
    card_ids: list[str] | None = None  # default: every card
    force_refresh: bool = False
    run_id: str | None = (
        None  # add to this run if it was ingested for the same player; else a new run starts
    )
    player_slug: str | None = (
        None  # the saved player whose portrait the run (and its games) should show
    )


class IngestStarted(BaseModel):
    job_id: str
    run_id: str
    added_to_run: bool


class JobStatus(BaseModel):
    job_id: str
    run_id: str  # "" for a preparation (TASK-104.1)
    done: bool
    error: str | None
    cancelled: bool  # TASK-104.2: stopped by POST /api/jobs/{job_id}/cancel
    states: list[SessionState]


class PrepareRequest(BaseModel):
    """TASK-104.1: get a card ready for a game of a saved player: ingestion's step 1 (the card alone) and step 2 (the
    player and the opening), each taken from its cache when it was run before."""

    card_id: str
    player: str  # the saved player's slug
    greeting: int = 0  # the card's opening: 0 = first message, n = alternate greeting n
    force_refresh: bool = False  # run both steps again


class PreparedEntry(BaseModel):
    """TASK-104.1: a card prepared for a player and an opening (ingestion's step 2, cached)."""

    card_id: str
    player_key: str  # a hash of the player's profile: an edited player is prepared again
    player_name: str
    greeting: int
    ok: bool  # complete: a game can start from it
    updated: float  # file mtime, seconds since the epoch
    edited: bool  # TASK-117.2: edited on the card screen


class StepEdits(BaseModel):
    """TASK-117.1: a card's step 1 as edited on the card screen."""

    prompt_version: str  # the prompts' version it was edited on
    edited_at: float  # seconds since the epoch
    problem: str  # why it is not used (it no longer reads as the models: the analysis is ingestion's); "": it is


class CardAnalysisView(BaseModel):
    """TASK-104.1: ingestion's step 1 of a card (it reads the card alone), as cached."""

    analysis: CardAnalysis
    characters: list[CharacterRecord]
    trace: list[LLMCall]
    edited: StepEdits | None = (
        None  # TASK-117.1: edited on the card screen (None: as ingestion made it)
    )
    warnings: list[str] = []  # TASK-117.1: what ingestion's checks find in it


class AnalysisSaved(BaseModel):
    """TASK-117.1: a card's step 1 saved as edited."""

    analysis: CardAnalysisView
    prepared_removed: (
        int  # the card's step 2 entries removed: they were built on the step 1 it replaces
    )


class EditsDiscarded(BaseModel):
    """TASK-117: a step's edits dropped."""

    discarded: bool  # False: there were none
    prepared_removed: int  # step 1: the card's step 2 entries removed with them


class EditRefused(BaseModel):
    """TASK-117: an edit that ingestion's checks refuse; nothing was written."""

    detail: str
    problems: list[str]


class RunSummary(BaseModel):
    run_id: str
    player_name: str
    player: PlayerProfile
    cards: int


class RunDetail(BaseModel):
    run_id: str
    player: PlayerProfile
    states: list[SessionState]


# --- games --------------------------------------------------------------------------------------------------


class NewGame(BaseModel):
    # the ingestion run of a staged game (the harness); without one, the card as prepared for ``player``
    # (POST /api/prepare, TASK-104.1). A chat game may take its player from the run
    run_id: str = ""
    card_id: str
    greeting: int = 0  # the card's opening: 0 = first message, n = alternate greeting n
    mode: GameMode | None = None  # TASK-047: staged or chat; default [game] mode
    player: str = ""  # the saved player (slug) who plays it, when there is no run


class EditRequest(BaseModel):
    text: str


class EditResult(BaseModel):
    entry_id: int


class TurnRequest(BaseModel):
    text: str


class ChapterRequest(BaseModel):
    choice: ChapterChoice  # epilogue and end, or plan the next chapter


class SwipeRequest(BaseModel):
    index: int


class CommandRequest(BaseModel):
    """TASK-116.1: a slash command as the player typed it ('/close-chapter', '/add-character <description>')."""

    text: str


class CommandInfo(BaseModel):
    """TASK-116.1: a slash command the player can give in a staged game."""

    name: str  # without the slash
    arg: str  # what follows it ('' for nothing)
    help: str


class MakeActorRequest(BaseModel):
    brief: str = ""  # the player's description of the person: canon (traits, past, ties); empty: from the story


class BookEdit(BaseModel):
    """TASK-048.7: the player's change to an entry of a chat game's book; only the fields given change. A change
    to the name or the text locks the entry against the keeper unless ``locked`` is given too."""

    name: str | None = None
    kind: str | None = None
    aliases: list[str] | None = None
    about: str | None = None
    where: str | None = None
    lately: str | None = None
    status: str | None = None
    pinned: bool | None = None
    locked: bool | None = None
    deleted: bool | None = None


class GaugeEdit(BaseModel):
    """TASK-036: the player's edit of one of the card's gauges."""

    value: int | None = None  # the new value (clamped to the gauge's range); None: remove the gauge
    note: str = ""  # why, for the record


class GaugeEdited(BaseModel):
    change: str  # what changed, as the transcript records it


class ForkRequest(BaseModel):
    turn: int | None = None  # fork the state right after this turn (default: now)


class GameSummary(BaseModel):
    game_id: str
    title: str
    card_id: str
    player_name: str
    turn: int
    created_at: str
    updated: float  # file mtime, seconds since the epoch


class GameCreated(BaseModel):
    game_id: str


class Accepted(BaseModel):
    """The work was started in the background; poll the game to follow it."""

    accepted: Literal[True] = True


class TurnAccepted(Accepted):
    turn: int


class CommandAccepted(Accepted):
    """TASK-116.1: the command was started in the background."""

    name: str


class RerollAccepted(Accepted):
    variant: int  # index of the variant being written


class UndoResult(BaseModel):
    turn: int


class SwipeResult(BaseModel):
    index: int
    count: int


class ForkResult(BaseModel):
    game_id: str
    turn: int


class BaseView(BaseModel):
    """The parts of the ingested session the game view shows."""

    card_id: str
    card_name: str
    analysis: CardAnalysis | None = None
    characters: list[CharacterRecord] = []
    player_integration: PlayerIntegration | None = None
    threads: list[Thread] = []


class StepView(BaseModel):
    """A pipeline step's row: its typed record (``data.kind`` tells which) and how many LLM calls it made.

    The calls themselves (prompts included, the bulk of a game) come from ``GET .../entries/{id}/calls``. TASK-066:
    a step read from a save keeps only part of its record, so ``data`` is None and the record comes from
    ``GET .../entries/{id}/data``.
    """

    name: str  # "director", "actor:<id>", ...
    title: str
    status: StepStatus
    summary: str
    seconds: float | None
    data: StepData | None
    call_count: int

    @classmethod
    def of(cls, step: StepInfo) -> StepView:
        return cls(
            name=step.name,
            title=step.title or step.name,
            status=step.status,
            summary=step.summary,
            seconds=step.seconds,
            data=None if step.data_cut else step_data(step.name, step.data),
            call_count=len(step.calls) or step.call_count,
        )


class StepRecord(BaseModel):
    """TASK-066: a step's whole record, read from the game's trace file (``GET .../entries/{id}/data``)."""

    data: StepData


# What clients see of an entry's kind: 0.1.0's narration and dialogue entries come as prose.
ViewKind = Literal[
    EntryKind.PLAYER, EntryKind.PROSE, EntryKind.CHAPTER, EntryKind.SYSTEM, EntryKind.STEP
]
_VIEW_KINDS: dict[EntryKind, ViewKind] = {
    EntryKind.PLAYER: EntryKind.PLAYER,
    EntryKind.PROSE: EntryKind.PROSE,
    EntryKind.NARRATION: EntryKind.PROSE,
    EntryKind.DIALOGUE: EntryKind.PROSE,
    EntryKind.STEP: EntryKind.STEP,
    EntryKind.SYSTEM: EntryKind.SYSTEM,
    EntryKind.CHAPTER: EntryKind.CHAPTER,
}


class EntryView(BaseModel):
    """One transcript entry. 0.1.0's narration and dialogue entries come as prose."""

    id: int
    seq: int
    turn: int
    kind: ViewKind
    text: str  # player: their input; prose: the passage (growing while ``streaming``); chapter/system: the line
    speaker_ids: list[str]  # prose: who speaks or acts in it
    streaming: bool
    step: StepView | None  # step entries only

    @classmethod
    def of(cls, entry: Entry) -> EntryView:
        kind = _VIEW_KINDS[entry.kind]
        speakers = entry.speaker_ids
        if entry.kind in (EntryKind.NARRATION, EntryKind.DIALOGUE):
            speakers = speakers or ([entry.speaker_id] if entry.speaker_id else [])
        return cls(
            id=entry.id,
            seq=entry.seq,
            turn=entry.turn,
            kind=kind,
            text=entry.text,
            speaker_ids=speakers,
            streaming=entry.streaming,
            step=StepView.of(entry.step) if entry.step else None,
        )


class GameView(BaseModel):
    """A game as it changed since ``since``: the entries changed since then (all of them when ``full``).

    ``GET /api/games/{id}`` returns one; ``GET /api/games/{id}/events`` streams one per change.
    """

    game_id: str
    epoch: int  # bumped when the state is replaced (undo, swipe, reroll): clients then reload everything
    seq: int  # the highest entry seq handed out; pass it back as ``since``
    busy: bool
    current_step: str
    full: bool
    opening_missing: bool  # the opening failed or never finished: only a retry makes sense
    entries: list[EntryView]
    models: ModelsInfo
    world: GameWorld | None  # in a stream: only when it changed since the previous event
    # TASK-051: what the engine reads from that world (the clock now, gauges, calendar, the planners' sections);
    # sent with ``world``, None when it is left out
    readout: Readout | None = None
    base: BaseView | None = None  # only when full
    # only when full: the game has a player portrait, served at GET /api/games/{id}/portrait
    player_portrait: bool | None = None
    # TASK-066: the turns a fork can start from (those whose state is kept, and the latest); sent with ``world``
    fork_turns: list[int] | None = None
