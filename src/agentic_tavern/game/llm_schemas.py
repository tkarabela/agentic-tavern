"""What each game-loop role answers: the planner's structured outputs, one model per call.

These are the JSON schemas the planner fills (``llm.client.schema_hint`` shows them to it), so their field
descriptions are prompt text. Persisted state (``state``) embeds a few of them (``CarriedItem``, ``BeatCandidate``)
and step records extend them (``steps``)."""

from typing import Literal

from pydantic import Field, model_validator
from pydantic.json_schema import SkipJsonSchema

from agentic_tavern.models import (
    BaseModel,
    CharacterExtraction,
    DatedArc,
    DatedMilestone,
    DirectorArc,
    Knowledge,
    Milestone,
    SceneSnapshot,
    Thread,
    _f,
)

from .enums import (
    AskStatus,
    BeatKind,
    BeatStatus,
    Elapsed,
    EventScope,
    Feasibility,
    FinaleAnswer,
    FinaleMove,
    GaugeDirection,
    GaugeStep,
    GoalEnd,
    IssueKind,
    LinkState,
    Materiality,
    MilestoneStatus,
    OOCRequest,
    PendingKind,
    Pressure,
    ProseLength,
    ThreadStatus,
    UnshownKind,
    Verdict,
)


class CarriedItem(BaseModel):
    """Something the player carries; NPCs only see the items that are not concealed."""

    id: str = _f(
        "Empty for something newly carried; to change an item already carried, its id from the inventory "
        "(e.g. 'i2')",
        default="",
    )
    name: str = _f(
        "What the item is, with lasting properties (e.g. 'a folded chart, water-stained'); never where or how it "
        "is held right now"
    )
    state: str = _f(
        "How it is right now, only while that matters (e.g. 'in hand', 'held to his ear'); empty = put away. "
        "Cleared when the location or time changes",
        default="",
    )
    concealed: bool = _f(
        "true if it is hidden on the player (tucked in a boot, under a coat) so others cannot see it",
        default=False,
    )
    assumed: bool = _f(
        "Openings only: true if the player never said they carry it (the card or the scene merely implies it); "
        "only the player can confirm or deny an assumed item",
        default=False,
    )

    @model_validator(mode="before")
    @classmethod
    def _from_name(cls, data: object) -> object:
        return {"name": data} if isinstance(data, str) else data  # 0.3.0 saves and terse LLM output


class ProposedEvent(BaseModel):
    description: str = ""
    feasibility: Feasibility = Feasibility.OK
    reason: str = _f(
        "Why it is questionable/impossible given the scene and world rules (empty if ok)"
    )


class NewPerson(BaseModel):
    name: str = _f("Their name as used in the story (e.g. 'Mrs. Pell')")
    note: str = _f("Who they are, in a few words (e.g. 'Evelyn's housekeeper')")


class PastEvent(BaseModel):
    """Something that happened before the story (or off-page): a seed event for a person made an actor."""

    description: str = _f("What happened, in one or two sentences, with names")
    where: str = ""
    actor_ids: list[str] = _f("ids (or names) of who did it", [])
    witness_ids: list[str] = _f("ids (or names) of everyone who knows about it first-hand", [])


class Promotion(CharacterExtraction):
    """0.4.1: the record a person introduced in play gets when they become an actor, built the way ingestion builds
    a card character's: the character record, their view of the player, and the backstory events behind them."""

    stance_toward_player: str = _f("Their attitude toward the player now")
    history_with_player: str = _f(
        "What they and the player have been through together, in one or two sentences ('strangers' is valid)"
    )
    beliefs_about_player: list[Knowledge] = _f(
        "What they know or believe about the player. Only what they could plausibly know.", []
    )
    backstory_events: list[PastEvent] = _f(
        "1-5 events from their past that matter now, especially shared history with characters in the story, each "
        "with who knows it first-hand. Not events the story already records.",
        [],
    )


class AddedCharacter(Promotion):
    """TASK-116.3: a person the player adds to the story with ``/add-character``, not yet met in it: built as a
    promotion is, from the player's description, with where they are now."""

    name: str = _f("Their full name (the description's, if it gives one)")
    whereabouts: str = _f(
        "Where they are now and what they are doing, out of the player's sight, in one sentence"
    )


class CastingProblem(BaseModel):
    """TASK-116.3: one thing wrong in an added person's record, as the casting check reads it."""

    kind: Literal[
        "description", "contradiction", "open_question", "player", "present", "ids", "inconsistent"
    ] = _f(
        "description = the description's facts dropped or turned round; contradiction = clashes with the world, a "
        "record, the story or its state (dates, ages, who could be where, what has not happened yet); "
        "open_question = settles what the story keeps open; player = says something of the player the description "
        "and story do not; present = puts them where the player is, or makes them someone already in the scene; "
        "ids = an event's actor_ids or witness_ids wrong; inconsistent = the record contradicts itself or its events"
    )
    problem: str = _f(
        "What is wrong, quoting the answer's words, and what would fix it, in one or two sentences"
    )


class CastingCheck(BaseModel):
    """TASK-116.3: what is wrong in an added person's record (empty: nothing)."""

    problems: list[CastingProblem] = _f("Every problem found; empty when the answer is sound", [])


class PendingAct(BaseModel):
    """TASK-004: an act the player put but has not done; nobody carries it out for them."""

    act: str = _f(
        "The act, in a few words, as the player put it ('open the case', 'climb to the fourth floor')"
    )
    kind: PendingKind = _f(
        "announced = they say they will do it; conditional = they will if something happens; proposed = they "
        "propose it to others ('shall we', 'let's'); asked = they ask leave for it ('may I'); offered = they offer it",
        PendingKind.ANNOUNCED,
    )
    condition: str = _f("With conditional: what it waits on ('if he lies'); else empty", "")


