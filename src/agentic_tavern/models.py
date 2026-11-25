"""State layers for one story session (see devel/research/interactive-llm-roleplay-research.md §5).

The same models serve as LLM output schemas and stored state; all fields have defaults so partially-filled LLM output still validates and gaps surface as
validation warnings instead of hard failures.
"""

from enum import StrEnum
from typing import Any, get_args, get_origin

from pydantic import BaseModel as _PydanticBaseModel
from pydantic import ConfigDict, Field, model_validator
from pydantic.json_schema import SkipJsonSchema

from .llm.trace import LLMCall

PLAYER_ID = "player"


class CastRole(StrEnum):
    PRIMARY = "primary"  # a character the card is meant to portray
    SECONDARY = "secondary"  # an NPC with real characterization, or present in the opening scene
    # name-only; in a game, someone introduced in play whom the adjudicator voices (``GameWorld.extras``)
    MENTIONED = "mentioned"


class CardKind(StrEnum):
    SINGLE_CHARACTER = "single_character"
    MULTI_CHARACTER = "multi_character"
    SCENARIO_NARRATOR = "scenario_narrator"


class MilestoneWeight(StrEnum):
    """How much a milestone matters to the story the card tells (TASK-020): only main ones are required."""

    MAIN = "main"
    MINOR = "minor"


class FactSource(StrEnum):
    """Where a character's knowledge comes from."""

    CARD = "card"  # stated by the card
    INFERRED = "inferred"  # the model's extrapolation


class EventOrigin(StrEnum):
    """Where a seed event comes from."""

    CARD = "card"
    DERIVED = "derived"


class IngestStage(StrEnum):
    """The ingestion pipeline's stages, in order (``analyze`` and ``characters`` are cached per card)."""

    PARSE = "parse"
    ANALYZE = "analyze"
    CHARACTERS = "characters"
    PLAYER = "player"
    DIRECTOR = "director"
    VALIDATE = "validate"


class IngestStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    DONE = "done"
    CACHED = "cached"
    ERROR = "error"
    SKIPPED = "skipped"


def _is_str_list(annotation: object) -> bool:
    return get_origin(annotation) is list and get_args(annotation) == (str,)


class BaseModel(_PydanticBaseModel):
    """Tolerates the most common LLM shape slips: list where a string is expected and vice versa."""

    # Responses always contain every field, so the API's response schemas mark defaulted fields as required
    # (request and LLM schemas, built in validation mode, keep them optional).
    model_config = ConfigDict(json_schema_serialization_defaults_required=True)

    @model_validator(mode="before")
    @classmethod
    def _coerce_shapes(cls, data: object) -> object:
        if not isinstance(data, dict):
            return data
        data = dict(data)
        for name, field in cls.model_fields.items():
            value = data.get(name)
            if value is None:
                data.pop(name, None)  # fall back to the field default
                continue
            if field.annotation is str and isinstance(value, list):
                data[name] = "\n".join(str(v) for v in value)
            elif _is_str_list(field.annotation):
                if isinstance(value, str):
                    data[name] = [value] if value.strip() else []
                elif isinstance(value, list):
                    data[name] = [v if isinstance(v, str) else str(v) for v in value]
        return data


def _f(description: str, default: str | int | list[str] = "") -> Any:  # noqa: ANN401 - pydantic Field sentinel
    if isinstance(default, list):
        return Field(default_factory=list, description=description)
    return Field(default=default, description=description)


# --- input -------------------------------------------------------------------


class PlayerProfile(BaseModel):
    name: str = "Traveler"
    pronouns: str = "they/them"
    appearance: str = ""
    background: str = ""
    personality: str = ""
    motivations: str = ""
    tone_preferences: str = ""
    content_boundaries: str = ""


# --- stage 2: card analysis --------------------------------------------------


class Setting(BaseModel):
    name: str = _f("Name of the world/setting, e.g. 'Night City' or 'Forgotten Realms - Amn'")
    genre: str = _f("Genre(s)")
    era: str = _f("Era / technology level / time period")
    tone: str = _f("Dominant tone of the fiction")
    summary: str = _f("3-5 sentence summary of the world as it matters to this story")
    world_rules: list[str] = _f(
        "Hard constraints of the world (magic, tech, politics, physics) that the story must respect",
        [],
    )


