"""The story around the turns: openings, chapters, the arc's finale and the end."""

import asyncio

from agentic_tavern.cards import NormalizedCard
from agentic_tavern.game import prompts as P
from agentic_tavern.game import story
from agentic_tavern.game.enums import EntryKind
from agentic_tavern.game.llm_schemas import (
    Adjudication,
    BeatCandidate,
    CarriedItem,
    ChapterOutcome,
    ChapterPlan,
    DirectorTurn,
    MilestoneUpdate,
    NarrationPlan,
    PlayerAction,
)
from agentic_tavern.game.stages import outcome
from agentic_tavern.game.stages.commit import commit
from agentic_tavern.game.stages.director import apply_director, director_reason
from agentic_tavern.game.transcript import add
from agentic_tavern.game.world import chapter_end_offered
from agentic_tavern.models import (
    CardAnalysis,
    DirectorArc,
    DirectorPlan,
    Milestone,
    NPCView,
    PlayerIntegration,
    SceneSnapshot,
    Thread,
)
from agentic_tavern.storage import RunStore
from tests.fakes import FakeLLM, models, sheet


def test_arc_completion_finale_and_choice(game):
    game.turn = 3
    commit(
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
    assert (
        game.milestone_status["m2"] == "active"
    )  # the climax settled before the finale: the finale stages it
    assert "finale" in director_reason(game, PlayerAction(summary="x"))
    showdown = BeatCandidate(description="showdown", finale_move="question")
    apply_director(game, DirectorTurn(candidates=[showdown]))
    assert game.finale_staged and not game.finale_ending and not game.force_director
    game.turn = 4
    reached = [MilestoneUpdate(milestone_id="m2", status="reached")]
    commit(game, {}, Adjudication(milestone_updates=reached, finale_outcome="Lucy leaves"))
    game.turn = 5
    commit(game, {}, Adjudication(scene_closed=True, scene_summary="It ended."))
    assert game.arc_state == "awaiting_choice" and game.finale_ending == "Lucy leaves"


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
    asyncio.run(story.continue_story(game, models(planner, writer)))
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


def test_taking_the_offer_ends_the_chapter_with_its_outcome_from_the_record(game):
    game.turn = 3
    done = [
        MilestoneUpdate(milestone_id="m1", status="reached"),
        MilestoneUpdate(milestone_id="m2", status="abandoned"),
    ]
    commit(game, {}, Adjudication(milestone_updates=done))
    showdown = BeatCandidate(description="showdown", finale_move="question")
    apply_director(game, DirectorTurn(candidates=[showdown]))
    top = game.arc.milestones[-1].id
    game.turn = 4
    add(game, EntryKind.PLAYER, text="I tear the letter up.")
    commit(
        game,
        {},
        Adjudication(
            milestone_updates=[MilestoneUpdate(milestone_id=top, status="abandoned")],
            finale_outcome="Kael kept his promise of plain truth.",
            turn_summary="Kael tears the letter in two.",
        ),
    )
    assert game.arc_state == "finale" and chapter_end_offered(game)
    record = P.outcome_user(game)
    assert "I tear the letter up." in record and "Kael tears the letter in two." in record
    assert "promise of plain truth" not in record  # the provisional line is not part of the record
    assert f"THE SCENE NOW (where and when the chapter ends): {game.scene.location}" in record
    planner = FakeLLM(
        {
            "outcome": [ChapterOutcome(outcome="Kael tore the letter up.")],
            "epilogue": [NarrationPlan(beat_sheet=sheet())],
        }
    )
    asyncio.run(
        story.end_story(
            game, models(planner, FakeLLM({}, prose=['Years later. "Goodbye," Lucy says.']))
        )
    )
    marks = [e.text for e in game.transcript if e.kind == EntryKind.CHAPTER]
    assert marks == ["Chapter 1 complete — Kael tore the letter up.", "Epilogue", "The End"]
    assert game.arc_state == "ended" and game.finale_ending == "Kael tore the letter up."
    steps = [e.step for e in game.transcript if e.step and e.step.name == "outcome"]
    assert steps[0].data["provisional"] == "Kael kept his promise of plain truth."


def test_a_failed_outcome_keeps_the_line_there_is(game):
    game.arc_state, game.finale_ending = "awaiting_choice", "Lucy leaves"
    asyncio.run(outcome.settle(game, models(FakeLLM({}), FakeLLM({}))))
    assert game.finale_ending == "Lucy leaves"
    assert [e.step.status for e in game.transcript if e.step] == ["error"]


def test_end_story_locks_game(game):
    game.arc_state = "awaiting_choice"
    planner = FakeLLM({"epilogue": [NarrationPlan(beat_sheet=sheet())]})
    asyncio.run(
        story.end_story(
            game, models(planner, FakeLLM({}, prose=['Years later. "Goodbye," Lucy says.']))
        )
    )
    assert game.arc_state == "ended" and game.transcript[-1].text == "The End"


def test_opening_sorts_scene_objects_from_what_the_player_carries(game):
    plan = NarrationPlan(
        beat_sheet=sheet(outcome=""),
        scene_objects=["a cigar in an ashtray"],
        player_carries=[CarriedItem(name="a map case")],
    )
    planner = FakeLLM({"opening": [plan]})
    asyncio.run(
        story.start_game(game, models(planner, FakeLLM({}, prose=['Lucy looks up. "Hey."'])))
    )
    assert game.scene.notable_objects == ["a cigar in an ashtray"] and game.inventory == [
        CarriedItem(id="i3", name="a map case")
    ]  # i1, i2: the card's shard and the opening's cigar, things of the place (TASK-037)


def test_the_opening_records_assumed_items(game):
    plan = NarrationPlan(
        beat_sheet=sheet(outcome=""),
        player_carries=[
            CarriedItem(name="a map case"),
            CarriedItem(name="a phone", assumed=True),
        ],
    )
    asyncio.run(
        story.start_game(
            game, models(FakeLLM({"opening": [plan]}), FakeLLM({}, prose=['Lucy looks up. "Hey."']))
        )
    )
    assert game.inventory == [
        CarriedItem(id="i2", name="a map case"),  # i1: the shard in the scene (TASK-037)
        CarriedItem(id="i3", name="a phone", assumed=True),
    ]


def test_an_alternate_opening_is_prepared_and_cached(base_state, tmp_path):
    run = RunStore(tmp_path).start(base_state.player, "run1")
    base_state.analysis = CardAnalysis()
    card = NormalizedCard(
        card_id="test-card",
        source_file="t.png",
        spec="v2",
        name="Test",
        first_mes="In the bar.",
        alternate_greetings=["On the roof at dawn, {{user}}."],
    )
    game = story.new_game(base_state, card.greeting(1), 1)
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
    writer = FakeLLM({}, prose=['Lucy looks up. "Hey."'])
    asyncio.run(
        story.start_game(game, models(planner, writer, keep_opening=run.save_opening), card)
    )
    assert planner.calls[:2] == ["player integration", "director plan"]
    assert game.base.greeting == 1 and game.scene.location == "Roof"
    assert [t.id for t in game.threads] == ["t9"] and game.thread_status == {"t9": "open"}
    assert game.npc_state["lucy"].stance_toward_player == "wary"
    step = next(e.step for e in game.transcript if e.step and e.step.name == "prepare")
    assert step.title == "Prepare opening 2" and step.status == "done"
    assert "On the roof at dawn, Kael." in step.calls[0].messages[0]["content"]
    assert "alternate opening 1" in P.opening_user(game) and "On the roof" in P.opening_user(game)
    cached = run.load_opening("test-card", 1)
    assert cached is not None and cached.scene and cached.scene.location == "Roof"

    again = story.new_game(
        cached, card.greeting(1), 1
    )  # a later game reuses it: no extra LLM calls
    planner = FakeLLM({"opening": [NarrationPlan(beat_sheet=sheet(outcome=""))]})
    asyncio.run(
        story.start_game(again, models(planner, FakeLLM({}, prose=['Lucy looks up. "Hey."'])), card)
    )
    assert "player integration" not in planner.calls and planner.calls[0] == "opening plan"
    run.clear_openings("test-card")  # re-ingesting the card drops it
    assert run.load_opening("test-card", 1) is None


def test_a_failed_opening_blocks_play_until_written(game):
    assert story.opening_missing(game)
    planner = FakeLLM({"opening": [NarrationPlan(beat_sheet=sheet(outcome=""))]})
    asyncio.run(
        story.start_game(game, models(planner, FakeLLM({}, prose=['Lucy looks up. "Hey."'])))
    )
    assert not story.opening_missing(game)