class PlayerAction(BaseModel):
    summary: str = _f("One-sentence neutral summary of what the player does/says")
    speech: str = _f(
        "What the player says aloud for everyone present, verbatim (empty if nothing; whispers go to private_speech)"
    )
    physical_actions: list[str] = _f("Actions the player attempts, as stated", [])
    observable_by_npcs: str = _f(
        "What EVERY present character can perceive: speech said aloud verbatim + visible actions; exclude whispers, "
        "hidden actions and thoughts"
    )
    private_speech: str = _f(
        "Words the player whispers, writes or shows privately to someone, verbatim (only private_to_ids perceive "
        "them; others at most see that something was whispered, in observable_by_npcs). Empty if none."
    )
    private_to_ids: list[str] = _f("ids of the characters who perceive private_speech", [])
    addressed_character_ids: list[str] = _f("ids of characters the player speaks to directly", [])
    target_ids: list[str] = _f("ids of characters the player's actions are aimed at", [])
    asks_act_of_ids: list[str] = _f(  # TASK-107.6: brings in the director (``director_reason``)
        "ids of characters the player, in character, asks or presses in this input for an act of their own now: to "
        "tell or disclose something, name it, decide, answer, permit or give ('Name the favour', 'Approve the "
        "deposit in writing', 'Say go'). Not small talk, not a question about what they see. Empty if none.",
        [],
    )
    new_people: list[NewPerson] = _f(
        "Named people the input brings in who are neither in the cast nor introduced in play yet (refer to them by "
        "name in the id fields). Empty if none.",
        [],
    )
    proposed_events: list[ProposedEvent] = _f(
        "World changes the player attempts, each judged for feasibility", []
    )
    pending_acts: list[PendingAct] = _f(
        "Acts the player only announces, makes conditional, proposes, asks leave for or offers, and does not do in "
        "this input ('I'll check the safe', 'if he lies, I leave', 'shall we go up?', 'may I hold it?'), with the "
        "OPEN ACTS still pending (drop one the player now does, drops or that no longer applies). Not what they do "
        "now: that is physical_actions. Empty if none.",
        [],
    )
    bluffs: list[str] = _f(
        "Claims the player makes in their spoken words about their own character (what they carry, who they are, "
        "their past) that contradict what the player has established: the player profile, what they stated or did "
        "earlier, or what this input establishes outside their spoken words (an action, a hidden action, a thought, "
        "an OOC note). What the narrator or NPCs said about the player, and unconfirmed items, establish nothing. "
        "Each as 'claims ... — the truth: ...'. Empty if none.",
        [],
    )
    materiality: Materiality = _f(
        "minor = small talk / small gesture; material = changes relationships, plans, resources or a thread; scene_change = leaves, travels or skips time",
        Materiality.MINOR,
    )
    leaves_scene: bool = False
    lets_time_pass: bool = _f(
        "true if the player chooses to wait, rest, sleep or sit something out until a later time ('I wait for "
        "dawn', 'we watch the stone until first light'); false for a pause within the moment",
        default=False,
    )
    ooc_note: str = _f(
        "Any out-of-character remark from the player (e.g. in (( )) or [ ]), else empty"
    )
    ooc_for_now: bool = _f(
        "steer only: true when the remark is about the present moment ('it's Thursday', 'she has classes today'), "
        "false for a lasting wish about the story ('make her less clingy')",
        default=False,
    )
    ooc_hold: bool = _f(
        "steer only: true when the remark asks the story to slow down, stay with a moment, or hold off what is "
        "coming ('slow down, I want a quiet moment with her', 'let me just enjoy the drive')",
        default=False,
    )
    releases_hold: bool = _f(
        "only while a HELD MOMENT is shown: true when this input moves on from it (the player starts something "
        "new, asks what happens next, goes somewhere, or says to go on); false while they stay in the moment",
        default=False,
    )
    ooc_request: OOCRequest = _f(
        "What the OOC remark asks for: end_chapter = finish the chapter/arc here; end_scene = wrap up this scene; "
        "skip_time = jump ahead in time; steer = any other wish about the story; none = no OOC remark",
        OOCRequest.NONE,
    )


class BeatScores(BaseModel):
    payoff: int = _f("0-3: pays off or advances an established thread", 0)
    plausibility: int = _f("0-3: follows from established facts", 0)
    npc_motive: int = _f("0-3: driven by an NPC's own goals", 0)
    reversibility: int = _f("0-3: leaves room to recover / change course", 0)
    player_fit: int = _f("0-3: builds on what the player is doing and cares about right now", 0)


class BeatCandidate(BaseModel):
    description: str = _f("What should happen in the world next (not prose, not player actions)")
    kind: BeatKind = BeatKind.ADVANCE
    pressure: Pressure = _f(
        "high = forces the player to choose or act right now (a dilemma, a threat, an ultimatum); medium = something "
        "shifts and invites a response; low = texture, character, relationship, room to breathe or explore",
        Pressure.MEDIUM,
    )
    thread_id: str = _f("thread it acts on")
    milestone_id: str = _f(
        "id of the open milestone this beat moves toward, else empty (a beat on the player's own business)"
    )
    surprise_id: str = _f("planned surprise id if this realises one, else empty")
    skips_time: bool = _f(
        "true if the beat jumps ahead in time, or moves the player to another place without the player going there",
        default=False,
    )
    finale_move: FinaleMove = _f(
        "Only in the chapter finale while its climax is open: what this beat changes. question = it puts the "
        "chapter's question to the player (when staging the finale, or re-framing it in a new scene); consequence = "
        "something threatened earlier now happens, or a deadline that was set runs out; opposition = someone with a "
        "stake acts on their own without waiting for the player; stakes = the price of one of the answers rises "
        "(what it costs, who pays for it, how soon) — never a new discovery, place or thing to examine; none = "
        "nothing new (a demand restated, waiting). Outside the finale: none",
        FinaleMove.NONE,
    )
    scores: BeatScores = Field(default_factory=BeatScores)
    rationale: str = ""


class ActorDirection(BaseModel):
    character_id: str = ""
    note: str = _f(
        "Private nudge for this NPC: what they want or will try now. Never a script of their lines."
    )


class OnLine(BaseModel):
    """TASK-122: a person heard in the scene through a call, a hail, a comm, a message or a screen, not here in body."""

    character_id: str = ""
    how: str = _f(
        "how they are heard, in a few words, with where they are if the story has said it ('on the claim channel "
        "from the Halcyon Dry', 'on Ha-eun's phone, on speaker', 'on the comm from the bridge')"
    )


class MilestoneUpdate(BaseModel):
    milestone_id: str = ""
    status: MilestoneStatus = MilestoneStatus.ACTIVE
    note: str = ""


