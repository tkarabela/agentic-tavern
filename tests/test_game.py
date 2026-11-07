import asyncio
from typing import Any

import pytest

from agentic_tavern import ingest
from agentic_tavern.cards import NormalizedCard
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
    CarriedItem,
    ChapterPlan,
    ContinuityCheck,
    ContinuityIssue,
    DirectorTurn,
    EventRecord,
    GameState,
    MilestoneUpdate,
    Moment,
    NarrationPlan,
    PlayerAction,
    Rejection,
    Reveal,
    SceneUpdate,
    StepInfo,
)
from agentic_tavern.llm import LLMError, Models
from agentic_tavern.models import (
    CardAnalysis,
    DirectorArc,
    DirectorPlan,
    LLMCall,
    Milestone,
    NPCView,
    PlayerIntegration,
    SceneSnapshot,
    SessionState,
    Thread,
)


class FakeLLM:
    """Returns queued outputs per stage; records every call in the given trace like the real client."""

    def __init__(
        self, outputs: dict[str, list], prose: list | None = None, model: str = "fake-planner"
    ):
        self.outputs = outputs
        self.prose_outputs = prose or []
        self.calls: list[str] = []
        self.prose_messages: list[list[dict]] = []
        self.config = LLMConfig(base_url="http://fake/v1", api_key="x", model=model)

    def describe(self):
        return {"model": self.config.model, "source": "test", "context": None}

    async def structured(self, *, stage, label, system, user, output, trace, **_):
        self.calls.append(label)
        trace.append(
            LLMCall(stage=stage, label=label, messages=[{"role": "user", "content": user}], ok=True)
        )
        if stage == "continuity" and not self.outputs.get("continuity"):
            return ContinuityCheck()  # default: the editor finds nothing
        result = self.outputs[stage].pop(0)
        assert isinstance(result, output)
        return result

    async def prose(self, *, stage, label, messages, trace, on_delta=None, **_):
        self.calls.append(label)
        self.prose_messages.append(messages)
        trace.append(
            LLMCall(
                stage=stage,
                label=label,
                messages=messages,
                ok=True,
                completion_tokens=10,
                latency_s=1.0,
            )
        )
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


def sheet(**kw: Any) -> BeatSheet:
    defaults: dict[str, Any] = {
        "outcome": "Lucy takes the bait.",
        "closing_hook": "She waits.",
        "moments": [Moment(who="lucy", does="leans in", says="asks what it is worth")],
    }
    return BeatSheet(**(defaults | kw))


@pytest.fixture
def game(base_state: SessionState) -> GameState:
    return engine.new_game(base_state, "first message")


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
    proposals = {
        "lucy": ActorProposal(
            intent="test", reveals=[Reveal(fact="I work for Maine", recipient_ids=["player"])]
        )
    }
    res = Adjudication(
        accepted_events=[
            AcceptedEvent(
                description="Lucy whispers to Kael",
                actor_ids=["lucy"],
                witness_ids=["player"],
                public=False,
            ),
            AcceptedEvent(description="Glass breaks", actor_ids=[], public=True),
        ],
        scene_update=SceneUpdate(objects=["broken glass", "a shard"]),
        milestone_updates=[MilestoneUpdate(milestone_id="m1", status="reached")],
        turn_summary="Lucy whispers; glass breaks.",
    )
    res.scene_update.remove_present_ids = ["maine"]
    changes = engine.commit(game, proposals, res)
    whisper, glass, reveal = game.ledger[1:]
    assert whisper.id in game.knowledge["player"] and whisper.id not in game.knowledge["maine"]
    assert glass.id in game.knowledge["maine"]  # public: everyone present
    assert (
        reveal.source == "reveal"
        and reveal.id in game.knowledge["player"]
        and reveal.id not in game.knowledge["maine"]
    )
    assert game.scene.notable_objects == ["broken glass", "a shard"]
    assert "maine" not in game.scene.present_character_ids
    assert (
        game.milestone_status["m1"] == "reached"
        and game.last_milestone_turn == 1
        and game.last_advance_turn == 1
    )
    assert game.npc_state["lucy"].last_spoke_turn == 1
    assert changes["milestones"] == ["m1 → reached"]
    assert game.turn_summaries[1] == "Lucy whispers; glass breaks."


def test_rejected_actor_reveals_are_not_recorded(game):
    proposals = {
        "lucy": ActorProposal(intent="x", reveals=[Reveal(fact="secret", recipient_ids=["player"])])
    }
    engine.commit(game, proposals, Adjudication(rejected=[Rejection(source="lucy", reason="no")]))
    assert all(e.source != "reveal" for e in game.ledger)


def test_scene_close_forces_director_and_resets_scene_clock(game):
    game.force_director = False
    game.turn = 4
    engine.commit(game, {}, Adjudication(scene_closed=True, scene_summary="They left."))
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
    assert engine.director_reason(game, PlayerAction(summary="x")).startswith("story idling")
    game.last_advance_turn = 4
    assert (
        engine.director_reason(game, PlayerAction(summary="x", leaves_scene=True))
        == "player changes the scene"
    )


def test_director_records_beat_history_and_surprises(game):
    engine._apply_director(
        game,
        DirectorTurn(
            candidates=[BeatCandidate(description="ambush", kind="surprise", surprise_id="s1")]
        ),
    )
    assert (
        game.beat_history == ["surprise"]
        and game.used_surprise_ids == ["s1"]
        and game.beat_status == "in_progress"
    )
    assert game.pressure_history == ["medium"]
    assert "Recent beats, kind/pressure (oldest first): surprise/medium" in P.pacing(game)


def test_pacing_flags_long_scenes_and_stalls(game):
    game.turn, game.last_advance_turn = P.SCENE_SOFT_TURNS, 0
    text = P.pacing(game)
    assert "SCENE HAS RUN LONG" in text and "IDLING" in text


def test_agency_violations():
    assert (
        engine.agency_violations("You nod slowly and take the shard.", "Kael", "I look at her")
        != []
    )
    assert (
        engine.agency_violations("You take the shard. Lucy smirks.", "Kael", "I take the shard")
        == []
    )
    assert engine.agency_violations("Kael decides to stay.", "Kael", "hmm") != []
    assert (
        W.agency_violations("You step inside.", "Kael", "I look", strong_only=True) == []
    )  # weak verb only
    assert (
        engine.agency_violations('Lucy shrugs. "You took the job, you said yes."', "Kael", "hmm")
        == []
    )  # NPC speech


