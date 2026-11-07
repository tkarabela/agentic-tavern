"""Game-loop state and per-step LLM output models."""

from typing import Literal

from pydantic import Field, model_validator

from ..models import (
    BaseModel,
    DirectorArc,
    LLMCall,
    Milestone,
    PlayerProfile,
    SceneSnapshot,
    SessionState,
    Thread,
    _f,
)

# --- per-step LLM outputs ------------------------------------------------------


class ProposedEvent(BaseModel):
    description: str = ""
    feasibility: Literal["ok", "questionable", "impossible"] = "ok"
    reason: str = _f("Why it is questionable/impossible given the scene and world rules (empty if ok)")


class PlayerAction(BaseModel):
    summary: str = _f("One-sentence neutral summary of what the player does/says")
    speech: str = _f("What the player says aloud, verbatim (empty if nothing)")
    physical_actions: list[str] = _f("Actions the player attempts, as stated", [])
    observable_by_npcs: str = _f("What present characters can perceive: speech verbatim + visible actions; exclude hidden actions and thoughts")
    addressed_character_ids: list[str] = _f("ids of characters the player speaks to directly", [])
    target_ids: list[str] = _f("ids of characters the player's actions are aimed at", [])
    proposed_events: list[ProposedEvent] = _f("World changes the player attempts, each judged for feasibility", [])
    materiality: Literal["minor", "material", "scene_change"] = _f(
        "minor = small talk / small gesture; material = changes relationships, plans, resources or a thread; scene_change = leaves, travels or skips time",
        "minor",
    )
    leaves_scene: bool = False
    ooc_note: str = _f("Any out-of-character remark from the player (e.g. in (( )) or [ ]), else empty")


class BeatScores(BaseModel):
    payoff: int = _f("0-3: pays off or advances an established thread", 0)
    plausibility: int = _f("0-3: follows from established facts", 0)
    npc_motive: int = _f("0-3: driven by an NPC's own goals", 0)
    reversibility: int = _f("0-3: leaves room to recover / change course", 0)
    player_agency: int = _f("0-3: opens meaningful choices for the player", 0)


class BeatCandidate(BaseModel):
    description: str = _f("What should happen in the world next (not prose, not player actions)")
    kind: Literal["advance", "complicate", "surprise", "breather"] = "advance"
    thread_id: str = _f("thread it acts on")
    surprise_id: str = _f("planned surprise id if this realises one, else empty")
    scores: BeatScores = Field(default_factory=BeatScores)
    rationale: str = ""


class ActorDirection(BaseModel):
    character_id: str = ""
    note: str = _f("Private nudge for this NPC: what they want or will try now. Never a script of their lines.")


class MilestoneUpdate(BaseModel):
    milestone_id: str = ""
    status: Literal["pending", "active", "reached", "abandoned"] = "active"
    note: str = ""


class DirectorTurn(BaseModel):
    candidates: list[BeatCandidate] = _f("2-4 candidate beats, scored", [])
    chosen_index: int = _f("index into candidates of the beat to pursue", 0)
    scene_goal: str = _f("What this scene is now trying to establish dramatically")
    actor_directions: list[ActorDirection] = []
    enter_character_ids: list[str] = _f("cast members (not present) who should enter now", [])
    exit_character_ids: list[str] = _f("present characters who leave at the end of this beat", [])
    urgent_character_ids: list[str] = _f("present NPCs who should act this beat", [])
    milestone_updates: list[MilestoneUpdate] = []
    arc_revision_reason: str = _f("Only if the player defeated, ignored or transformed the premise: why the arc must change. Else empty.")
    new_milestones: list[Milestone] = _f("Only with an arc revision: replacement for all not-yet-reached milestones", [])
    finale_ending: str = _f("Only when asked to stage the finale: title of the possible ending you steer toward, else empty")


class Reveal(BaseModel):
    fact: str = ""
    recipient_ids: list[str] = []