class DirectorTurn(BaseModel):
    candidates: list[BeatCandidate] = _f("2-4 candidate beats, scored", [])
    chosen_index: int = _f("index into candidates of the beat to pursue", 0)
    scene_goal: str = _f("What this scene is now trying to establish dramatically")
    actor_directions: list[ActorDirection] = []
    enter_character_ids: list[str] = _f("cast members (not present) who should enter now", [])
    on_line: list[OnLine] = _f(
        "people heard in this beat through a call, a hail, a comm, a message or a screen without being here in body: "
        "one not present brought in that way (not in enter_character_ids), or a present one who goes elsewhere and "
        "stays on the line",
        [],
    )
    exit_character_ids: list[str] = _f("present characters who leave at the end of this beat", [])
    urgent_character_ids: list[str] = _f("present NPCs who should act this beat", [])
    milestone_updates: list[MilestoneUpdate] = _f(
        "Milestones whose status changes now; 'abandoned' for one that no longer fits what the player is doing",
        [],
    )
    arc_revision_reason: str = _f(
        "Only if the player defeated, ignored or transformed the premise: why the arc must change. Else empty."
    )
    new_milestones: list[Milestone] = _f(
        "Only with an arc revision: replacement for all not-yet-reached milestones", []
    )
    new_threads: list[Thread] = _f(
        "Only when the player has started something of their own worth following: 1-2 new threads (new ids)",
        [],
    )
    finale_climax: str = _f(
        "Only in the finale: when the chosen beat changes the decision itself (the question is restated with it), "
        "or when staging it or when the finale note says the question may be re-framed, and then only "
        "if the climax as it stands is not the chapter's central question as a decision the player can make where "
        "and when they are now (it was planned for another time or place, as a discovery, as something the player "
        "character cannot do, or as a smaller step toward the question): its completion condition restated as "
        "that decision: ONE question in one plain sentence, large enough that answering it answers the CENTRAL "
        "QUESTION — not a step towards it (going in, hearing someone out, naming a name, a first test). It rests "
        "on the player's answer alone, never on another character's decision and never on the arrival of the "
        "pressure itself, and the answer is due in this scene, not at a later hour. Every answer is an act (no "
        "'or not', 'or do nothing', 'or leave it', 'or hold back'), and it presumes no fact or intent the story has "
        "not established. No 'in full or in part', no required form of answering, no task for another character, "
        "no reaction of the world, no second choice tied to it, and never an act the player has already agreed to "
        "or is already doing. Empty when the climax as it stands is such a decision"
    )
    finale_answers: list[str] = _f(
        "With finale_climax only: the answers it is put with, 2-3, each an act the player character can do here "
        "(give it up, tell her, sign, tear it, walk out with it), none of them doing nothing, a step towards the "
        "decision (going in, sitting down, hearing someone out) or what another character decides or does",
        [],
    )
    finale_asker_id: str = _f(
        "Only in the finale, with the beat that puts the question (finale_move question): the id of the character "
        "present who puts the choice to the player in this beat, in their own words, naming every answer. Empty "
        "when nobody but the player is present",
        "",
    )
    # TASK-045: how the chosen beat stages a gauge's floor; asked for only while one waits (``FloorDirectorTurn``)
    floor_beat: SkipJsonSchema[str] = ""


class Reveal(BaseModel):
    fact: str = ""
    recipient_ids: list[str] = []


class ActorProposal(BaseModel):
    perception: str = _f("What you noticed this beat")
    inner_thought: str = _f("Private thought (never shown to others)")
    intent: str = _f("What you are trying to achieve right now")
    speech_intent: str = _f(
        "What you actually say aloud, as a plain gist - a writer will voice it in your style (empty if silent). "
        "Only words you would really say, the way you would say them; what you are after stays in intent and "
        "inner_thought"
    )
    key_phrase: str = _f(
        "A short exact phrase that must be said verbatim (a name, a promise, a password), else empty"
    )
    exact_words: str = _f(
        "Only if your record limits how you speak (only another language or script, only single words, only "
        "signs): everything you say aloud, exactly as it is said - e.g. the Russian itself, in Cyrillic. "
        "speech_intent still gives its plain meaning. Else empty"
    )
    action: str = _f("What you physically do (may be empty)")
    proposed_events: list[str] = _f(
        "World changes you attempt (the Game Master decides outcomes)", []
    )
    reveals: list[Reveal] = _f(
        "Private facts/secrets you deliberately disclose in this beat, and to whom", []
    )
    mood: str = _f("One or two words")


class AcceptedEvent(BaseModel):
    description: str = ""
    actor_ids: list[str] = []
    witness_ids: list[str] = _f(
        "ids who perceived it first-hand (include 'player' if the player did)", []
    )
    public: bool = _f("true if everyone present could perceive it", default=True)
    scope: EventScope = _f(
        "Why only some know it (read when public is false, and for an answer to the player's private_speech): "
        "confidential when the actor chose who would know (a lowered voice, a word aside or into one ear, something "
        "shown to one person only, asked to be kept between them, hidden from the others, an answer given quietly "
        "to someone who whispered); physical when no one chose but the others could not perceive it (out of sight "
        "or earshot, something one person noticed, words said aloud to no one)",
        EventScope.PHYSICAL,
    )


class Rejection(BaseModel):
    source: str = _f("'player' or a character id")
    proposal: str = ""
    reason: str = ""


class SameAs(BaseModel):
    id: str = _f("The id of a place or thing that turned out to be one already listed (e.g. 'p7')")
    same_as: str = _f("The listed id it is (e.g. 'p2')")


class WayUpdate(BaseModel):
    """TASK-037.5: a way from the scene's place that changed or was found."""

    to: str = _f("The listed place it leads to (its id, e.g. 'p7')")
    state: LinkState = _f(
        "open = passable; blocked = locked, sealed or jammed; hidden = only the planners know of it",
        LinkState.OPEN,
    )
    how: str = _f(
        "What the way is, a few words ('the inner hatch', 'the back stairs'); else empty", ""
    )