def test_full_opening_and_turn_with_fake_llm(game):
    planner = FakeLLM(
        {
            "opening": [NarrationPlan(beat_sheet=sheet(outcome=""))],
            "interpreter": [
                PlayerAction(
                    summary="Kael asks for the shard",
                    speech="Give it back.",
                    observable_by_npcs="Kael: Give it back.",
                    addressed_character_ids=["Lucy"],
                    materiality="material",
                )
            ],
            "director": [
                DirectorTurn(
                    candidates=[BeatCandidate(description="Lucy bargains", thread_id="t1")],
                    scene_goal="bargain",
                    enter_character_ids=["kiwi"],
                )
            ],
            "actor": [
                ActorProposal(
                    intent="bargain", speech_intent="asks what it's worth", mood="amused"
                ),
                ActorProposal(intent="watch", mood="bored", action="sits down"),
            ],
            "adjudicator": [
                Adjudication(
                    beat_sheet=sheet(),
                    turn_summary="Kael demands the shard; Lucy bargains.",
                    beat_status="landed",
                    accepted_events=[
                        AcceptedEvent(description="Kiwi arrives", actor_ids=["kiwi"], public=True)
                    ],
                )
            ],
        }
    )
    writer = FakeLLM(
        {},
        prose=[
            'Neon hums. Lucy looks up. "Took you long enough."',
            'Lucy leans in. "What\'s it worth to you?" You lean on the bar.',
        ],
        model="fake-writer",
    )
    m = models(planner, writer)
    asyncio.run(engine.start_game(game, m))
    assert [e.kind for e in game.transcript] == [
        "step",
        "step",
        "step",
        "prose",
        "step",
    ]  # seed, plan, writer, prose, continuity
    opening = game.transcript[3]
    assert (
        opening.speaker_ids == ["lucy"]
        and not opening.streaming
        and opening.text.startswith("Neon")
    )

    asyncio.run(engine.run_turn(game, "Give it back.", m))
    steps = [e.step for e in game.transcript if e.kind == "step"]
    names = [s.name for s in steps]
    assert names[4:7] == ["interpreter", "director", "scheduler"]
    assert names[-5:] == ["adjudicator", "commit", "writer", "continuity", "validate"]
    assert all(s.status in ("done", "skipped") for s in steps)
    assert "kiwi" in game.scene.present_character_ids  # entered via director
    assert (
        next(s for s in steps if s.name == "scheduler").data["picked"][0] == "lucy"
    )  # first name -> id
    assert game.turn_summaries[1].startswith("Kael demands") and game.beat_status == "landed"
    assert game.last_advance_turn == 1  # an advance beat landed
    warnings = steps[-1].data["warnings"]
    assert any(
        "act for the player" in w for w in warnings
    )  # "You lean" was not typed (weak: warn, no retry)
    assert any(
        "Kiwi" in w and "dropped" in w for w in warnings
    )  # Kiwi's action is not in the beat sheet
    # the writer got a roleplay-style chat: system, previous prose, then the player's message + narrator note
    msgs = writer.prose_messages[-1]
    assert [x["role"] for x in msgs] == ["system", "user", "assistant", "user"]
    assert (
        msgs[-1]["content"].startswith("Give it back.") and "[Narrator note" in msgs[-1]["content"]
    )
    # the planner never wrote prose; the writer never got JSON work
    assert all("writer" not in c for c in planner.calls) and all(
        c.startswith("writer") for c in writer.calls
    )
    assert all(e.seq > 0 for e in game.transcript) and len({e.seq for e in game.transcript}) == len(
        game.transcript
    )


def test_writer_never_sees_secrets(game):
    game.scene.present_character_ids.append("kiwi")
    text = "\n".join(m["content"] for m in W.writer_messages(game, "hello", sheet()))
    assert "silver bob" in text and "Took you long enough." in text  # looks and voice: yes
    for private in ("SECRET-", "FEAR-", "BACKSTORY-", "keep the shard"):
        assert private not in text  # secrets, fears, backstory, goals: never


def test_writer_retries_once_on_missing_quotes_and_player_speech(game):
    writer = FakeLLM(
        {}, prose=["Lucy asks what it is worth. You say yes.", 'Lucy leans in. "What is it worth?"']
    )
    warnings = asyncio.run(
        engine.write_prose(game, models(FakeLLM({}), writer), sheet(), player_text="hi")
    )
    assert len(writer.prose_messages) == 2
    assert "Important:" in writer.prose_messages[1][-1]["content"]  # correction note on the retry
    assert last_prose(game).text == 'Lucy leans in. "What is it worth?"' and warnings == []
    titles = [e.step.title for e in game.transcript if e.kind == "step"]
    assert titles == [
        "Writer · fake-planner",
        "Continuity",
        "Writer · fake-planner · rewrite",
        "Continuity · re-check",
    ]


def test_writer_falls_back_to_planner(game):
    planner = FakeLLM({}, prose=['Lucy shrugs. "Fine."'])
    writer = FakeLLM({}, prose=[LLMError("down")], model="local")
    warnings = asyncio.run(
        engine.write_prose(game, models(planner, writer), sheet(), player_text="hi")
    )
    assert last_prose(game).text == 'Lucy shrugs. "Fine."'
    assert any("planner model wrote" in w for w in warnings)


def test_continuity_rewrite_requested_by_planner(game):
    issue = ContinuityIssue(
        kind="secret_leak",
        quote="works for Arasaka",
        problem="leaks Lucy's secret",
        fix="do not mention who Lucy works for",
    )
    planner = FakeLLM(
        {
            "continuity": [
                ContinuityCheck(issues=[issue], verdict="rewrite"),
                ContinuityCheck(issues=[], verdict="ok"),
            ]
        }
    )
    writer = FakeLLM(
        {}, prose=['Lucy smiles. "I work for Arasaka."', 'Lucy smiles. "What is it worth?"']
    )
    warnings = asyncio.run(
        engine.write_prose(
            game, models(planner, writer), sheet(), player_text="hi", facts=["Lucy smiles"]
        )
    )
    assert len(writer.prose_messages) == 2
    assert "do not mention who Lucy works for" in writer.prose_messages[1][-1]["content"]
    assert planner.calls == ["continuity check", "continuity check (re-check)"]
    assert last_prose(game).text == 'Lucy smiles. "What is it worth?"' and warnings == []


def test_continuity_minor_issues_only_warn(game):
    issue = ContinuityIssue(
        kind="invented_fact", quote="a cat", problem="a cat appears", fix="drop the cat"
    )
    planner = FakeLLM({"continuity": [ContinuityCheck(issues=[issue], verdict="minor")]})
    writer = FakeLLM({}, prose=['A cat watches. Lucy leans in. "Worth?"'])
    warnings = asyncio.run(
        engine.write_prose(game, models(planner, writer), sheet(), player_text="hi")
    )
    assert len(writer.prose_messages) == 1 and any("invented_fact" in w for w in warnings)


def test_continuity_failure_is_advisory(game):
    class Broken(FakeLLM):
        async def structured(self, **kw):
            raise LLMError("planner down")

    writer = FakeLLM({}, prose=['Lucy leans in. "Worth?"'])
    warnings = asyncio.run(
        engine.write_prose(game, models(Broken({}), writer), sheet(), player_text="hi")
    )
    assert last_prose(game).text == 'Lucy leans in. "Worth?"'
    assert any("continuity check failed" in w for w in warnings)


