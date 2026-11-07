import asyncio

import pytest

from agentic_tavern.config import LLMConfig
from agentic_tavern.game import engine, store
from agentic_tavern.game import prompts as P
from agentic_tavern.game import writer as W
from agentic_tavern.game.models import (
    AcceptedEvent,
    ActorProposal,
    Adjudication,
    BeatCandidate,
    BeatSheet,
    ChapterPlan,
    ContinuityCheck,
    ContinuityIssue,
    DirectorTurn,
    GameState,
    MilestoneUpdate,
    Moment,
    NarrationPlan,
    PlayerAction,
    Rejection,
    Reveal,
    SceneUpdate,
)
from agentic_tavern.llm import LLMError, Models
from agentic_tavern.models import (
    CharacterRecord,
    DirectorArc,
    Goals,
    LLMCall,
    Milestone,
    PlayerProfile,
    SceneSnapshot,
    SeedEvent,
    SessionState,
    Thread,
    Voice,
)


def make_base() -> SessionState:
    return SessionState(
        card_id="test-card", card_name="Test", source_file="t.png", run_id="run1",
        player=PlayerProfile(name="Kael"),
        characters=[
            CharacterRecord(id="lucy", name="Lucy Kushinada", source_card_id="test-card", role="primary",
                            goals=Goals(immediate=["keep the shard"]), secrets=["SECRET-works-for-arasaka"],
                            fears=["FEAR-the-moon"], backstory="BACKSTORY-orphan", appearance="silver bob",
                            voice=Voice(sample_lines=["Took you long enough."])),
            CharacterRecord(id="maine", name="Maine", source_card_id="test-card", role="secondary"),
            CharacterRecord(id="kiwi", name="Kiwi", source_card_id="test-card", role="secondary"),
        ],
        threads=[Thread(id="t1", title="The shard"), Thread(id="t2", title="The debt")],
        scene=SceneSnapshot(location="Bar", present_character_ids=["lucy", "maine", "player"], notable_objects=["a shard"]),
        arc=DirectorArc(premise="p", milestones=[Milestone(id="m1", title="Deal"), Milestone(id="m2", title="Crew")]),
        events=[SeedEvent(id="e1", description="Lucy stole the shard", actor_ids=["lucy"], witness_ids=["player"])],
    )