class SceneUpdate(BaseModel):
    place_id: str = _f(
        "Only if the player is now in another place: its id, if it is one of the listed PLACES (also when they are "
        "back in it). Empty if they have not moved, or if the place is new (then location)",
        "",
    )
    location: str = _f(
        "Only if the player is now in a place that is not listed: its short name, a few words that name it and "
        "nothing else (e.g. 'the Standing Stone, common room'). Never a new description of the place they are in: "
        "how it looks now goes in atmosphere",
        "",
    )
    elapsed: Elapsed = _f(
        "How much in-world time this beat takes, from what is played in it (the engine keeps the clock and the "
        "time shown): moments = a few lines, a look; minutes = a short exchange, a small task; a_while = a long "
        "talk, a search, a meal, a walk across town (about twenty minutes); an_hour; hours = about three hours, only "
        "when the player waits, rests, sleeps or skips ahead, or makes a long journey; until = the player waits, "
        "rests or sleeps until a time (give it in until): a beat that goes on the next morning or a later day (the "
        "player sleeps the night, the story moves to the next day) is always until, never hours",
        Elapsed.MOMENTS,
    )
    until: str = _f(
        "Only with elapsed until: the time the player waits for, or the time the beat goes on at, as said in the "
        "story ('dawn', 'the next morning', '8 a.m. the next morning', '6 p.m.', 'when the bell rings at nine'); "
        "else empty",
        "",
    )
    atmosphere: str = _f(
        "new atmosphere (the weather, the light, the mood of the place), only if it changed; never the time"
    )
    add_present_ids: list[str] = []
    remove_present_ids: list[str] = []
    on_line: list[OnLine] = _f(
        "Only for someone who goes elsewhere in this beat and stays on the line (a call, the comm), or who is heard "
        "through one without being here: who, and how they are heard. Empty = unchanged.",
        [],
    )
    objects: list[str] = _f(
        "Only if the notable objects in this place changed: the complete new list of what is here now, each with its "
        "state. Keep the id in front of a thing already listed, in its new state ('[i4] the planner, closed'); a new "
        "thing has none ('a half-empty bottle on the bar'). Objects only, not people. Leave out what left with someone "
        "or was used up. Empty = unchanged.",
        [],
    )
    inside: str = _f(
        "Only with a new location: the id of the listed place it is part of, if it is one (a room in a listed "
        "house, a galley on a listed deck). Else empty",
        "",
    )
    ways: list[WayUpdate] = _f(
        "Only if a way from this place to another changed or was found this beat (a hatch locked or forced, a "
        "passage found). Empty = unchanged.",
        [],
    )
    player_gains: list[CarriedItem] = _f(
        "Things the player now carries on them (took, was given, bought; id empty), or a carried item that "
        "changed (its state, a lasting property or visibility; with its id, replaces that item)",
        [],
    )
    player_loses: list[str] = _f(
        "Ids of carried items (e.g. 'i2') the player no longer carries (gave away, dropped, used up)",
        [],
    )
    time_changes: list[TimeChange] = _f(
        "Only what time or the player's action did to a thing the player carries that the beat's own events do "
        "not: on a beat of an_hour or more, what that time did to it; on any beat, a thing they hold that their "
        "stated action cannot be done holding (a full cup, a plate, a lit candle). Each by its id, with a reason. "
        "Empty = nothing changed.",
        [],
    )


class TimeChange(BaseModel):
    """TASK-040: what time or the player's action did to one thing, by its id, with a reason."""

    id: str = _f("The thing's id as listed (e.g. 'i4'): a thing here or a thing the player carries")
    now: str = _f(
        "The thing as it is now: its name with how it is now ('the apple, bruised and soft', 'an empty paper cup', "
        "'a lantern, burned out'); words such as lit, hot, full, fresh say how it is, so say how it is now. Empty if "
        "it is gone (eaten, drunk, burned away, taken, dropped)",
        "",
    )
    reason: str = _f(
        "Why, in a few words: what the time, the place or the player's action did to it ('fifteen hours on a warm "
        "counter', 'dropped to climb out of the window')"
    )
    to: str = _f(
        "Only if it was taken somewhere listed under PLACES (a lost property office, a guard's room): that place's "
        "id; else empty",
        "",
    )


class TimeAway(BaseModel):
    """TASK-040.2: what the time away did to the things left in a place the scene comes back to."""

    changes: list[TimeChange] = _f(
        "Each thing listed under WHAT WAS LEFT HERE that the time away changed or took, by its id, with a reason. "
        "Empty = nothing changed (most returns change little or nothing)",
        [],
    )


class TimeSet(BaseModel):
    """TASK-042.4: a time set in the story, held on the engine's clock (``state.Appointment``)."""

    what: str = _f(
        "What is set for then, a few words ('Claire lands', 'the fan-sign begins', 'the air runs out')"
    )
    at: str = _f(
        "When, exactly as the story sets it: a time ('6:20 a.m. Friday', 'two o'clock', 'dawn') or a time from "
        "now ('in twenty minutes', 'nine minutes left')"
    )


class ThreadUpdate(BaseModel):
    thread_id: str = ""
    status: ThreadStatus = ThreadStatus.ADVANCED
    note: str = ""


class NPCUpdate(BaseModel):
    character_id: str = ""
    mood: str = ""
    stance_toward_player: str = ""


class Moment(BaseModel):
    who: str = _f(
        "character id (a person introduced in play has one too); for an unnamed passer-by a short label "
        "('the archivist'); empty for the world / environment"
    )
    does: str = _f(
        "What visibly happens or what they do - observable only; the player is 'you', never their name"
    )
    says: str = _f("Gist of what they say, in plain words (the writer voices it); empty if silent")
    key_phrase: str = _f(
        "The NPC's own key_phrase from their proposal, verbatim; else empty (never invent one)"
    )
    exact_words: str = _f(
        "The NPC's own exact_words from their proposal, copied exactly (the writer uses them as they are and never "
        "translates them); else empty"
    )
    tone: str = _f("How it comes across (one or two words)")


class BeatSheet(BaseModel):
    outcome: str = _f(
        "How your attempts turn out, as observable facts, written to the player as 'you' (never their "
        "name). Never the player's feelings, words or new actions."
    )
    moments: list[Moment] = _f("What happens in this beat, in order", [])
    may_state: list[str] = _f(
        "Facts the prose may now reveal (things you perceive or learn), written to the player as 'you' "
        "(never their name); the writer shows them through what is seen, said and done",
        [],
    )
    closing_hook: str = _f(
        "Optional, usually empty: empty when the last moment already hands the turn to the player, since a hook would say it again. Otherwise something new after the last moment, in under 20 words, handing the turn to the player: what a character says or does toward them, or a change they can act on (e.g. 'She slides the shard back across the table to you.'); never a moment's line said again, never a still picture of the room or an object at rest. Match the beat's pressure: at low or medium pressure no question to answer now, no order, no demand; only a high-pressure beat ends on something that demands a response. No narrator's question to the player, no recap."
    )
    length: ProseLength = _f("short = 1 paragraph, medium = 2-3, long = 4-5", ProseLength.MEDIUM)