def test_continuity_prompt_sees_secrets_writer_does_not(game):
    prompt = P.continuity_user(game, "prose", sheet(), "hi", [], "")
    assert "SECRET-works-for-arasaka" in prompt  # the editor must know secrets to catch leaks
    assert "Kael" in P.continuity_system(game)


def test_agency_keyword_hits_are_judged_by_the_editor(game):
    # "until you answer" trips the keyword check; the editor says it is fine, so no rewrite happens
    planner = FakeLLM({"continuity": [ContinuityCheck(verdict="ok")]})
    writer = FakeLLM({}, prose=['Lucy waits. "Well?" She will not move until you answer her.'])
    warnings = asyncio.run(
        engine.write_prose(game, models(planner, writer), sheet(), player_text="hi")
    )
    assert len(writer.prose_messages) == 1 and warnings == []
    step = next(e.step for e in game.transcript if e.kind == "step" and e.step.name == "continuity")
    assert step.data["suspects"] and not step.data["rewrite"]


def test_agency_keyword_hits_force_a_rewrite_without_the_editor(game, monkeypatch):
    monkeypatch.setattr(engine, "CONTINUITY_CHECK", False)
    writer = FakeLLM({}, prose=['"Fine," you say. Lucy nods.', 'Lucy nods. "Fine."'])
    asyncio.run(engine.write_prose(game, models(FakeLLM({}), writer), sheet(), player_text="hi"))
    assert len(writer.prose_messages) == 2


def test_continuity_can_be_disabled(game, monkeypatch):
    monkeypatch.setattr(engine, "CONTINUITY_CHECK", False)
    planner = FakeLLM({})
    asyncio.run(
        engine.write_prose(
            game, models(planner, FakeLLM({}, prose=['Lucy leans in. "Worth?"'])), sheet()
        )
    )
    assert planner.calls == []  # deterministic checks still run, the planner is not called


def test_repeated_phrases_and_quote_checks():
    prev = ["The neon light flickers across her face as she smiles."]
    assert W.repeated_phrases(
        "Again the neon light flickers across her face as rain falls.", prev
    ) == ["the neon light flickers across her face as"]
    assert W.repeated_phrases("Something new entirely happens here today.", prev) == []
    assert W.quote_issues('She says "hi', sheet()) != []
    assert (
        W.quote_issues("No speech at all.", sheet(moments=[Moment(who="lucy", does="waits")])) == []
    )


def test_transcript_uses_summaries_for_older_turns(game):
    for t in range(1, 6):
        game.turn = t
        engine._add(game, "player", text=f"input {t}", audience=["player", "lucy"])
        engine._add(game, "prose", text=f"prose {t}", audience=["player", "lucy"])
        game.turn_summaries[t] = f"summary {t}"
    text = P.transcript(game)
    assert (
        "summary 1" in text
        and "prose 1" not in text
        and "prose 5" in text
        and "summary 5" not in text
    )
    actor_view = P.transcript(game, viewer="lucy")
    assert "summary" not in actor_view and "prose 5" in actor_view


def test_arc_completion_finale_and_choice(game):
    game.turn = 3
    engine.commit(
        game,
        {},
        Adjudication(
            milestone_updates=[
                MilestoneUpdate(milestone_id="m1", status="reached"),
                MilestoneUpdate(milestone_id="m2", status="abandoned"),
            ]
        ),
    )
    assert game.arc_state == "finale" and game.force_director
    assert engine.director_reason(game, PlayerAction(summary="x")).startswith("arc complete")
    engine._apply_director(
        game,
        DirectorTurn(
            candidates=[BeatCandidate(description="showdown")], finale_ending="Lucy leaves"
        ),
    )
    assert game.finale_ending == "Lucy leaves" and not game.force_director
    game.turn = 4
    engine.commit(game, {}, Adjudication(scene_closed=True, scene_summary="It ended."))
    assert game.arc_state == "awaiting_choice"


def test_continue_story_starts_new_chapter(game):
    game.arc_state, game.finale_ending, game.turn = "awaiting_choice", "Lucy leaves", 5
    plan = ChapterPlan(
        title="Moonfall",
        previous_summary="Lucy left.",
        time_skip="a month",
        scene=SceneSnapshot(location="Moon", present_character_ids=["Lucy"]),
        new_threads=[Thread(id="t1", title="Clash")],  # id collides: renamed
        arc=DirectorArc(premise="p2", milestones=[Milestone(id="m1", title="Land")]),
    )
    planner = FakeLLM(
        {"arc_planner": [plan], "chapter_opening": [NarrationPlan(beat_sheet=sheet())]}
    )
    writer = FakeLLM({}, prose=['The moon. Lucy turns. "You came."'])
    asyncio.run(engine.continue_story(game, models(planner, writer)))
    assert (
        game.chapter == 2
        and game.chapters[0].ending == "Lucy leaves"
        and game.arc_state == "active"
    )
    assert game.arc.milestones[0].id == "c2m1" and game.milestone_status == {"c2m1": "pending"}
    assert [t.id for t in game.threads] == ["t1", "t2", "t2a"] and game.thread_status[
        "t2a"
    ] == "open"
    assert game.scene.present_character_ids == ["lucy", "player"] and game.force_director
    assert any(e.kind == "chapter" and "Moonfall" in e.text for e in game.transcript)
    assert "Chapter 1 (untitled): Lucy left." in P.scene_history(game)


def test_end_story_locks_game(game):
    game.arc_state = "awaiting_choice"
    planner = FakeLLM({"epilogue": [NarrationPlan(beat_sheet=sheet())]})
    asyncio.run(
        engine.end_story(
            game, models(planner, FakeLLM({}, prose=['Years later. "Goodbye," Lucy says.']))
        )
    )
    assert game.arc_state == "ended" and game.transcript[-1].text == "The End"


def test_old_saves_still_load(game):
    data = game.model_dump(exclude={"threads", "version", "turn_summaries", "arc_state", "chapter"})
    data["turn"] = 1
    data["transcript"] = [
        {"id": 0, "seq": 1, "turn": 0, "kind": "dialogue", "speaker_id": "lucy", "text": "Hi."}
    ]
    old = GameState.model_validate(data)
    assert (
        [t.id for t in old.threads] == ["t1", "t2"]
        and old.arc_state == "active"
        and old.version == "0.1.0"
    )
    history = [
        m["content"] for m in W.writer_messages(old, "x", sheet()) if m["role"] == "assistant"
    ]
    assert history == ['Lucy Kushinada: "Hi."']


def test_store_roundtrip_and_undo(game, tmp_path, monkeypatch):
    monkeypatch.setattr(store.config, "GAMES_DIR", tmp_path)
    game.turn_summaries[1] = "x"
    store.save(game)
    store.snapshot(game)  # before turn 1
    game.turn = 1
    engine.add_system(game, "after turn 1")
    store.save(game)
    loaded = store.load(game.game_id)
    assert loaded is not None
    assert loaded.turn == 1 and loaded.turn_summaries == {1: "x"}
    previous = store.pop_snapshot(game)
    assert previous is not None
    assert previous.turn == 0 and all(e.text != "after turn 1" for e in previous.transcript)
    assert store.pop_snapshot(previous) is None
    assert store.list_games()[0]["game_id"] == game.game_id