class ActorProposal(BaseModel):
    perception: str = _f("What you noticed this beat")
    inner_thought: str = _f("Private thought (never shown to others)")
    intent: str = _f("What you are trying to achieve right now")
    speech_intent: str = _f("What you want to say aloud, as a plain gist - a writer will voice it in your style (empty if silent)")
    key_phrase: str = _f("A short exact phrase that must be said verbatim (a name, a promise, a password), else empty")
    action: str = _f("What you physically do (may be empty)")
    proposed_events: list[str] = _f("World changes you attempt (the Game Master decides outcomes)", [])
    reveals: list[Reveal] = _f("Private facts/secrets you deliberately disclose in this beat, and to whom", [])
    mood: str = _f("One or two words")


class AcceptedEvent(BaseModel):
    description: str = ""
    actor_ids: list[str] = []
    witness_ids: list[str] = _f("ids who perceived it first-hand (include 'player' if the player did)", [])
    public: bool = _f("true if everyone present could perceive it", True)


class Rejection(BaseModel):
    source: str = _f("'player' or a character id")
    proposal: str = ""
    reason: str = ""


class SceneUpdate(BaseModel):
    location: str = _f("new location, only if it changed")
    time: str = _f("new time, only if it changed meaningfully")
    atmosphere: str = _f("new atmosphere, only if it changed")
    add_present_ids: list[str] = []
    remove_present_ids: list[str] = []
    add_objects: list[str] = []
    remove_objects: list[str] = []


class ThreadUpdate(BaseModel):
    thread_id: str = ""
    status: Literal["open", "advanced", "resolved", "dropped"] = "advanced"
    note: str = ""


class NPCUpdate(BaseModel):
    character_id: str = ""
    mood: str = ""
    stance_toward_player: str = ""


class Moment(BaseModel):
    who: str = _f("character id, or empty for the world / environment")
    does: str = _f("What visibly happens or what they do - observable only")
    says: str = _f("Gist of what they say, in plain words (the writer voices it); empty if silent")
    key_phrase: str = _f("Exact short phrase that must appear verbatim, else empty")
    tone: str = _f("How it comes across (one or two words)")


class BeatSheet(BaseModel):
    outcome: str = _f("How the player's attempts turn out, as observable facts. Never the player's feelings, words or new actions.")
    moments: list[Moment] = _f("What happens in this beat, in order", [])
    may_state: list[str] = _f("Facts the prose may state openly now (things the player perceives or learns)", [])
    closing_hook: str = _f("The final image the beat stops on, in under 20 words (e.g. 'She slides the shard back across the table.'). It invites the player to act; no question to the player, no recap.")
    length: Literal["short", "medium", "long"] = _f("short = 1 paragraph, medium = 2-3, long = 4-5", "medium")


class Adjudication(BaseModel):
    accepted_events: list[AcceptedEvent] = []
    rejected: list[Rejection] = []
    scene_update: SceneUpdate = Field(default_factory=SceneUpdate)
    thread_updates: list[ThreadUpdate] = []
    milestone_updates: list[MilestoneUpdate] = []
    npc_updates: list[NPCUpdate] = []
    beat_status: Literal["in_progress", "landed", "blocked"] = _f(
        "landed = the director's current beat has played out; blocked = events made it impossible or irrelevant; else in_progress",
        "in_progress",
    )
    scene_closed: bool = _f("true if this beat ends the scene (location/time jump or scene goal resolved)", False)
    scene_summary: str = _f("If scene_closed: 2-4 sentence factual summary of the scene", "")
    turn_summary: str = _f("1-2 factual sentences: what happened this turn (for the story log)")
    beat_sheet: BeatSheet = Field(default_factory=BeatSheet)


class ContinuityIssue(BaseModel):
    kind: Literal["invented_fact", "contradiction", "player_agency", "secret_leak", "missing_moment",
                  "wrong_speaker", "other"] = "other"
    quote: str = _f("A short exact quote from the prose where the problem is")
    problem: str = _f("What is wrong, in one sentence")
    fix: str = _f("A concrete instruction for the writer to fix it")


class ContinuityCheck(BaseModel):
    issues: list[ContinuityIssue] = _f("Problems found; empty if the prose is faithful", [])
    verdict: Literal["ok", "minor", "rewrite"] = _f(
        "ok = faithful; minor = small issues not worth a rewrite; rewrite = at least one issue would corrupt the "
        "story state, leak a secret, or take the player's agency",
        "ok",
    )