class GaugeChangeRequest(BaseModel):
    """TASK-036: a change of one of the card's gauges, labelled by the adjudicator; the engine gives the amount."""

    id: str = _f("The gauge's id, as listed under GAUGES (e.g. 'o2')")
    direction: GaugeDirection = _f("down or up", GaugeDirection.DOWN)
    step: GaugeStep = _f(
        "small = a slight change; moderate = a clear one; major = a sharp one (a single cause at its worst)",
        GaugeStep.SMALL,
    )
    event: str = _f(
        "The accepted event of this beat that causes it, copied word for word from accepted_events above"
    )


class GaugeRuleCheck(BaseModel):
    """TASK-036 (EXP-079): the adjudicator's verdict on one gauge's rule this beat; the engine makes the step."""

    id: str = _f("The gauge's id, as listed under GAUGES (e.g. 'o2')")
    happened: bool = _f(
        "Does the rule's cause happen in this beat? Judge it as the rule's subject would take what is said and done "
        "in this beat, not by whether the prose already shows the gauge move"
    )
    event: str = _f(
        "If it happened: the accepted event of this beat that shows the cause, copied word for word from "
        "accepted_events above. Empty if not",
        "",
    )
    step: GaugeStep = _f(
        "If it happened: small = slightly; moderate = clearly; major = the cause at its worst",
        GaugeStep.SMALL,
    )


class FloorPlayed(BaseModel):
    """TASK-045: the accepted event that plays what a gauge's floor means (``gauges.apply_played`` logs it)."""

    id: str = _f("The gauge's id, as listed under GAUGES (e.g. 'o2')")
    event: str = _f(
        "The accepted event of this beat that plays what its floor means, copied word for word from accepted_events "
        "above"
    )


class Adjudication(BaseModel):
    new_people: list[NewPerson] = _f(
        "Named people this beat brings in who are neither in the cast nor introduced in play yet (refer to them by "
        "name below). Empty if none.",
        [],
    )
    accepted_events: list[AcceptedEvent] = []
    rejected: list[Rejection] = []
    rejected_reveals: list[str] = _f(
        "the facts of the NPC reveals you reject, each copied verbatim from the proposal; empty when you reject none",
        [],
    )
    confidential_reveals: list[str] = _f(
        "the facts of the NPC reveals you keep that were told in confidence (said aside or quietly, the NPC choosing "
        "who would hear), each copied verbatim from the proposal; a secret said openly before whoever was there, or "
        "aloud to no one, is not listed; empty when none",
        [],
    )
    scene_update: SceneUpdate = Field(default_factory=SceneUpdate)
    same_as: list[SameAs] = _f(
        "Rarely: a place or thing given its own id earlier that is really one listed under another id (the same room "
        "under another name). The newer id is merged into the older. Never for two things that are only alike",
        [],
    )
    times_set: list[TimeSet] = _f(
        "Times this beat sets, or the story so far set, that TIMES SET does not list yet: a meeting, an arrival, "
        "the start of an event, a deadline, a countdown. Empty if none",
        [],
    )
    times_done: list[str] = _f(
        "Ids of TIMES SET entries ('a1') that this beat keeps, calls off or ends. Empty if none", []
    )
    thread_updates: list[ThreadUpdate] = []
    milestone_updates: list[MilestoneUpdate] = []
    # TASK-034: the calendar's events this beat plays; asked for only on a card with a calendar (``DatedAdjudication``)
    calendar_played: SkipJsonSchema[list[str]] = []
    # TASK-036: the gauges this beat moves; asked for only on a card with gauges (``GaugedAdjudication``)
    gauge_rules: SkipJsonSchema[list[GaugeRuleCheck]] = []
    gauge_changes: SkipJsonSchema[list[GaugeChangeRequest]] = []
    # TASK-045: the floors this beat plays; asked for only while one waits (``FlooredGaugedAdjudication``)
    floor_played: SkipJsonSchema[list[FloorPlayed]] = []
    npc_updates: list[NPCUpdate] = []
    beat_status: BeatStatus = _f(
        "landed = the director's current beat has played out; blocked = events made it impossible or irrelevant; else in_progress",
        BeatStatus.IN_PROGRESS,
    )
    scene_closed: bool = _f(
        "true if this beat ends the scene (location/time jump or scene goal resolved)",
        default=False,
    )
    scene_summary: str = _f(
        "If scene_closed: 2-4 sentence factual summary of the scene. Keep every arrangement still ahead (who arrives "
        "or leaves when, appointments, plans), with its day and time exactly as set (e.g. 'Claire lands Friday at "
        "6:20 a.m.')",
        "",
    )
    turn_summary: str = _f("1-2 factual sentences: what happened this turn (for the story log)")
    finale_outcome: str = _f(
        "Only in the chapter finale, on the turn its climax is reached or abandoned: one line on how the chapter's "
        "central question was answered, from what was said and done this turn and by whom — never from the wording "
        "of the completion condition. Else empty (also on every turn after it)"
    )
    finale_answer: FinaleAnswer = _f(
        "Only in the chapter finale while its climax is open: what the player did with the chapter's question this "
        "turn. decided / refused = they answered it, by a finished act or plain words of their own, in whatever "
        "form (their own words, another form than the one asked for, an option of their own that disposes of the "
        "question), whether or not anyone has reacted to it yet. A plain refusal to do what the question asks ('I "
        "will not', 'I close nothing') is an answer (refused), also when it sits inside another act; deferred = "
        "they put it off; none = it was not put to them yet, or they are working on it (asking, bargaining, "
        "reading, an act begun but not finished, an offer made on a condition, a promise to do here something they "
        "have not done yet). After the climax is settled: none",
        FinaleAnswer.NONE,
    )
    beat_sheet: BeatSheet = Field(default_factory=BeatSheet)


class FinaleRead(BaseModel):
    """What the player did with the finale's open question on one turn, read in a call of its own (0.4.x finale
    play-through, fifth run: one line in the adjudicator's prompt labelled a plain refusal none in 5 of 11 games)."""

    answer: FinaleAnswer = _f(
        "decided / refused = they answered the question this turn; deferred = they put it off; none = not yet",
        FinaleAnswer.NONE,
    )
    matches: str = _f(
        "With decided or refused: which of the answers put it is, as worded there, or 'their own' for an answer of "
        "the player's own (a refusal that was not among them included). Else empty"
    )
    words: str = _f(
        "With decided, refused or deferred: the player's words or act that give it, quoted short from THE PLAYER'S "
        "INPUT. Else empty"
    )