# --- 0.3.0: player-led pacing, OOC requests, objects vs inventory ------------------------------


def test_idle_and_drift_clocks(game):
    game.force_director = False
    game.turn, game.last_director_turn = 7, 6
    game.last_advance_turn = 7  # the story moves (the player's own business) ...
    game.last_arc_turn = 1  # ... but the arc has not for 6 turns
    assert engine.director_reason(game, PlayerAction(summary="x")) == ""  # director just ran
    game.last_director_turn = 4
    reason = engine.director_reason(game, PlayerAction(summary="x"))
    assert reason.startswith("the player is following their own path")
    assert "OWN PATH" in P.pacing(game) and "IDLING" not in P.pacing(game)
    # new threads from the player's initiative count as the arc adapting
    engine._apply_director(
        game,
        DirectorTurn(
            candidates=[BeatCandidate(description="d", pressure="low")],
            new_threads=[Thread(title="Kael's band", involved_character_ids=["Kael"])],
        ),
    )
    assert (
        game.threads[-1].id == "p7a"
        and game.thread_status["p7a"] == "open"
        and game.last_arc_turn == 7
    )
    assert game.threads[-1].involved_character_ids == ["player"] and game.pressure_history == [
        "low"
    ]


def test_story_moved_drives_the_idle_clock(game):
    game.turn = 5
    engine.commit(game, {}, Adjudication(story_moved=False))
    assert game.last_advance_turn == 0
    engine.commit(game, {}, Adjudication(story_moved=True))
    assert (
        game.last_advance_turn == 5 and game.last_arc_turn == 0
    )  # off-arc movement does not touch the arc clock
    engine.commit(
        game,
        {},
        Adjudication(milestone_updates=[MilestoneUpdate(milestone_id="m1", status="active")]),
    )
    assert game.last_arc_turn == 5


def test_pressure_curve_in_pacing_and_prompts(game):
    engine._apply_director(
        game,
        DirectorTurn(
            candidates=[BeatCandidate(description="ultimatum", kind="complicate", pressure="high")]
        ),
    )
    assert "complicate/high" in P.pacing(game) and "LET THIS ONE BREATHE" in P.pacing(game).upper()
    action = PlayerAction(summary="x")
    assert "high pressure" in P.actor_user(game, "lucy", action)
    assert '"pressure": "high"' in P.adjudicator_user(game, action, {})
    assert "player_fit" in BeatCandidate.model_json_schema()["$defs"]["BeatScores"]["properties"]


def test_old_saves_get_an_arc_clock(game):
    data = game.model_dump()
    data.update(version="0.2.0", last_advance_turn=4, last_arc_turn=0)
    assert GameState.model_validate(data).last_arc_turn == 4


def test_strip_ooc():
    assert W.strip_ooc("I go to bed. ((Finish this chapter.))") == "I go to bed."
    assert W.strip_ooc("((Finish this chapter.))") == ""
    assert W.strip_ooc("Hi [OOC: be nicer] there") == "Hi there"
    assert W.strip_ooc('"Night," I say.') == '"Night," I say.'


def ooc_turn(game, request, note, adjudication, prose='Lucy nods. "Night."'):
    planner = FakeLLM(
        {
            "interpreter": [
                PlayerAction(summary="Kael goes to bed", ooc_request=request, ooc_note=note)
            ],
            "director": [
                DirectorTurn(
                    candidates=[BeatCandidate(description="Lucy backs off", pressure="low")]
                )
            ],
            "actor": [
                ActorProposal(intent="say goodnight", speech_intent="good night", mood="tired")
            ],
            "adjudicator": [adjudication],
        }
    )
    writer = FakeLLM({}, prose=[prose])
    game.force_director = False
    asyncio.run(
        engine.run_turn(game, f"I go home and go to bed. (({note}))", models(planner, writer))
    )
    return planner, writer


def test_ooc_end_chapter_ends_it_with_milestones_open(game):
    planner, writer = ooc_turn(
        game,
        "end_chapter",
        "Finish this chapter.",
        Adjudication(beat_sheet=sheet(), turn_summary="Kael goes home to sleep."),
    )
    assert "director turn" not in planner.calls
    director = next(
        e.step for e in game.transcript if e.kind == "step" and e.step.name == "director"
    )
    assert director.status == "skipped" and "end the chapter" in director.summary
    assert game.scene_index == 1 and game.scene_summaries == [
        "Kael goes home to sleep."
    ]  # forced close
    assert game.arc_state == "awaiting_choice" and game.milestone_status["m1"] == "pending"
    assert any(e.kind == "chapter" and "Chapter 1 complete" in e.text for e in game.transcript)
    assert "((" not in writer.prose_messages[0][-1]["content"]  # the writer never sees OOC text
    assert writer.prose_messages[0][-1]["content"].startswith("I go home and go to bed.")
    # the Arc Planner re-evaluates the unfinished milestones
    prompt = P.chapter_user(game)
    assert "UNFINISHED MILESTONES" in prompt and '"title": "Deal"' in prompt


def test_ooc_skip_time_closes_the_scene_and_softens_the_next_director(game):
    ooc_turn(
        game,
        "skip_time",
        "skip to the next morning",
        Adjudication(
            beat_sheet=sheet(),
            scene_update=SceneUpdate(time="next morning"),
            turn_summary="Night passes.",
        ),
    )
    assert game.scene.time == "next morning" and game.force_director and game.arc_state == "active"
    assert game.pending_ooc == "skip ahead in time"
    assert "skip ahead in time" in engine.director_reason(game, PlayerAction(summary="I wake up"))
    assert "do not put pressure on a sleeping" in P.director_user(
        game, PlayerAction(summary="x"), "scene start"
    )
    engine._apply_director(game, DirectorTurn(candidates=[BeatCandidate(description="morning")]))
    assert game.pending_ooc == ""


def test_ooc_steer_is_remembered_and_shown(game):
    planner, _ = ooc_turn(game, "steer", "make Lucy less clingy", Adjudication(beat_sheet=sheet()))
    assert game.ooc_notes == ["make Lucy less clingy"] and "director turn" in planner.calls
    assert "make Lucy less clingy" in P.director_user(
        game, PlayerAction(summary="x"), "periodic check"
    )
    assert "make Lucy less clingy" in P.adjudicator_user(game, PlayerAction(summary="x"), {})