class CastEntry(BaseModel):
    name: str = _f("Character name as used in the card")
    role: CastRole = _f(
        "primary = a character this card is meant to portray; secondary = NPC with real characterization in the card (own personality/description) or who is present in the opening scene; mentioned = name-only / listed as an associate",
        CastRole.MENTIONED,
    )
    summary: str = _f("One-sentence summary")


class CalendarEvent(BaseModel):
    text: str = _f(
        "The event, copied word for word from the card (one sentence or a few that belong together)"
    )
    part: str = _f(
        "The part of the day the card puts it in, in the card's own word ('night'); else empty"
    )


class CalendarDay(BaseModel):
    name: str = _f("The day's name as the card gives it ('Monday', 'Day 1')")
    events: list[CalendarEvent] = _f(
        "The day's events, in the card's order, each word for word", []
    )


class CardCalendar(BaseModel):
    """TASK-034: the days a card's story is played over, each with its own events, as the card states them."""

    days: list[CalendarDay] = _f(
        "The card's days in order, only when the card itself sets out its story day by day, with each day's own "
        "events to be played on that day; empty when it does not (a backstory dated by days, a single date, a "
        "deadline or a daily routine is no calendar)",
        [],
    )
    parts: list[str] = _f(
        "The parts of a day the card names for its calendar ('morning', 'afternoon', 'night'); else empty",
        [],
    )
    rules: list[str] = _f(
        "The card's own rules about its calendar, word for word ('Never skip a day'); else empty",
        [],
    )


class NamedEntity(BaseModel):
    name: str = _f("The name exactly as the card writes it")
    description: str = _f(
        "One short line on what it is, as someone who does not know the name would see it (e.g. 'a tavern by the "
        "north gate')"
    )


class LayoutWay(BaseModel):
    to: str = _f("The other place's name, as listed in places")
    how: str = _f(
        "The card's words for the way, if it names one ('the spine ladder'); else empty", ""
    )


class LayoutPlace(BaseModel):
    name: str = _f("The place's name exactly as the card writes it ('Deck 2', 'the Galley')")
    inside: str = _f(
        "The name of the listed place it is part of, when the card puts it in one (the Galley is on Deck 2); else "
        "empty",
        "",
    )
    contents: str = _f(
        "The card's own words on what is there, copied word for word ('Galley, mess hall and crew quarters.'); "
        "else empty",
        "",
    )
    note: str = _f(
        "The card's own words about the place that the player does not know at the start (a secret, a hidden "
        "truth), copied word for word; else empty",
        "",
    )
    ways: list[LayoutWay] = _f(
        "The ways the card gives from it to other listed places; else empty", []
    )


class LayoutRuling(BaseModel):
    ruling: str = _f(
        "One short sentence that settles it, naming the places ('The Mill is at the river end of Mill Lane, the "
        "Square at the other end')"
    )
    places: list[str] = _f("The listed places it is about, by their names as listed in places", [])


class CardLayout(BaseModel):
    """TASK-037.4: the places a card lays out, with what each is part of and the ways between them, as it states
    them; and TASK-037.8's rulings, settled once where it leaves open how they sit."""

    places: list[LayoutPlace] = _f(
        "Only when the card lays out places (the decks of a ship and what is on each, the rooms of a house, a "
        "town's streets and addresses): every such place, in the card's order. Empty when it names places without "
        "laying them out",
        [],
    )
    opening_in: str = _f(
        "The listed place the card's opening scene is in or part of, by its name; else empty", ""
    )
    rulings: list[LayoutRuling] = _f(
        "Only with listed places: where the card leaves open how they sit to each other and play will need it "
        "(which deck is the top), the most plausible reading of the card, settled once; at most 4. Empty when "
        "nothing needs settling",
        [],
    )


class GaugeThreshold(BaseModel):
    at: int = _f(
        "The value at which it takes hold, a number in the gauge's range (for a gauge that falls: it holds at this "
        "value and below)",
        0,
    )
    direction: str = _f(
        "One short line on what it changes in the story while it holds, in the card's terms ('the air is thin: "
        "breath comes short, speech is short')"
    )