class ChapterOutcome(BaseModel):
    """How a chapter ended, written from its record when the chapter ends."""

    outcome: str = _f(
        "One or two short, plain sentences (45 words at most): how the chapter's central question was answered — what the player character "
        "said or did about it, and what others then did. Only what the record shows"
    )


class ContinuityIssue(BaseModel):
    kind: IssueKind = IssueKind.OTHER
    quote: str = _f("A short exact quote from the prose where the problem is")
    problem: str = _f("What is wrong, in one sentence")
    fix: str = _f("A concrete instruction for the writer to fix it")


class UnshownEvent(BaseModel):
    """TASK-060: an accepted event of this beat that the prose does not show in full. The engine replaces its text with
    ``shown``, or strikes it when nothing of it is shown."""

    id: str = _f("The event's id as listed under ACCEPTED EVENTS THIS BEAT (e.g. 'T12.3')")
    kind: UnshownKind = _f(
        "absent = nothing of it is in the prose; adds = it states something of substance the prose does not show; "
        "contradicts = the prose shows something incompatible with it",
        UnshownKind.ADDS,
    )
    quote: str = _f("The event's words that are not shown, as short as identifies them")
    shown: str = _f(
        "The event rewritten to state only what the prose shows of it: its own words, with the unshown part left out "
        "(for contradicts, also the part the prose contradicts). Empty when nothing of the event is shown",
        "",
    )


class ContinuityCheck(BaseModel):
    issues: list[ContinuityIssue] = _f("Problems found; empty if the prose is faithful", [])
    unshown: list[UnshownEvent] = _f(
        "Accepted events of this beat the player was there for whose substance the prose and the player's own input "
        "do not show: a line said aloud, a fact, a link between people or things, a time, an action. A paraphrase, "
        "a gesture, a small detail or another order is shown; so is an event restating what earlier prose showed. "
        "Never an event marked as not perceived by the player. Empty if every event is shown",
        [],
    )
    verdict: Verdict = _f(
        "ok = faithful; minor = small issues not worth a rewrite; rewrite = at least one issue would corrupt the "
        "story state, leak a secret, narrate what the player cannot perceive, or take the player's agency",
        Verdict.OK,
    )


class NarrationPlan(BaseModel):
    """Opening / chapter opening / epilogue: what the writer should narrate, plus NPC state."""

    beat_sheet: BeatSheet = Field(default_factory=BeatSheet)
    npc_updates: list[NPCUpdate] = []
    scene_objects: list[str] = _f(
        "Openings only: the notable things in this place now, with their state (not what the player carries). Keep "
        "the id in front of a thing the scene lists ('[i4] the planner, closed'); a new thing has none",
        [],
    )
    player_carries: list[CarriedItem] = _f(
        "Openings only: what the player has on them (assumed = true for what only the card or scene implies)",
        [],
    )


class ChapterScene(SceneSnapshot):
    """TASK-043.1: a new chapter's opening scene names its place as ``SceneUpdate`` does: by a listed id when it is
    one, the chapter going on where the last one ended included; a new place by a short name."""

    location: str = _f(
        "The place's short name, a few words that name it and nothing else (for a listed place, its name as "
        "listed). Never a description: how it looks goes in atmosphere"
    )
    # TASK-044.2: a thing the scene lists keeps its id (EXP-086: openings and chapters listed things anew)
    notable_objects: list[str] = _f(
        "The things in the place, each with its state. Keep the id in front of a thing the scene lists ('[i4] the "
        "planner, closed'); a new thing has none",
        [],
    )
    place_id: str = _f(
        "The id of the place the chapter opens in, if PLACES lists it (also when the chapter goes on in the place "
        "the last one ended in). Empty only for a place that is not listed",
        "",
    )

    @model_validator(mode="before")
    @classmethod
    def _from_snapshot(cls, data: object) -> object:
        # a plan built in code with the game's own scene
        return data.model_dump() if isinstance(data, SceneSnapshot) else data


class PlannedEntry(BaseModel):
    """TASK-120.1: how a person the player added, not in the story yet, comes into the new chapter."""

    character_id: str = _f("The waiting person's id, as WAITING TO COME IN lists it")
    way_in: str = _f(
        "How they come in, in a line: an arrival, a message from them, a trace of what they have been doing, or "
        "someone tied to them bringing them up; light, and fitting where their record has them. Empty when held",
        "",
    )
    milestone_id: str = _f(
        "The id of the new arc's milestone the entry comes with or before. Empty when held", ""
    )
    why_now: str = _f("Why now, in a line. Empty when held", "")
    held: str = _f(
        "Only when they cannot come in this chapter: why, in a line (a person is held at one close at most). Else "
        "empty",
        "",
    )


ENTRIES = (
    "For each person WAITING TO COME IN lists (at most two, the longest waiting first), in its order: their way into "
    "the new chapter"
)


class ChapterPlan(BaseModel):
    title: str = _f("Title of the new chapter")
    previous_summary: str = _f("3-5 sentence summary of the chapter that just ended")
    carried_over: list[str] = _f(
        "Unfinished milestones/threads of the ended chapter that the new arc picks up (title + how)",
        [],
    )
    dropped: list[str] = _f(
        "Unfinished milestones of the ended chapter that no longer matter (title + why)", []
    )
    time_skip: str = _f("How much time passes before the new chapter (may be 'none')")
    scene: ChapterScene = Field(default_factory=ChapterScene)
    new_threads: list[Thread] = _f(
        "1-3 new threads seeded by the ending (ids must not reuse existing ones)", []
    )
    arc: DirectorArc = Field(default_factory=DirectorArc)
    # TASK-120.1: the way in of each person waiting to come in; asked for only while someone waits
    # (``chapter_output``), after the arc, whose milestones it names
    entries: SkipJsonSchema[list[PlannedEntry]] = []


class OpenTerm(BaseModel):
    """TASK-089: one set time, deadline, standing term or promise still open as a chapter ends."""

    what: str = _f(
        "The term in a few words: the meeting, the deadline, the rule agreed, the thing promised"
    )
    kind: Literal["set_time", "deadline", "standing_term", "promise"] = _f(
        "set_time, deadline, standing_term (a rule, price or condition agreed) or promise (an undertaking owed)",
        "standing_term",
    )
    when: str = _f("Its time, or the condition on which it falls due or holds")
    binds: str = _f("Who it binds, by name")


class OpenTerms(BaseModel):
    """TASK-089: what is still open as the chapter ends, soonest or most binding first."""

    terms: list[OpenTerm] = _f(
        "Each term still open, soonest due or most binding first; empty if none", []
    )