class NarrationPlan(BaseModel):
    """Opening / chapter opening / epilogue: what the writer should narrate, plus NPC state."""

    beat_sheet: BeatSheet = Field(default_factory=BeatSheet)
    npc_updates: list[NPCUpdate] = []


class ChapterPlan(BaseModel):
    title: str = _f("Title of the new chapter")
    previous_summary: str = _f("3-5 sentence summary of the chapter that just ended")
    time_skip: str = _f("How much time passes before the new chapter (may be 'none')")
    scene: SceneSnapshot = Field(default_factory=SceneSnapshot)
    new_threads: list[Thread] = _f("1-3 new threads seeded by the ending (ids must not reuse existing ones)", [])
    arc: DirectorArc = Field(default_factory=DirectorArc)


# --- persistent game state ------------------------------------------------------


EventSource = Literal["seed", "player", "npc", "gm", "reveal"]


class EventRecord(BaseModel):
    id: str
    turn: int = 0
    scene: int = 0
    location: str = ""
    actor_ids: list[str] = []
    description: str = ""
    witness_ids: list[str] = []
    public: bool = True
    source: EventSource = "gm"


class NPCRuntime(BaseModel):
    mood: str = ""
    current_intent: str = ""
    stance_toward_player: str = ""
    last_spoke_turn: int = -1


class StepInfo(BaseModel):
    name: str
    title: str = ""
    status: Literal["running", "done", "skipped", "error"] = "running"
    summary: str = ""
    data: dict = {}
    calls: list[LLMCall] = []
    seconds: float | None = None


class Entry(BaseModel):
    id: int
    seq: int
    turn: int
    scene: int = 0
    kind: Literal["player", "prose", "narration", "dialogue", "step", "system", "chapter"]
    speaker_id: str = ""
    speaker_ids: list[str] = _f("prose: characters who speak or act in it", [])
    prompt: str = ""  # prose: the exact final user message the writer answered (replayed in later histories)
    streaming: bool = False
    text: str = ""
    mood: str = ""
    audience: list[str] = _f("ids (incl. 'player') who perceived this entry", [])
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
    milestone_status: dict[str, str] = {}


ArcState = Literal["active", "finale", "awaiting_choice", "ended"]


class GameState(BaseModel):
    game_id: str
    title: str = ""
    created_at: str = ""
    card_id: str
    run_id: str
    player: PlayerProfile
    base: SessionState
    card_first_mes: str = ""
    epoch: int = 0  # bumped on undo so clients know to reload
    turn: int = 0
    seq: int = 0
    scene: SceneSnapshot = Field(default_factory=SceneSnapshot)
    scene_index: int = 0
    scene_summaries: list[str] = []
    thread_status: dict[str, str] = {}
    milestone_status: dict[str, str] = {}
    arc: DirectorArc = Field(default_factory=DirectorArc)
    arc_revisions: list[ArcRevision] = []
    current_beat: BeatCandidate | None = None
    actor_directions: dict[str, str] = {}
    ledger: list[EventRecord] = []
    knowledge: dict[str, list[str]] = {}
    npc_state: dict[str, NPCRuntime] = {}
    transcript: list[Entry] = []
    force_director: bool = True
    last_director_turn: int = -100
    last_milestone_turn: int = 0
    # --- 0.2.0: pacing, prose, chapters ---
    version: str = "0.1.0"
    threads: list[Thread] = []
    turn_summaries: dict[int, str] = {}
    scene_start_turn: int = 0
    last_advance_turn: int = 0
    beat_status: str = "in_progress"
    beat_history: list[str] = []  # kinds of the beats chosen so far
    used_surprise_ids: list[str] = []
    avoid_phrases: list[str] = []
    chapter: int = 1
    chapter_title: str = ""
    chapters: list[Chapter] = []
    arc_state: ArcState = "active"
    finale_ending: str = ""
    finale_turn: int = 0
    chapter_first_scene: int = 0  # index into scene_summaries where the current chapter starts
    busy: bool = False
    current_step: str = ""

    @model_validator(mode="after")
    def _upgrade(self):
        if not self.threads and self.base.threads:  # 0.1.0 saves kept threads only in base
            self.threads = [t.model_copy(deep=True) for t in self.base.threads]
        return self

    @property
    def scene_turns(self) -> int:
        return self.turn - self.scene_start_turn