class CardGauge(BaseModel):
    """TASK-036: one number the card keeps in its status line, as the card states it."""

    label: str = _f("The value's label exactly as the card's status line writes it ('O₂', 'Hull')")
    unit: str = _f("Its unit as the card writes it ('%'); else empty", "")
    minimum: int = _f("The lowest value it can have (0 for a percentage)", 0)
    maximum: int = _f("The highest value it can have (100 for a percentage)", 100)
    start: int = _f("Its value in the card's first message's own status line", 0)
    measures: str = _f(
        "One line on what the number measures in the story, in the card's terms ('the breathable air aboard the "
        "Orison, which MARGUERITE controls'): one thing, never the player's mood"
    )
    driver: str = _f(
        "The card's own sentence that says what moves it, copied word for word ('Oxygen falls when MARGUERITE is "
        "displeased.'); empty when the card states none",
        "",
    )
    driver_direction: str = _f(
        "With a driver: 'down' if the driver makes it fall, 'up' if it makes it rise; else empty",
        "",
    )
    thresholds: list[GaugeThreshold] = _f(
        "Only with a driver: 2 or 3 values where it starts to matter in the story, the last at its floor (the "
        "minimum for a gauge that falls), each with what it changes while it holds. The floor's line is what "
        "the floor means in the story, and it must be playable: the party cannot stay, someone collapses; never "
        "the end of the game. Empty without a driver",
        [],
    )
    perceived_by: list[str] = _f(
        "Who in the story can read the number, by name as the card writes them, when the card limits it; empty: "
        "everyone present can (a readout, a gauge on the wall)",
        [],
    )


class CardGauges(BaseModel):
    """TASK-036: the numbers a card keeps in a status line it asks for, with the line's format."""

    format: str = _f(
        "The status line's format, copied word for word from the card ('[O₂: 00% | Hull: 00% | Location: deck, "
        "area]'); empty when the card asks for no status line with numbers",
        "",
    )
    gauges: list[CardGauge] = _f(
        "Every number in that status line, in its order; empty when the card states none. Not a place, a time or a "
        "name: those are not gauges",
        [],
    )
    card_sentences: list[str] = _f(
        "Every sentence of the card about the status line or its values (how to write it, when to update it, what "
        "moves the values), copied word for word; else empty",
        [],
    )


class CardAnalysis(BaseModel):
    card_kind: CardKind = _f(
        "single_character = one persona; multi_character = several playable personas in one card; scenario_narrator = the card is a world/narrator, not a person",
        CardKind.SINGLE_CHARACTER,
    )
    setting: Setting = Field(default_factory=Setting)
    cast: list[CastEntry] = _f(
        "Every named character the card defines or mentions (do NOT include {{user}})", []
    )
    canon_facts: list[str] = _f(
        "Concrete, story-relevant facts the card establishes (places, events, factions, items)", []
    )
    places: list[NamedEntity] = _f(
        "Every place the card names (a city, a building, a room, a ship), word for word; not invented ones",
        [],
    )
    things: list[NamedEntity] = _f(
        "Every particular object the card names or singles out (a ring, a ledger, a ship's key), word for word",
        [],
    )
    factions: list[NamedEntity] = _f(
        "Every group, house, guild, crew or organisation the card names, word for word", []
    )
    style_directives: list[str] = _f(
        "Out-of-character / author instructions found in the card (writing style, 'do not break character', formatting rules). Keep them out of the fiction.",
        [],
    )
    opening_situation: str = _f(
        "The situation established by the card's first message / scenario, in neutral summary form"
    )
    implied_player_role: str = _f(
        "What role, if any, the card assumes for {{user}} (e.g. 'stranger whose shard was stolen', 'foster sibling'). Empty if none."
    )
    content_notes: list[str] = _f(
        "Mature themes or sensitive content present in the card that the director should handle deliberately",
        [],
    )
    # TASK-034: filled by a call of its own after the analysis (``ingest``), never by the analysis call itself.
    # None: not extracted (an analysis cached before it); a calendar without days: the card states none
    calendar: SkipJsonSchema[CardCalendar | None] = None
    # TASK-037.4: the same for the card's layout. None: not extracted; a layout without places: the card states none
    layout: SkipJsonSchema[CardLayout | None] = None
    # TASK-036: the same for the card's gauges. None: not extracted; no gauges: the card states none
    gauges: SkipJsonSchema[CardGauges | None] = None


# --- stage 3: per-character records ------------------------------------------


class Knowledge(BaseModel):
    fact: str = ""
    provenance: FactSource = FactSource.CARD


class Relationship(BaseModel):
    target: str = _f("Name of the other character (not {{user}})")
    stance: str = _f("How this character feels about them")
    notes: str = ""