class StoryDirection(BaseModel):
    """TASK-091: the direction above the chapters, revised at each close: what the whole story is about, how it could
    end and the next chapter's job. A guide for the planners, never a schedule. TASK-096: no line a chapter (copied
    from close to close, it carried its errors on), and the model lists only the ended chapter's choices: the engine
    keeps the earlier ones as written (``GameWorld.kept_choices``)."""

    # written first, so the endings and the job are written against it (TASK-091 rung 1a: endings reopened made choices)
    choices_made: list[str] = _f(
        "The choices the player character made in the ended chapter only, at most 6, the weightiest first: one short "
        "line each",
        [],
    )
    # TASK-096: written before the rest, which it grounds (rung 1a: without it, first closes' endings and jobs rested
    # on what the story does not have); kept nowhere and shown to no prompt, so nothing is carried by copying
    chapter_line: str = _f("One sentence: what the ended chapter did for the story", "")
    premise: str = _f("The story's premise as play has made it, in one or two sentences")
    central_question: str = _f("The one question the whole story turns on (not a chapter's)")
    possible_endings: list[str] = _f(
        "2 or 3 ways the whole story could end, one sentence each: what the ending turns on and how it could go",
        [],
    )
    next_chapter: str = _f(
        "The next chapter's job in the story, in one or two sentences: what it should move or test"
    )


class SecretOut(BaseModel):
    """TASK-092: a card secret the ended chapter let out."""

    id: str = _f("The secret's id, exactly as listed")
    shown_by: str = _f("The turn's words that show it told or found out, in a few words")
    turn: int = _f("The turn that shows it", 0)
    known_by: list[str] = _f(
        "Who learned it, by name, the player character's name too if they did; not its keeper",
        [],
    )


class GoalOver(BaseModel):
    """TASK-092: a card goal the ended chapter met or made impossible."""

    id: str = _f("The goal's id, exactly as listed")
    shown_by: str = _f("The turn's words that show it met or made impossible, in a few words")
    turn: int = _f("The turn that shows it", 0)
    how: GoalEnd = _f(
        "met (what it asks for has happened) or impossible (the story has made it unreachable)",
        GoalEnd.MET,
    )


class PlayLayerMarks(BaseModel):
    """TASK-092: what the ended chapter did to the characters' card goals and secrets."""

    secrets_out: list[SecretOut] = _f("Each secret let out in this chapter; empty if none", [])
    goals_over: list[GoalOver] = _f(
        "Each goal met or made impossible in this chapter; empty if none", []
    )


class ChapterCameOut(BaseModel):
    """TASK-121.3: what came out or was done in the ended chapter, one sentence each (kept as ``state.CameOut``)."""

    truths: list[str] = _f("what came out in the chapter, one sentence each", [])
    happened: list[str] = _f(
        "The ids of the unfinished milestones whose event has already happened; empty if none", []
    )


class ReopenedChoice(BaseModel):
    """TASK-088.3: one place a chapter plan puts a choice the player already made to them again."""

    where: str = _f(
        "Where the plan puts it: the central question, milestone '<title>' or ending '<title>'"
    )
    choice: str = _f("The choice the player already made")
    how: str = _f("The plan's words that put it again")


class ChoiceCheck(BaseModel):
    """TASK-088.3: the reading of a chapter plan against the choices made in the ended chapter."""

    choices_made: list[str] = _f("The choices the player made in the ended chapter", [])
    reopened: list[ReopenedChoice] = _f(
        "Each place the plan puts one of those choices to the player again (empty when none does)",
        [],
    )


class AskedPoint(BaseModel):
    """TASK-022: one point a character put to someone (kept as ``state.AskItem``)."""

    what: str = _f("The point, in a few words")
    first_turn: int = _f(
        "The turn it was first put (as the last list gives it, or the T number in the log)", 0
    )
    times_since: int = _f("How many more times it was put since", 0)
    status: AskStatus = _f("What came of it so far", AskStatus.OPEN)
    outcome: str = _f("What came of it, in a few words, with the turn", "")


class CharacterAsks(BaseModel):
    id: str = _f("The character's id as in the log")
    items: list[AskedPoint] = _f("At most six, the open and most pressed first", [])


class AsksList(BaseModel):
    """TASK-022: what each non-player character has asked for, demanded or offered, and what came of it."""

    characters: list[CharacterAsks] = []


class SceneMemory(BaseModel):
    """TASK-055: one thing a character carries from a closed scene (kept as ``state.MemoryRecord``)."""

    text: str = _f(
        "The memory, one or two sentences, as the character would carry it: names, numbers and codes exactly as the "
        "events have them; what someone said as what they said"
    )
    importance: int = _f("1 (a passing detail) to 10 (it changes what the character will do)", 5)
    sources: list[int] = _f("The numbers of the events it comes from, at least one", [])
    about: list[int] = _f("The numbers of the people it is about", [])
    claim_by: int = _f(
        "If it rests on what someone said that the scene does not confirm: that speaker's number; otherwise 0",
        0,
    )


class SceneMemories(BaseModel):
    """TASK-055: what one character carries from the scene that just closed."""

    memories: list[SceneMemory] = _f("One to five, the most important first", [])


class ChronicleFact(BaseModel):
    """TASK-056: one lasting fact, by the numbers of the request (code maps them to ids and checks them)."""

    event: int = _f("The number of the earliest event that says it", 0)
    subject: int | None = Field(
        default=None, description="The subject's number in the entity list, or null"
    )
    subject_new: str = _f("The subject's name when it is not in the entity list; otherwise empty")
    predicate: str = _f("One name from the predicate list")
    object: int | None = Field(
        default=None,
        description="The object's number, for a predicate that takes one; otherwise null",
    )
    value: str = _f(
        "The detail: names, numbers, sums, codes and times exactly as the event has them"
    )
    kind: Literal["established", "claim"] = "established"
    speaker: int | None = Field(
        default=None, description="A claim's speaker, by number; otherwise null"
    )
    ends: bool = Field(
        default=False, description="True when the event shows that an earlier fact stops being true"
    )


class ChronicleFacts(BaseModel):
    """TASK-056: the lasting facts of a stretch of play (an empty list when nothing lasting happened)."""

    facts: list[ChronicleFact] = []