class FakeLLM:
    """Returns queued outputs per stage; records every call in the given trace like the real client."""

    def __init__(self, outputs: dict[str, list], prose: list | None = None, model: str = "fake-planner"):
        self.outputs = outputs
        self.prose_outputs = prose or []
        self.calls: list[str] = []
        self.prose_messages: list[list[dict]] = []
        self.config = LLMConfig(base_url="http://fake/v1", api_key="x", model=model)

    async def structured(self, *, stage, label, system, user, output, trace, **_):
        self.calls.append(label)
        trace.append(LLMCall(stage=stage, label=label, messages=[{"role": "user", "content": user}], ok=True))
        if stage == "continuity" and not self.outputs.get("continuity"):
            return ContinuityCheck()  # default: the editor finds nothing
        result = self.outputs[stage].pop(0)
        assert isinstance(result, output)
        return result

    async def prose(self, *, stage, label, messages, trace, on_delta=None, **_):
        self.calls.append(label)
        self.prose_messages.append(messages)
        trace.append(LLMCall(stage=stage, label=label, messages=messages, ok=True, completion_tokens=10, latency_s=1.0))
        result = self.prose_outputs.pop(0)
        if isinstance(result, Exception):
            raise result
        if on_delta:
            on_delta(result[: len(result) // 2])
            on_delta(result)
        return result


def models(planner: FakeLLM, writer: FakeLLM | None = None) -> Models:
    return Models(planner, writer)  # type: ignore[arg-type]


def last_prose(game):
    return next(e for e in reversed(game.transcript) if e.kind == "prose")


def sheet(**kw) -> BeatSheet:
    defaults = {"outcome": "Lucy takes the bait.", "closing_hook": "She waits.",
                "moments": [Moment(who="lucy", does="leans in", says="asks what it is worth")]}
    return BeatSheet(**(defaults | kw))


@pytest.fixture
def game():
    return engine.new_game(make_base(), "first message")


def test_new_game_seeds_knowledge_from_witnesses(game):
    assert game.knowledge["player"] == ["e1"]
    assert game.knowledge["lucy"] == ["e1"]  # actor knows too
    assert game.knowledge["maine"] == []
    assert game.milestone_status == {"m1": "pending", "m2": "pending"}
    assert game.npc_state["lucy"].current_intent == "keep the shard"
    assert [t.id for t in game.threads] == ["t1", "t2"]


def test_scheduler_scores_addressed_and_fairness(game):
    game.turn = 3
    game.npc_state["maine"].last_spoke_turn = 2
    action = PlayerAction(summary="talks", addressed_character_ids=["maine"])
    scores, picked = engine.schedule(game, action, urgent=set())
    by_id = {s["id"]: s for s in scores}
    assert by_id["maine"]["parts"]["addressed"] == 5
    assert by_id["lucy"]["parts"]["fairness"] == 1.5  # never spoke: 0.5 * turn
    assert "kiwi" not in by_id  # not present
    assert picked == ["maine", "lucy"]


def test_scheduler_can_pick_nobody(game):
    game.turn = 1
    _, picked = engine.schedule(game, PlayerAction(summary="looks around"), urgent=set())
    assert picked == []


def test_commit_knowledge_only_for_witnesses_and_reveal_recipients(game):
    game.turn = 1
    proposals = {"lucy": ActorProposal(intent="test", reveals=[Reveal(fact="I work for Maine", recipient_ids=["player"])])}
    res = Adjudication(
        accepted_events=[
            AcceptedEvent(description="Lucy whispers to Kael", actor_ids=["lucy"], witness_ids=["player"], public=False),
            AcceptedEvent(description="Glass breaks", actor_ids=[], public=True),
        ],
        scene_update=SceneUpdate(add_objects=["broken glass"], remove_objects=["shard"]),
        milestone_updates=[MilestoneUpdate(milestone_id="m1", status="reached")],
        turn_summary="Lucy whispers; glass breaks.",
    )
    changes = engine.commit(game, proposals, res, exits=["maine"])
    whisper, glass, reveal = game.ledger[1:]
    assert whisper.id in game.knowledge["player"] and whisper.id not in game.knowledge["maine"]
    assert glass.id in game.knowledge["maine"]  # public: everyone present
    assert reveal.source == "reveal" and reveal.id in game.knowledge["player"] and reveal.id not in game.knowledge["maine"]
    assert "broken glass" in game.scene.notable_objects and "a shard" not in game.scene.notable_objects
    assert "maine" not in game.scene.present_character_ids
    assert game.milestone_status["m1"] == "reached" and game.last_milestone_turn == 1 and game.last_advance_turn == 1
    assert game.npc_state["lucy"].last_spoke_turn == 1
    assert changes["milestones"] == ["m1 → reached"]
    assert game.turn_summaries[1] == "Lucy whispers; glass breaks."


def test_rejected_actor_reveals_are_not_recorded(game):
    proposals = {"lucy": ActorProposal(intent="x", reveals=[Reveal(fact="secret", recipient_ids=["player"])])}
    engine.commit(game, proposals, Adjudication(rejected=[Rejection(source="lucy", reason="no")]), exits=[])
    assert all(e.source != "reveal" for e in game.ledger)


def test_scene_close_forces_director_and_resets_scene_clock(game):
    game.force_director = False
    game.turn = 4
    engine.commit(game, {}, Adjudication(scene_closed=True, scene_summary="They left."), exits=[])
    assert game.scene_index == 1 and game.scene_summaries == ["They left."] and game.force_director
    assert game.scene_start_turn == 4 and game.scene_turns == 0
    assert engine.director_reason(game, PlayerAction(summary="x")) == "scene start"


def test_director_reason_triggers(game):
    game.force_director = False
    game.turn, game.last_director_turn, game.last_advance_turn = 2, 1, 1
    # 0.2.0: a merely "material" action no longer calls the director; beat status and stalls do
    assert engine.director_reason(game, PlayerAction(summary="x", materiality="material")) == ""
    game.beat_status = "landed"
    assert engine.director_reason(game, PlayerAction(summary="x")) == "previous beat landed"
    game.beat_status = "in_progress"
    game.turn = 4
    assert engine.director_reason(game, PlayerAction(summary="x")).startswith("story stalling")
    game.last_advance_turn = 4
    assert engine.director_reason(game, PlayerAction(summary="x", leaves_scene=True)) == "player changes the scene"


def test_director_records_beat_history_and_surprises(game):
    engine._apply_director(game, DirectorTurn(candidates=[BeatCandidate(description="ambush", kind="surprise", surprise_id="s1")]))
    assert game.beat_history == ["surprise"] and game.used_surprise_ids == ["s1"] and game.beat_status == "in_progress"
    assert "Recent beat kinds (oldest first): surprise" in P.pacing(game)


def test_pacing_flags_long_scenes_and_stalls(game):
    game.turn, game.last_advance_turn = P.SCENE_SOFT_TURNS, 0
    text = P.pacing(game)
    assert "SCENE HAS RUN LONG" in text and "STALLING" in text


def test_agency_violations():
    assert engine.agency_violations("You nod slowly and take the shard.", "Kael", "I look at her") != []
    assert engine.agency_violations("You take the shard. Lucy smirks.", "Kael", "I take the shard") == []
    assert engine.agency_violations("Kael decides to stay.", "Kael", "hmm") != []
    assert W.agency_violations("You step inside.", "Kael", "I look", strong_only=True) == []  # weak verb only
    assert engine.agency_violations("Lucy shrugs. \"You took the job, you said yes.\"", "Kael", "hmm") == []  # NPC speech


def test_full_opening_and_turn_with_fake_llm(game):
    planner = FakeLLM({
        "opening": [NarrationPlan(beat_sheet=sheet(outcome=""))],
        "interpreter": [PlayerAction(summary="Kael asks for the shard", speech="Give it back.", observable_by_npcs="Kael: Give it back.",
                                     addressed_character_ids=["Lucy"], materiality="material")],
        "director": [DirectorTurn(candidates=[BeatCandidate(description="Lucy bargains", thread_id="t1")], scene_goal="bargain",
                                  enter_character_ids=["kiwi"])],
        "actor": [ActorProposal(intent="bargain", speech_intent="asks what it's worth", mood="amused"),
                  ActorProposal(intent="watch", mood="bored", action="sits down")],
        "adjudicator": [Adjudication(beat_sheet=sheet(), turn_summary="Kael demands the shard; Lucy bargains.", beat_status="landed",
                                     accepted_events=[AcceptedEvent(description="Kiwi arrives", actor_ids=["kiwi"], public=True)])],
    })
    writer = FakeLLM({}, prose=['Neon hums. Lucy looks up. "Took you long enough."',
                                'Lucy leans in. "What\'s it worth to you?" You lean on the bar.'], model="fake-writer")
    m = models(planner, writer)
    asyncio.run(engine.start_game(game, m))
    assert [e.kind for e in game.transcript] == ["step", "step", "step", "prose", "step"]  # seed, plan, writer, prose, continuity
    opening = game.transcript[3]
    assert opening.speaker_ids == ["lucy"] and not opening.streaming and opening.text.startswith("Neon")

    asyncio.run(engine.run_turn(game, "Give it back.", m))
    steps = [e.step for e in game.transcript if e.kind == "step"]
    names = [s.name for s in steps]
    assert names[4:7] == ["interpreter", "director", "scheduler"]
    assert names[-5:] == ["adjudicator", "commit", "writer", "continuity", "validate"]
    assert all(s.status in ("done", "skipped") for s in steps)
    assert "kiwi" in game.scene.present_character_ids  # entered via director
    assert next(s for s in steps if s.name == "scheduler").data["picked"][0] == "lucy"  # first name -> id
    assert game.turn_summaries[1].startswith("Kael demands") and game.beat_status == "landed"
    assert game.last_advance_turn == 1  # an advance beat landed
    warnings = steps[-1].data["warnings"]
    assert any("act for the player" in w for w in warnings)  # "You lean" was not typed (weak: warn, no retry)
    assert any("Kiwi" in w and "dropped" in w for w in warnings)  # Kiwi's action is not in the beat sheet
    # the writer got a roleplay-style chat: system, previous prose, then the player's message + narrator note
    msgs = writer.prose_messages[-1]
    assert [x["role"] for x in msgs] == ["system", "user", "assistant", "user"]
    assert msgs[-1]["content"].startswith("Give it back.") and "[Narrator note" in msgs[-1]["content"]
    # the planner never wrote prose; the writer never got JSON work
    assert all("writer" not in c for c in planner.calls) and all(c.startswith("writer") for c in writer.calls)
    assert all(e.seq > 0 for e in game.transcript) and len({e.seq for e in game.transcript}) == len(game.transcript)


def test_writer_never_sees_secrets(game):
    game.scene.present_character_ids.append("kiwi")
    text = "\n".join(m["content"] for m in W.writer_messages(game, "hello", sheet()))
    assert "silver bob" in text and "Took you long enough." in text  # looks and voice: yes
    for private in ("SECRET-", "FEAR-", "BACKSTORY-", "keep the shard"):
        assert private not in text  # secrets, fears, backstory, goals: never


def test_writer_retries_once_on_missing_quotes_and_player_speech(game):
    writer = FakeLLM({}, prose=["Lucy asks what it is worth. You say yes.", 'Lucy leans in. "What is it worth?"'])
    warnings = asyncio.run(engine.write_prose(game, models(FakeLLM({}), writer), sheet(), player_text="hi"))
    assert len(writer.prose_messages) == 2
    assert "Important:" in writer.prose_messages[1][-1]["content"]  # correction note on the retry
    assert last_prose(game).text == 'Lucy leans in. "What is it worth?"' and warnings == []
    titles = [e.step.title for e in game.transcript if e.kind == "step"]
    assert titles == ["Writer · fake-planner", "Continuity", "Writer · fake-planner · rewrite", "Continuity · re-check"]


def test_writer_falls_back_to_planner(game):
    planner = FakeLLM({}, prose=['Lucy shrugs. "Fine."'])
    writer = FakeLLM({}, prose=[LLMError("down")], model="local")
    warnings = asyncio.run(engine.write_prose(game, models(planner, writer), sheet(), player_text="hi"))
    assert last_prose(game).text == 'Lucy shrugs. "Fine."'
    assert any("planner model wrote" in w for w in warnings)


def test_continuity_rewrite_requested_by_planner(game):
    issue = ContinuityIssue(kind="secret_leak", quote="works for Arasaka", problem="leaks Lucy's secret",
                            fix="do not mention who Lucy works for")
    planner = FakeLLM({"continuity": [ContinuityCheck(issues=[issue], verdict="rewrite"),
                                      ContinuityCheck(issues=[], verdict="ok")]})
    writer = FakeLLM({}, prose=['Lucy smiles. "I work for Arasaka."', 'Lucy smiles. "What is it worth?"'])
    warnings = asyncio.run(engine.write_prose(game, models(planner, writer), sheet(), player_text="hi", facts=["Lucy smiles"]))
    assert len(writer.prose_messages) == 2
    assert "do not mention who Lucy works for" in writer.prose_messages[1][-1]["content"]
    assert planner.calls == ["continuity check", "continuity check (re-check)"]
    assert last_prose(game).text == 'Lucy smiles. "What is it worth?"' and warnings == []


def test_continuity_minor_issues_only_warn(game):
    issue = ContinuityIssue(kind="invented_fact", quote="a cat", problem="a cat appears", fix="drop the cat")
    planner = FakeLLM({"continuity": [ContinuityCheck(issues=[issue], verdict="minor")]})
    writer = FakeLLM({}, prose=['A cat watches. Lucy leans in. "Worth?"'])
    warnings = asyncio.run(engine.write_prose(game, models(planner, writer), sheet(), player_text="hi"))
    assert len(writer.prose_messages) == 1 and any("invented_fact" in w for w in warnings)


def test_continuity_failure_is_advisory(game):
    class Broken(FakeLLM):
        async def structured(self, **kw):
            raise LLMError("planner down")
    writer = FakeLLM({}, prose=['Lucy leans in. "Worth?"'])
    warnings = asyncio.run(engine.write_prose(game, models(Broken({}), writer), sheet(), player_text="hi"))
    assert last_prose(game).text == 'Lucy leans in. "Worth?"'
    assert any("continuity check failed" in w for w in warnings)


def test_continuity_prompt_sees_secrets_writer_does_not(game):
    prompt = P.continuity_user(game, "prose", sheet(), "hi", [], "")
    assert "SECRET-works-for-arasaka" in prompt  # the editor must know secrets to catch leaks
    assert "Kael" in P.continuity_system(game)


def test_continuity_can_be_disabled(game, monkeypatch):
    monkeypatch.setattr(engine, "CONTINUITY_CHECK", False)
    planner = FakeLLM({})
    asyncio.run(engine.write_prose(game, models(planner, FakeLLM({}, prose=['Lucy leans in. "Worth?"'])), sheet()))
    assert planner.calls == []  # deterministic checks still run, the planner is not called


def test_repeated_phrases_and_quote_checks():
    prev = ["The neon light flickers across her face as she smiles."]
    assert W.repeated_phrases("Again the neon light flickers across her face as rain falls.", prev) == [
        "the neon light flickers across her face as"]
    assert W.repeated_phrases("Something new entirely happens here today.", prev) == []
    assert W.quote_issues('She says "hi', sheet()) != []
    assert W.quote_issues("No speech at all.", sheet(moments=[Moment(who="lucy", does="waits")])) == []


def test_transcript_uses_summaries_for_older_turns(game):
    for t in range(1, 6):
        game.turn = t
        engine._add(game, "player", text=f"input {t}", audience=["player", "lucy"])
        engine._add(game, "prose", text=f"prose {t}", audience=["player", "lucy"])
        game.turn_summaries[t] = f"summary {t}"
    text = P.transcript(game)
    assert "summary 1" in text and "prose 1" not in text and "prose 5" in text and "summary 5" not in text
    actor_view = P.transcript(game, viewer="lucy")
    assert "summary" not in actor_view and "prose 5" in actor_view


def test_arc_completion_finale_and_choice(game):
    game.turn = 3
    engine.commit(game, {}, Adjudication(milestone_updates=[MilestoneUpdate(milestone_id="m1", status="reached"),
                                                            MilestoneUpdate(milestone_id="m2", status="abandoned")]), exits=[])
    assert game.arc_state == "finale" and game.force_director
    assert engine.director_reason(game, PlayerAction(summary="x")).startswith("arc complete")
    engine._apply_director(game, DirectorTurn(candidates=[BeatCandidate(description="showdown")], finale_ending="Lucy leaves"))
    assert game.finale_ending == "Lucy leaves" and not game.force_director
    game.turn = 4
    engine.commit(game, {}, Adjudication(scene_closed=True, scene_summary="It ended."), exits=[])
    assert game.arc_state == "awaiting_choice"


def test_continue_story_starts_new_chapter(game):
    game.arc_state, game.finale_ending, game.turn = "awaiting_choice", "Lucy leaves", 5
    plan = ChapterPlan(title="Moonfall", previous_summary="Lucy left.", time_skip="a month",
                       scene=SceneSnapshot(location="Moon", present_character_ids=["Lucy"]),
                       new_threads=[Thread(id="t1", title="Clash")],  # id collides: renamed
                       arc=DirectorArc(premise="p2", milestones=[Milestone(id="m1", title="Land")]))
    planner = FakeLLM({"arc_planner": [plan], "chapter_opening": [NarrationPlan(beat_sheet=sheet())]})
    writer = FakeLLM({}, prose=['The moon. Lucy turns. "You came."'])
    asyncio.run(engine.continue_story(game, models(planner, writer)))
    assert game.chapter == 2 and game.chapters[0].ending == "Lucy leaves" and game.arc_state == "active"
    assert game.arc.milestones[0].id == "c2m1" and game.milestone_status == {"c2m1": "pending"}
    assert [t.id for t in game.threads] == ["t1", "t2", "t2a"] and game.thread_status["t2a"] == "open"
    assert game.scene.present_character_ids == ["lucy", "player"] and game.force_director
    assert any(e.kind == "chapter" and "Moonfall" in e.text for e in game.transcript)
    assert "Chapter 1 (untitled): Lucy left." in P.scene_history(game)


def test_end_story_locks_game(game):
    game.arc_state = "awaiting_choice"
    planner = FakeLLM({"epilogue": [NarrationPlan(beat_sheet=sheet())]})
    asyncio.run(engine.end_story(game, models(planner, FakeLLM({}, prose=['Years later. "Goodbye," Lucy says.']))))
    assert game.arc_state == "ended" and game.transcript[-1].text == "The End"


def test_old_saves_still_load(game):
    data = game.model_dump(exclude={"threads", "version", "turn_summaries", "arc_state", "chapter"})
    data["turn"] = 1
    data["transcript"] = [{"id": 0, "seq": 1, "turn": 0, "kind": "dialogue", "speaker_id": "lucy", "text": "Hi."}]
    old = GameState.model_validate(data)
    assert [t.id for t in old.threads] == ["t1", "t2"] and old.arc_state == "active" and old.version == "0.1.0"
    history = [m["content"] for m in W.writer_messages(old, "x", sheet()) if m["role"] == "assistant"]
    assert history == ['Lucy Kushinada: "Hi."']


def test_store_roundtrip_and_undo(game, tmp_path, monkeypatch):
    monkeypatch.setattr(store, "GAMES_DIR", tmp_path)
    game.turn_summaries[1] = "x"
    store.save(game)
    store.snapshot(game)  # before turn 1
    game.turn = 1
    engine.add_system(game, "after turn 1")
    store.save(game)
    loaded = store.load(game.game_id)
    assert loaded.turn == 1 and loaded.turn_summaries == {1: "x"}
    previous = store.pop_snapshot(game)
    assert previous.turn == 0 and all(e.text != "after turn 1" for e in previous.transcript)
    assert store.pop_snapshot(previous) is None
    assert store.list_games()[0]["game_id"] == game.game_id