class Voice(BaseModel):
    speech_patterns: list[str] = _f("Distinctive speech habits, verbal tics, register", [])
    vocabulary: str = _f("Word choice / dialect / jargon notes")
    sample_lines: list[str] = _f(
        "2-3 short lines of dialogue in this character's voice, preferably quoted from the card's examples",
        [],
    )


class Goals(BaseModel):
    immediate: list[str] = _f("What they want right now / in the opening scene", [])
    long_term: list[str] = _f("Deeper ambitions or needs", [])


class CharacterExtraction(BaseModel):
    name: str = ""
    summary: str = _f("2-sentence summary of who they are")
    appearance: str = ""
    traits: list[str] = _f("Core personality traits", [])
    voice: Voice = Field(default_factory=Voice)
    backstory: str = _f("Concise backstory (what shaped them)")
    goals: Goals = Field(default_factory=Goals)
    fears: list[str] = _f("Fears, wounds, vulnerabilities", [])
    secrets: list[str] = _f("Things they hide from others (including from {{user}})", [])
    knowledge: list[Knowledge] = _f(
        "What this character knows about the world/plot. provenance=card if stated, inferred otherwise",
        [],
    )
    knowledge_limits: list[str] = _f(
        "Important things this character does NOT know or is wrong about", []
    )
    relationships: list[Relationship] = _f("Relationships to other named characters", [])
    boundaries: list[str] = _f(
        "Things this character would never do / behavioural constraints for faithful portrayal", []
    )


class CharacterRecord(CharacterExtraction):
    id: str
    source_card_id: str
    role: CastRole = CastRole.SECONDARY
    stance_toward_player: str = ""
    history_with_player: str = ""
    beliefs_about_player: list[Knowledge] = Field(default_factory=list)


# --- stage 4: player integration ---------------------------------------------


class NPCView(BaseModel):
    character_id: str = _f("id of the character (from the provided list)")
    history_with_player: str = _f("Shared history, if any ('strangers' is valid)")
    stance: str = _f("Initial attitude toward the player at story start")
    beliefs: list[Knowledge] = _f(
        "What this character knows or believes about the player. Only what they could plausibly know.",
        [],
    )


class PlayerIntegration(BaseModel):
    in_world_role: str = _f("Who the player is in this setting")
    adapted_background: str = _f("The player's background translated into this setting's terms")
    reason_present: str = _f("Why the player is in the opening situation")
    npc_views: list[NPCView] = _f("One entry per character", [])
    hooks: list[str] = _f(
        "Opportunities the world offers the player, phrased as situations - never as decisions the player makes",
        [],
    )
    friction_points: list[str] = _f(
        "Where the player profile clashes with the setting or card, and how it was reconciled", []
    )
    undecided_player_intent: list[str] = _f(
        "Things about the player's intentions that must stay undecided until the player acts", []
    )


# --- stage 5: director -------------------------------------------------------


class Thread(BaseModel):
    id: str = _f("short id, e.g. 't1'")
    title: str = ""
    description: str = ""
    stakes: str = _f("What is at risk / what changes depending on how it resolves")
    involved_character_ids: list[str] = _f("character ids, or 'player'", [])


class SceneSnapshot(BaseModel):
    location: str = ""
    # TASK-035: the place's id in the game's registry (``GameWorld.entities``); ``location`` is that place's name.
    # Empty in the ingestion's scene and in saves from before (``entities.ensure_places`` fills it)
    place_id: str = ""
    time: str = ""
    atmosphere: str = ""
    present_character_ids: list[str] = _f(
        "character ids present at the opening (may include 'player')", []
    )
    notable_objects: list[str] = _f("Objects that matter or could matter", [])
    active_thread_ids: list[str] = _f("thread ids live in this scene", [])
    scene_goal: str = _f(
        "What the opening scene is trying to establish dramatically (not what the player does)"
    )


class Milestone(BaseModel):
    id: str = _f("short id, e.g. 'm1'")
    title: str = ""
    summary: str = ""
    preconditions: list[str] = _f("State that must hold before this milestone can happen", [])
    completion_condition: str = _f("Observable condition that marks it reached")
    involved_character_ids: list[str] = []
    thread_ids: list[str] = []
    weight: MilestoneWeight = _f(
        "main = the card's own matter (its premise, its central relationship, the hook it states): the chapter "
        "needs it; minor = a side matter or something the card mentions in passing: it may wait, lapse, or come up "
        "at low pressure",
        MilestoneWeight.MAIN,
    )
    # TASK-034: the calendar day it belongs to (1 = the first; 0: none). The planners are shown the field only on a
    # card with a calendar (``DatedMilestone``), so the other cards' prompts do not change
    day: SkipJsonSchema[int] = 0