class ClosedFact(BaseModel):
    """TASK-072: one fact still marked as standing that the closed scene's events show has ended, by the numbers of
    the request."""

    fact: int = _f("The fact's number in the list of facts still standing", 0)
    event: int = _f("The number of the earliest event that shows it ended", 0)
    how: Literal[
        "kept", "broken", "done", "dropped", "paid", "passed", "over", "moved", "changed"
    ] = _f(
        "How it ended: kept or broken (a promise), done (carried out or reached), dropped (given up or called off), "
        "paid (a debt), passed (a time), over (the place or occasion it was for), moved (a thing or person "
        "elsewhere: given back, handed on, left), changed (a state or reading replaced)",
        "done",
    )


class ClosedFacts(BaseModel):
    """TASK-072: the facts a closed scene's events show have ended (an empty list when none did)."""

    closed: list[ClosedFact] = []


class FactCheck(BaseModel):
    """TASK-072: whether one listed fact still stood at the end of the scene."""

    fact: int = _f("The fact's number in the list", 0)
    stands: bool = _f(
        "True if it still stood at the end of the scene; false only if the events show it ended",
        default=True,
    )


class FactChecks(BaseModel):
    """TASK-072: the check of each listed fact (a fact left out still stands)."""

    checks: list[FactCheck] = []


# --- TASK-034: the outputs on a card with a calendar ----------------------------------------------------------------
# Each shows a field the plain model keeps out of its schema, so the prompts of a card without a calendar do not change.


class DatedDirectorTurn(DirectorTurn):
    new_milestones: list[DatedMilestone] = _f(  # pyrefly: ignore[bad-override-mutable-attribute] - a pydantic field narrowed for the planner's schema; the engine stores it as the parent type
        DirectorTurn.model_fields["new_milestones"].description or "", []
    )


class DatedAdjudication(Adjudication):
    calendar_played: list[str] = _f(
        "Ids of the calendar's events due today (THE CARD'S CALENDAR, e.g. 'd2e1') that this beat plays out on the "
        "page, in what happens or what someone says or does; never one the time skips over off the page (it stays "
        "due), never an event of a later day. Empty if none",
        [],
    )


GAUGE_RULES = (
    "One verdict for each gauge that has a rule under GAUGES, every beat: whether the rule's cause happens in this "
    "beat, with the accepted event that shows it. The engine moves the gauge by the rule"
)
GAUGE_CHANGES = (
    "Only changes the rules above do not make (GAUGES): a gauge with no rule, or one moving against its rule, once "
    "each, with the accepted event of this beat that moves it; with none, leave it out. Empty if nothing else moves one"
)


class GaugedAdjudication(Adjudication):
    gauge_rules: list[GaugeRuleCheck] = _f(GAUGE_RULES, [])  # pyrefly: ignore[bad-override-mutable-attribute] - as gauge_changes
    gauge_changes: list[GaugeChangeRequest] = _f(GAUGE_CHANGES, [])  # pyrefly: ignore[bad-override-mutable-attribute] - the field asked for on a card with gauges; the engine reads it as the parent's


class DatedGaugedAdjudication(DatedAdjudication):
    gauge_rules: list[GaugeRuleCheck] = _f(GAUGE_RULES, [])  # pyrefly: ignore[bad-override-mutable-attribute] - as gauge_changes
    gauge_changes: list[GaugeChangeRequest] = _f(GAUGE_CHANGES, [])  # pyrefly: ignore[bad-override-mutable-attribute] - as above


FLOOR_PLAYED = (
    "For each gauge AT ITS FLOOR, NOT PLAYED YET (GAUGES): the accepted event of this beat that plays what its floor "
    "means. Empty if nothing in this beat plays it"
)
FLOOR_BEAT = (
    "A gauge waits at its floor (REQUIRED BEAT under GAUGES): the words of the chosen beat's description that stage "
    "what the floor means, copied word for word"
)


class FlooredGaugedAdjudication(GaugedAdjudication):
    floor_played: list[FloorPlayed] = _f(FLOOR_PLAYED, [])  # pyrefly: ignore[bad-override-mutable-attribute] - as gauge_changes


class DatedFlooredGaugedAdjudication(DatedGaugedAdjudication):
    floor_played: list[FloorPlayed] = _f(FLOOR_PLAYED, [])  # pyrefly: ignore[bad-override-mutable-attribute] - as gauge_changes


class FloorDirectorTurn(DirectorTurn):
    floor_beat: str = _f(FLOOR_BEAT, "")


class DatedFloorDirectorTurn(DatedDirectorTurn):
    floor_beat: str = _f(FLOOR_BEAT, "")


def adjudication_output(*, dated: bool, gauged: bool, floor: bool = False) -> type[Adjudication]:
    """The adjudicator's schema: the calendar's field on a card with a calendar (TASK-034), the gauges' on a card
    with gauges (TASK-036), and the floor's while a gauge waits at its floor (TASK-045); on a card with neither it
    is ``Adjudication``, as before."""
    if gauged and floor:
        return DatedFlooredGaugedAdjudication if dated else FlooredGaugedAdjudication
    if gauged:
        return DatedGaugedAdjudication if dated else GaugedAdjudication
    return DatedAdjudication if dated else Adjudication


def director_output(*, dated: bool, floor: bool) -> type[DirectorTurn]:
    """The director's schema: dated on a card with a calendar (TASK-034), with ``floor_beat`` while a gauge waits at
    its floor (TASK-045); else ``DirectorTurn``, as before."""
    if floor:
        return DatedFloorDirectorTurn if dated else FloorDirectorTurn
    return DatedDirectorTurn if dated else DirectorTurn


class DatedChapterPlan(ChapterPlan):
    arc: DatedArc = Field(default_factory=DatedArc)  # pyrefly: ignore[bad-override-mutable-attribute] - a pydantic field narrowed for the planner's schema; the engine stores it as the parent type


class EntryChapterPlan(ChapterPlan):
    entries: list[PlannedEntry] = _f(ENTRIES, [])  # pyrefly: ignore[bad-override-mutable-attribute] - shown to the planner only while someone waits


class DatedEntryChapterPlan(DatedChapterPlan):
    entries: list[PlannedEntry] = _f(ENTRIES, [])  # pyrefly: ignore[bad-override-mutable-attribute] - as above


def chapter_output(*, dated: bool, waiting: bool) -> type[ChapterPlan]:
    """The arc planner's schema: dated on a card with a calendar (TASK-034), with ``entries`` while a person the
    player added waits to come in (TASK-120.1); else ``ChapterPlan``, as before."""
    if waiting:
        return DatedEntryChapterPlan if dated else EntryChapterPlan
    return DatedChapterPlan if dated else ChapterPlan