def test_objects_belong_to_the_place_and_inventory_to_the_player(game):
    game.turn = 1
    engine.commit(
        game,
        {},
        Adjudication(scene_update=SceneUpdate(player_gains=[CarriedItem(name="the shard")])),
    )
    assert game.scene.notable_objects == ["a shard"] and game.inventory == [
        CarriedItem(name="the shard")
    ]  # no list given: unchanged
    engine.commit(game, {}, Adjudication(scene_update=SceneUpdate(objects=["an empty glass"])))
    assert game.scene.notable_objects == ["an empty glass"]
    engine.commit(game, {}, Adjudication(scene_update=SceneUpdate(location="Kael's flat")))
    assert game.scene.notable_objects == [] and game.inventory == [
        CarriedItem(name="the shard")
    ]  # new place, same pockets
    engine.commit(game, {}, Adjudication(scene_update=SceneUpdate(player_loses=["shard"])))
    assert game.inventory == []
    assert "Kael carries: (nothing noted)" in P.public_scene(game)


def test_opening_sorts_scene_objects_from_what_the_player_carries(game):
    plan = NarrationPlan(
        beat_sheet=sheet(outcome=""),
        scene_objects=["a cigar in an ashtray"],
        player_carries=[CarriedItem(name="a map case")],
    )
    planner = FakeLLM({"opening": [plan]})
    asyncio.run(
        engine.start_game(game, models(planner, FakeLLM({}, prose=['Lucy looks up. "Hey."'])))
    )
    assert game.scene.notable_objects == ["a cigar in an ashtray"] and game.inventory == [
        CarriedItem(name="a map case")
    ]


def test_actor_known_events_are_capped_in_chunks(game, monkeypatch):
    from agentic_tavern import config
    from agentic_tavern.game.models import EventRecord, EventSource

    # the 16k-planner row of models.example.toml (the default is larger)
    monkeypatch.setattr(config, "_game_settings", config.GameSettings(30, 10, 10))

    def add(n, actors=(), source: EventSource = "gm"):
        rec = EventRecord(
            id=f"x{n}",
            description=f"event {n}",
            actor_ids=list(actors),
            witness_ids=["lucy"],
            source=source,
        )
        game.ledger.append(rec)
        game.knowledge["lucy"].append(rec.id)

    add(0, source="reveal")  # a secret told to Lucy: always kept
    for n in range(1, 31):
        add(n, actors=["lucy"] if n in (2, 3) else [])
    text = P.known_events(game, "lucy")
    assert "event 1\n" in text + "\n" and "older events" not in text  # 30 recent: under the cap
    add(31)
    text = P.known_events(game, "lucy")
    lines = text.splitlines()
    assert lines[0].startswith("(…8 older events")  # a whole chunk of 10 dropped, Lucy's own 2 kept
    assert "Lucy stole the shard" in text and "event 0" in text  # seed and reveal
    assert (
        "event 2" in text
        and "event 3" in text
        and "event 1\n" not in text + "\n"
        and "event 11" in text
    )
    for n in range(
        32, 41
    ):  # until the next chunk drops, the list only grows at its end (prefix-cache friendly)
        add(n)
        assert P.known_events(game, "lucy").startswith(text)
        text = P.known_events(game, "lucy")
    add(41)
    assert P.known_events(game, "lucy").startswith("(…18 older events")


def test_actor_event_cap_follows_game_settings(game, monkeypatch):
    from agentic_tavern import config
    from agentic_tavern.game.models import EventRecord

    for n in range(1, 13):
        rec = EventRecord(
            id=f"y{n}",
            description=f"thing {n}",
            actor_ids=["lucy"] if n == 1 else [],
            witness_ids=["lucy"],
        )
        game.ledger.append(rec)
        game.knowledge["lucy"].append(rec.id)
    small = config.GameSettings(actor_recent_events=5, actor_event_chunk=5, actor_own_events=0)
    text = P.known_events(game, "lucy", small)
    assert (
        text.startswith("(…10 older events")
        and "thing 1\n" not in text + "\n"
        and "thing 11" in text
    )
    monkeypatch.setattr(
        config, "_game_settings", small
    )  # what the server loads from models.toml [game]
    assert P.known_events(game, "lucy") == text
    keep_own = config.GameSettings(actor_recent_events=5, actor_event_chunk=5, actor_own_events=1)
    assert "thing 1\n" in P.known_events(game, "lucy", keep_own) + "\n"


class CutWriter(FakeLLM):
    """A writer whose server cut the prompt (KoboldCpp with too little context)."""

    async def prose(self, *, trace, **kw):
        text = await super().prose(trace=trace, **kw)
        trace[-1].context_warning = "kept 1448 of about 2900 prompt tokens"
        return text


def test_writer_prompt_cut_becomes_a_warning(game):
    writer = CutWriter({}, prose=['Lucy leans in. "Worth?"'], model="local")
    warnings = asyncio.run(
        engine.write_prose(game, models(FakeLLM({}), writer), sheet(), player_text="hi")
    )
    cut = [w for w in warnings if w.startswith(engine.WRITER_CUT)]
    assert len(cut) == 1
    assert "kept 1448" in cut[0]
    step = next(e.step for e in game.transcript if e.step and e.step.name == "writer")
    assert "prompt cut" in step.summary


def test_planner_prompt_cuts_are_collected(game):
    first = len(game.transcript)
    actor = StepInfo(name="actor:lucy", title="Actor · Lucy")
    actor.calls = [
        LLMCall(stage="actor", label="actor: Lucy", context_warning="counted only 900"),
        LLMCall(stage="actor", label="actor: Lucy", attempt=2),
    ]
    writer = StepInfo(name="writer", title="Writer")
    writer.calls = [LLMCall(stage="writer", context_warning="cut")]  # reported by write_prose
    engine._add(game, "step", step=actor)
    engine._add(game, "step", step=writer)
    cuts = engine._planner_cuts(game, first)
    assert len(cuts) == 1
    assert "actor: Lucy" in cuts[0]


def test_names_with_punctuation_are_found_in_prose():
    assert W._mentioned("D.Va (Hana Song)", 'D.Va slaps both palms flat. "Mine."')
    assert W._mentioned('Lena "Tracer" Oxton', "Tracer grins back.")
    assert W._mentioned("Jean-Luc Picard", "Jean nods.")
    assert not W._mentioned("D.Va (Hana Song)", "a d va x")
    assert not W._mentioned("Al", "Al waves.")  # too short to match reliably


# --- 0.3.1: fixes from the 0.3.0 long-games experiment -----------------------------------------


def test_npcs_see_only_the_visible_part_of_the_inventory(game):
    game.inventory = [
        CarriedItem(name="a map case"),
        CarriedItem(name="the Tern Reach chart", concealed=True),
    ]
    actor = P.actor_user(game, "lucy", PlayerAction(summary="x"))
    assert "Kael visibly carries: a map case" in actor and "Tern Reach" not in actor
    assert "the Tern Reach chart (hidden)" in P.adjudicator_user(
        game, PlayerAction(summary="x"), {}
    )
    note = W.writer_messages(game, "hi", sheet())[-1]["content"]
    assert "You carry: a map case; the Tern Reach chart (hidden)" in note