class DatedMilestone(Milestone):
    """A milestone as the planners give it on a card with a calendar (TASK-034)."""

    day: int = _f(
        "The number of the calendar day it belongs to (THE CARD'S CALENDAR, 1 = the first day): the day whose "
        "events it plays. It cannot happen before that day",
        0,
    )


class Surprise(BaseModel):
    id: str = _f("short id, e.g. 's1'")
    title: str = ""
    description: str = ""
    cause_foreshadowing: str = _f(
        "Existing fact/motive that makes it plausible, and how to foreshadow it"
    )
    npc_motive: str = _f("Which NPC drives it and why")
    cost: str = _f("What it costs someone")
    observable_consequence: str = _f("What visibly changes in the world")
    affected_thread_id: str = _f("thread id this alters")
    player_choice_offered: str = _f("The meaningful choice it opens for the player")


class Ending(BaseModel):
    title: str = ""
    description: str = ""
    conditions: str = _f("What player choices / world states would lead here")


class DirectorArc(BaseModel):
    premise: str = ""
    themes: list[str] = []
    central_question: str = _f("The central dramatic question of the story")
    open_questions: list[str] = _f("Unresolved mysteries the story can pay off", [])
    milestones: list[Milestone] = _f(
        "4 possible milestones (at most 5), roughly ordered, none requiring a specific player decision; the last "
        "is the chapter's climax, which its finale stages: something that can come to the player wherever they are "
        "in the chapter's present, never an appointment at a later date or in another place",
        [],
    )
    surprises: list[Surprise] = _f("2-4 causally grounded surprise candidates", [])
    possible_endings: list[Ending] = _f("2-4 divergent endings - none is the 'correct' one", [])
    replan_triggers: list[str] = _f(
        "Player actions/world changes that should force the arc to be replanned", []
    )
    pacing_notes: str = ""


class DatedArc(DirectorArc):
    """The arc as the planners give it on a card with a calendar (TASK-034)."""

    milestones: list[DatedMilestone] = _f(  # pyrefly: ignore[bad-override-mutable-attribute] - a pydantic field narrowed for the planner's schema; the engine stores it as the parent type
        DirectorArc.model_fields["milestones"].description or "", []
    )


class SeedEvent(BaseModel):
    id: str = ""
    when: str = _f("'backstory', 'opening', or a relative time")
    where: str = ""
    actor_ids: list[str] = []
    description: str = ""
    witness_ids: list[str] = _f("characters who know about this event first-hand", [])
    provenance: EventOrigin = EventOrigin.CARD


class DirectorPlan(BaseModel):
    threads: list[Thread] = _f("3-6 active story threads", [])
    opening_scene: SceneSnapshot = Field(default_factory=SceneSnapshot)
    arc: DirectorArc = Field(default_factory=DirectorArc)
    seed_events: list[SeedEvent] = _f(
        "Events that already happened (backstory) or start the story (opening)", []
    )


class DatedDirectorPlan(DirectorPlan):
    """The ingestion's director plan on a card with a calendar (TASK-034)."""

    arc: DatedArc = Field(default_factory=DatedArc)  # pyrefly: ignore[bad-override-mutable-attribute] - a pydantic field narrowed for the planner's schema; the engine stores it as the parent type


# --- session -----------------------------------------------------------------


class StageStatus(BaseModel):
    status: IngestStatus = IngestStatus.PENDING
    detail: str = ""
    seconds: float | None = None


class SessionState(BaseModel):
    card_id: str
    card_name: str
    source_file: str
    run_id: str = ""
    player: PlayerProfile
    greeting: int = 0  # the card opening the player and director stages followed (0 = first_mes)
    stages: dict[IngestStage, StageStatus] = Field(
        default_factory=lambda: {s: StageStatus() for s in IngestStage}
    )
    analysis: CardAnalysis | None = None
    characters: list[CharacterRecord] = []
    player_integration: PlayerIntegration | None = None
    threads: list[Thread] = []
    scene: SceneSnapshot | None = None
    arc: DirectorArc | None = None
    events: list[SeedEvent] = []
    validation_warnings: list[str] = []
    trace: list[LLMCall] = []
    error: str | None = None