def test_old_saves_with_string_inventory_load(game):
    data = game.model_dump() | {"inventory": ["a map case"]}
    assert GameState.model_validate(data).inventory == [CarriedItem(name="a map case")]


def whisper_turn(game):
    action = PlayerAction(
        summary="Kael whispers to Lucy where the key is",
        observable_by_npcs="Kael leans close to Lucy and whispers something.",
        private_speech="The key is under the Saltmarrow Gate.",
        private_to_ids=["Lucy"],
        addressed_character_ids=["lucy"],
    )
    planner = FakeLLM(
        {
            "interpreter": [action],
            "director": [DirectorTurn(candidates=[BeatCandidate(description="Lucy listens")])],
            "actor": [ActorProposal(intent="listen", speech_intent="nods", mood="intent")],
            "adjudicator": [
                Adjudication(
                    beat_sheet=sheet(),
                    accepted_events=[
                        AcceptedEvent(
                            description="Kael whispers to Lucy that the key is under the Saltmarrow Gate",
                            actor_ids=["player"],
                            witness_ids=["player", "lucy"],
                            public=False,
                        )
                    ],
                )
            ],
        }
    )
    writer = FakeLLM({}, prose=['You lean in. Lucy nods. "Got it."'])
    asyncio.run(
        engine.run_turn(
            game,
            "*whispers to Lucy* The key is under the Saltmarrow Gate.",
            models(planner, writer),
        )
    )
    return action


def test_a_whisper_reaches_only_the_addressed_npc(game):
    action = whisper_turn(game)
    entry = next(e for e in game.transcript if e.kind == "player")
    assert "Saltmarrow" in entry.perceived["lucy"] and "Saltmarrow" not in entry.perceived["maine"]
    assert "Saltmarrow" in P.transcript(game, viewer="lucy")
    maine = P.transcript(game, viewer="maine")
    assert "whispers something" in maine and "Saltmarrow" not in maine
    assert last_prose(game).audience == ["lucy", "player"]  # the prose narrates the whisper
    assert "Saltmarrow" not in P.actor_user(game, "maine", action)
    assert "Saltmarrow" in P.actor_user(game, "lucy", action)
    assert "known only by: Lucy Kushinada, Kael" in P.director_user(game, action, "x")
    # the adjudicator recorded the names, so there is no backstop event
    assert [e.source for e in game.ledger if e.turn == 1] == ["player"]


def test_player_speech_with_unrecorded_names_becomes_a_player_event(game):
    game.turn = 1
    action = PlayerAction(summary="x", speech="My mentor was Ottoline Vask, from Harrowmere.")
    res = Adjudication(accepted_events=[AcceptedEvent(description="Kael talks about his mentor")])
    engine.commit(game, {}, res, action)
    said = game.ledger[-1]
    assert said.source == "player" and said.actor_ids == ["player"] and said.public
    assert "Ottoline Vask, from Harrowmere" in said.description
    assert said.id in game.knowledge["maine"]
    # nothing named, or the names already recorded: no extra event
    n = len(game.ledger)
    engine.commit(game, {}, Adjudication(), PlayerAction(summary="x", speech="Give it back, Lucy."))
    recorded = Adjudication(
        accepted_events=[AcceptedEvent(description="Kael names his mentor, Ottoline Vask")]
    )
    engine.commit(game, {}, recorded, PlayerAction(summary="x", speech="It was Ottoline Vask."))
    assert len(game.ledger) == n + 1


def test_proper_nouns():
    text = "Ottoline Vask raised me. I owe Lucy. Ask Brigitte about the Tern Reach."
    assert W.proper_nouns(text) == ["Vask", "Lucy", "Brigitte", "Tern", "Reach"]
    typographic = f"I{chr(0x2019)}m fine, Lucy. Go."
    assert W.proper_nouns(typographic, exclude=["Lucy Kushinada"]) == []


def test_third_person_narration_and_pasted_input_force_a_rewrite(game):
    writer = FakeLLM({}, prose=['Kael steps closer. Lucy says, "No."', 'Lucy says, "No."'])
    warnings = asyncio.run(
        engine.write_prose(game, models(FakeLLM({}), writer), sheet(), player_text="I step closer")
    )
    assert len(writer.prose_messages) == 2
    assert 'Kael is always "you"' in writer.prose_messages[1][-1]["content"]
    assert warnings == []
    assert W.pov_issues('Lucy says, "Kael, wait." You stop.', "Kael") == []  # dialogue may name him
    typed = "I put the brass compass on the table and tell her it was my mentor's"
    assert W.echoes_player(f"{typed}. Lucy frowns.", typed)
    assert not W.echoes_player("You set the compass down. Lucy frowns.", typed)


def test_a_second_rewrite_only_when_the_editor_still_asks(game):
    issue = ContinuityIssue(kind="player_agency", quote="x", problem="acts for Kael", fix="cut it")
    planner = FakeLLM(
        {"continuity": [ContinuityCheck(issues=[issue], verdict="rewrite") for _ in range(3)]}
    )
    writer = FakeLLM({}, prose=['Lucy smiles. "Deal."'] * 3)
    warnings = asyncio.run(
        engine.write_prose(game, models(planner, writer), sheet(), player_text="hi")
    )
    assert len(writer.prose_messages) == 3
    assert planner.calls.count("continuity check (re-check)") == 2
    assert any("Continuity (after rewrite): player_agency" in w for w in warnings)
    # a deterministic slip on the re-check only warns
    writer = FakeLLM({}, prose=['Kael waits. Lucy smiles. "Deal."'] * 2)
    warnings = asyncio.run(engine.write_prose(game, models(FakeLLM({}), writer), sheet()))
    assert len(writer.prose_messages) == 2 and any("third person" in w for w in warnings)


def test_a_landed_beat_gets_a_second_turn_before_the_director(game):
    game.force_director = False
    game.turn = game.last_director_turn = game.last_advance_turn = game.last_arc_turn = 3
    engine._apply_director(game, DirectorTurn(candidates=[BeatCandidate(description="b")]))
    game.beat_status = "landed"
    assert game.beat_turn == 3
    game.turn = 4
    assert engine.director_reason(game, PlayerAction(summary="x")) == ""
    game.turn = 5
    assert engine.director_reason(game, PlayerAction(summary="x")) == "previous beat landed"
    game.turn, game.beat_status = 4, "blocked"
    assert engine.director_reason(game, PlayerAction(summary="x")) == "previous beat blocked"


def test_pacing_shows_the_chapter_pressure_and_flags_a_flat_curve(game):
    game.pressure_history = ["high", "low", *["medium"] * 5]
    game.chapter_first_beat = 1
    text = P.pacing(game)
    assert "Pressure of the beats this chapter: 1 low, 5 medium, 0 high" in text
    assert "THE PRESSURE HAS BEEN FLAT (5 medium beats in a row)" in text
    game.pressure_history.append("low")
    assert "FLAT" not in P.pacing(game)


def test_director_exits_take_effect_only_through_the_adjudicator(game):
    assert "PLANNED EXITS (director): Maine (maine)" in P.adjudicator_user(
        game, PlayerAction(summary="x"), {}, ["maine"]
    )
    engine.commit(game, {}, Adjudication(), PlayerAction(summary="x"))
    assert "maine" in game.scene.present_character_ids  # the beat kept her on stage
    leave = Adjudication(scene_update=SceneUpdate(remove_present_ids=["maine"]))
    engine.commit(game, {}, leave, PlayerAction(summary="x"))
    assert "maine" not in game.scene.present_character_ids


def test_unnamed_speakers_keep_their_own_label(game):
    s = sheet(moments=[Moment(who="the archivist", does="clips a badge", says="two went down")])
    note = W.writer_messages(game, "hi", s)[-1]["content"]
    assert "- the archivist: clips a badge" in note
    assert engine.validate_turn(game, {}, Adjudication(beat_sheet=s)) == []
    assert W.sheet_speakers(game, s) == []


def test_carried_items_are_deduplicated_and_replaced(game):
    def carry(*names: str, loses: tuple[str, ...] = (), concealed: bool = False) -> None:
        su = SceneUpdate(
            player_gains=[CarriedItem(name=n, concealed=concealed) for n in names],
            player_loses=list(loses),
        )
        engine.commit(game, {}, Adjudication(scene_update=su))

    carry("A refuel chit for the berth she has not yet paid")
    carry("a refuel chit for an unpaid berth")
    assert [i.name for i in game.inventory] == ["a refuel chit for an unpaid berth"]
    carry("the incident report, still unsigned")
    carry("the incident report, signed", loses=("the incident report, still unsigned",))
    assert [i.name for i in game.inventory] == [
        "a refuel chit for an unpaid berth",
        "the incident report, signed",
    ]
    carry("a silver key")
    carry("a brass key")  # a different key
    assert len(game.inventory) == 4
    carry("a brass key", loses=("brass key",), concealed=True)  # hidden in a boot
    assert game.inventory[-1] == CarriedItem(name="a brass key", concealed=True)


# --- [nlp] model hints (fake models; see test_nlp.py) ---


def test_model_hints_reach_the_editor_and_never_force_a_rewrite(game, monkeypatch):
    from agentic_tavern import config, nlp

    monkeypatch.setattr(config, "_nlp_settings", config.NlpSettings(agency=True, moments=True))
    monkeypatch.setattr(nlp, "agency", lambda text, player, typed: ["You draw your knife."])
    monkeypatch.setattr(nlp, "moment_scores", lambda prose, player, hyps: [0.95] * len(hyps))
    planner = FakeLLM({"continuity": [ContinuityCheck(verdict="ok")]})
    writer = FakeLLM({}, prose=['Lucy leans in. "What is it worth?" You draw your knife.'])
    beat = sheet(moments=[Moment(who="lucy", does="leans in", says="asks what it is worth")])
    asyncio.run(engine.write_prose(game, models(planner, writer), beat, player_text="hi"))
    step = next(e.step for e in game.transcript if e.kind == "step" and e.step.name == "continuity")
    user = step.calls[0].messages[0]["content"]
    assert "…You draw your knife.…" in user
    assert (
        "MAY BE MISSING FROM THE PROSE" in user
        and "- Lucy Kushinada: leans in; says: asks what it is worth" in user
    )
    assert step.data["nlp"]["agency"]["hits"] and step.data["nlp"]["moments"]["scores"] == [0.95]
    assert not step.data["rewrite"] and len(writer.prose_messages) == 1
    # without the editor, a model-only suspect is not a problem
    monkeypatch.setattr(engine, "CONTINUITY_CHECK", False)
    writer = FakeLLM({}, prose=['Lucy leans in. "What is it worth?" You draw your knife.'])
    asyncio.run(engine.write_prose(game, models(FakeLLM({}), writer), beat, player_text="hi"))
    assert len(writer.prose_messages) == 1


# --- 0.3.2: the adjudicator sees what an NPC remembers; denials do not outlive their scene ---------------


def _told(game: GameState, eid: str, text: str, who: list[str], turn: int = 2) -> None:
    game.ledger.append(
        EventRecord(
            id=eid,
            turn=turn,
            description=text,
            actor_ids=["player"],
            witness_ids=who,
            source="player",
        )
    )
    for c in who:
        game.knowledge.setdefault(c, []).append(eid)


def test_adjudicator_sees_the_events_an_npc_recall_draws_on(game):
    _told(
        game,
        "T2.1",
        "Kael says his mentor is Orsolya Venn, who taught him to draw every wall twice",
        ["lucy"],
    )
    _told(game, "T3.1", "Kael asks for a drink and pays with two coins", ["lucy", "maine"], turn=3)
    _told(game, "T4.1", "Kael says the shard is cracked along one edge", ["lucy", "maine"], turn=4)
    recall = ActorProposal(
        speech_intent="Remind him his mentor Orsolya Venn taught him to draw every wall twice"
    )
    assert [e.id for e in P.proposal_evidence(game, "lucy", recall)] == ["T2.1"]
    # an NPC that was not told gets nothing to back such a claim
    assert P.proposal_evidence(game, "maine", recall) == []
    assert (
        P.proposal_evidence(game, "lucy", ActorProposal(speech_intent="Order another round")) == []
    )
    action = PlayerAction(summary="asks", speech="Who taught me?")
    prompt = P.adjudicator_user(game, action, {"lucy": recall})
    assert "NPC MEMORY" in prompt and "Lucy Kushinada knows [T2.1] (turn 2)" in prompt
    assert prompt.index("NPC PROPOSALS") < prompt.index("NPC MEMORY")
    assert "NPC MEMORY" not in P.adjudicator_user(
        game, action, {"lucy": ActorProposal(action="sips")}
    )


def test_memory_denials_are_forgotten_after_their_scene(game):
    game.scene_index = 1
    for eid, scene, src, text in (
        ("T5.1", 0, "npc", "Lucy says she does not remember Kael telling her his mentor's name"),
        (
            "T5.2",
            0,
            "reveal",
            "Lucy Kushinada revealed: Lucy says Kael never told her where he grew up",
        ),
        ("T5.3", 0, "player", "Kael says he cannot remember the harbour's name"),
        ("T6.1", 1, "npc", "Lucy says she doesn't recall the toast"),
    ):
        game.ledger.append(
            EventRecord(id=eid, scene=scene, description=text, witness_ids=["lucy"], source=src)
        )
        game.knowledge["lucy"].append(eid)
    text = P.known_events(game, "lucy")
    assert "T5.1" not in text and "T5.2" not in text  # an earlier scene's denials, even a reveal
    assert (
        "T5.3" in text and "T6.1" in text
    )  # the player's own words; a denial in the current scene


# --- 0.3.3: the player has authority over their own character; alternate openings; failed openings ---------------


def test_assumed_items_are_not_established(game):
    game.inventory = [
        CarriedItem(name="a wallet with cash"),
        CarriedItem(name="a phone, in his pocket", assumed=True),
    ]
    planner_view = P.public_scene(game)
    assert "Kael carries: a wallet with cash\n" in planner_view
    assert "may also carry (unconfirmed — only Kael can confirm or deny): a phone" in planner_view
    actor = P.actor_user(game, "lucy", PlayerAction(summary="x"))
    assert "phone" not in actor and "Kael visibly carries: a wallet with cash" in actor
    note = W.writer_messages(game, "hi", sheet())[-1]["content"]
    assert "phone" not in note  # the writer never narrates an assumption as fact


def test_the_player_confirms_or_denies_assumed_items(game):
    game.inventory = [
        CarriedItem(name="a phone, in his pocket", assumed=True),
        CarriedItem(name="a wallet", assumed=True),
    ]
    su = SceneUpdate(player_loses=["a phone"], player_gains=[CarriedItem(name="a wallet")])
    changes = engine.commit(game, {}, Adjudication(scene_update=su))
    assert game.inventory == [CarriedItem(name="a wallet")]
    assert "✓ carried: a wallet (confirmed)" in str(changes)


def test_the_opening_records_assumed_items(game):
    plan = NarrationPlan(
        beat_sheet=sheet(outcome=""),
        player_carries=[
            CarriedItem(name="a map case"),
            CarriedItem(name="a phone", assumed=True),
        ],
    )
    asyncio.run(
        engine.start_game(
            game, models(FakeLLM({"opening": [plan]}), FakeLLM({}, prose=['Lucy looks up. "Hey."']))
        )
    )
    assert game.inventory == [
        CarriedItem(name="a map case"),
        CarriedItem(name="a phone", assumed=True),
    ]


def test_prompts_give_the_player_authority_over_their_own_character():
    assert "authority over facts about their own character" in P.ADJUDICATOR_SYSTEM
    assert "the world never proves it wrong" in P.ADJUDICATOR_SYSTEM
    assert "reject a proposal that contradicts established state" in P.ADJUDICATOR_SYSTEM
    assert "authority over facts about their own character" in P.INTERPRETER_SYSTEM
    assert "never claim to see, feel or find something on {player}" in P.ACTOR_SYSTEM
    assert "never choose a beat that proves" in P.DIRECTOR_SYSTEM
    assert "assumed = true" in P.NARRATION_PLAN_SYSTEM
    assert "an item they said they lack turns up" in P.CONTINUITY_SYSTEM


def test_bluffs_are_lies_not_facts():
    assert "then it is a bluff" in P.INTERPRETER_SYSTEM
    assert "the player profile" in (PlayerAction.model_fields["bluffs"].description or "")
    assert "unless the player's action lists it in bluffs" in P.ADJUDICATOR_SYSTEM
    assert "never as a fact: the truth listed with the bluff stands" in P.ADJUDICATOR_SYSTEM
    assert "it is no bluff: the claim is true" in P.ADJUDICATOR_SYSTEM
    assert "establishes nothing" in P.INTERPRETER_SYSTEM
    assert "a fact they state that is not a bluff" in P.ADJUDICATOR_SYSTEM
    assert "bluffs is a lie" in P.DIRECTOR_SYSTEM
    assert "record it as a bluff" in P.CONTINUITY_SYSTEM
    assert PlayerAction().bluffs == []  # older interpreter outputs and saves still validate


def test_old_saves_have_no_assumed_items_and_the_first_opening(game):
    raw = game.model_dump()
    raw.pop("greeting")
    raw["inventory"] = [{"name": "a map case", "concealed": False}]
    old = GameState.model_validate(raw)
    assert old.greeting == 0 and old.inventory == [CarriedItem(name="a map case")]


def test_an_alternate_opening_is_prepared_and_cached(base_state, tmp_path, monkeypatch):
    monkeypatch.setattr(ingest, "RUNS_DIR", tmp_path)
    base_state.analysis = CardAnalysis()
    card = NormalizedCard(
        card_id="test-card",
        source_file="t.png",
        spec="v2",
        name="Test",
        first_mes="In the bar.",
        alternate_greetings=["On the roof at dawn, {{user}}."],
    )
    game = engine.new_game(base_state, card.greeting(1), 1)
    planner = FakeLLM(
        {
            "player": [
                PlayerIntegration(
                    in_world_role="a fixer",
                    npc_views=[NPCView(character_id="lucy", stance="wary")],
                    hooks=["a job"],
                )
            ],
            "director": [
                DirectorPlan(
                    threads=[Thread(id="t9", title="The roof")],
                    opening_scene=SceneSnapshot(location="Roof", present_character_ids=["lucy"]),
                    arc=DirectorArc(premise="q", milestones=[Milestone(id="m1", title="Dawn")]),
                )
            ],
            "opening": [NarrationPlan(beat_sheet=sheet(outcome=""))],
        }
    )
    asyncio.run(
        engine.start_game(game, models(planner, FakeLLM({}, prose=['Lucy looks up. "Hey."'])), card)
    )
    assert planner.calls[:2] == ["player integration", "director plan"]
    assert game.base.greeting == 1 and game.scene.location == "Roof"
    assert [t.id for t in game.threads] == ["t9"] and game.thread_status == {"t9": "open"}
    assert game.npc_state["lucy"].stance_toward_player == "wary"
    step = next(e.step for e in game.transcript if e.step and e.step.name == "prepare")
    assert step.title == "Prepare opening 2" and step.status == "done"
    assert "On the roof at dawn, Kael." in step.calls[0].messages[0]["content"]
    assert "alternate opening 1" in P.opening_user(game) and "On the roof" in P.opening_user(game)
    cached = ingest.load_opening(tmp_path / "run1", "test-card", 1)
    assert cached is not None and cached.scene and cached.scene.location == "Roof"

    again = engine.new_game(
        cached, card.greeting(1), 1
    )  # a later game reuses it: no extra LLM calls
    planner = FakeLLM({"opening": [NarrationPlan(beat_sheet=sheet(outcome=""))]})
    asyncio.run(
        engine.start_game(
            again, models(planner, FakeLLM({}, prose=['Lucy looks up. "Hey."'])), card
        )
    )
    assert "player integration" not in planner.calls and planner.calls[0] == "opening plan"
    ingest.clear_openings(tmp_path / "run1", "test-card")  # re-ingesting the card drops it
    assert ingest.load_opening(tmp_path / "run1", "test-card", 1) is None


def test_a_failed_opening_blocks_play_until_written(game):
    assert engine.opening_missing(game)
    planner = FakeLLM({"opening": [NarrationPlan(beat_sheet=sheet(outcome=""))]})
    asyncio.run(
        engine.start_game(game, models(planner, FakeLLM({}, prose=['Lucy looks up. "Hey."'])))
    )
    assert not engine.opening_missing(game)
