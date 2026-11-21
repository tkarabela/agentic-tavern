"""TASK-020: milestones weighted against the card, and a standing wish that holds the arc and the finale."""

import asyncio

from agentic_tavern.game import prompts as P
from agentic_tavern.game.llm_schemas import (
    ActorProposal,
    Adjudication,
    BeatCandidate,
    DirectorTurn,
    MilestoneUpdate,
    PlayerAction,
)
from agentic_tavern.game.planner_checks import director_problems
from agentic_tavern.game.stages.commit import commit
from agentic_tavern.game.stages.director import apply_director, director_reason
from agentic_tavern.game.turn import run_turn
from agentic_tavern.game.world import (
    arc_complete,
    arc_progress,
    behind_budget,
    held,
    releases_hold,
    required_milestones,
    stale_milestones,
)
from agentic_tavern.models import Milestone, MilestoneWeight
from tests.fakes import FakeLLM, models, sheet

MAIN, MINOR = MilestoneWeight.MAIN, MilestoneWeight.MINOR


def _weighted(game, *weights):
    """An arc of len(weights) milestones before a climax (m{n+1}, always main)."""
    ws = [*weights, MAIN]
    game.arc.milestones = [
        Milestone(id=f"m{i}", title=f"Step {i}", weight=w) for i, w in enumerate(ws, 1)
    ]
    game.milestone_status = {f"m{i}": "pending" for i in range(1, len(ws) + 1)}


# --- weights ---------------------------------------------------------------------------------------------------------


def test_a_save_without_weights_requires_every_milestone(game):
    game.arc.milestones = [Milestone(id=f"m{i}") for i in range(1, 5)]
    assert all(m.weight == MAIN for m in game.arc.milestones)
    assert [m.id for m in required_milestones(game)] == ["m1", "m2", "m3"]


def test_minor_milestones_do_not_hold_the_finale_back(game):
    _weighted(game, MAIN, MINOR, MINOR)
    assert arc_progress(game) == (0, 1)
    game.turn = 5
    commit(
        game,
        {},
        Adjudication(milestone_updates=[MilestoneUpdate(milestone_id="m1", status="reached")]),
    )
    assert arc_complete(game) and game.arc_state == "finale"  # no budget: the main ones suffice


def test_with_a_budget_open_minor_milestones_keep_the_finale_until_it_is_spent(game):
    # EXP-041: one main milestone reached at chapter turn 9 sent the chapter to its finale at 10 and its end at 11
    _weighted(game, MAIN, MINOR, MINOR)
    game.turn = 9
    reached = [MilestoneUpdate(milestone_id="m1", status="reached")]
    commit(game, {}, Adjudication(milestone_updates=reached), chapter_turns=20)
    assert not arc_complete(game, 20) and game.arc_state == "active"
    assert not behind_budget(game, 20)  # the main one is done: nothing presses the minor ones
    game.turn = 20
    commit(game, {}, Adjudication(), chapter_turns=20)
    assert game.arc_state == "finale"  # the budget is spent: the minor ones lapse
    game.arc_state = "active"
    game.milestone_status.update(m2="reached", m3="abandoned")
    game.turn = 12
    assert arc_complete(
        game, 20
    )  # every milestone done before the budget: the finale need not wait


def test_an_arc_of_minor_milestones_requires_them_all(game):
    _weighted(
        game, MINOR, MINOR, MINOR
    )  # the planner was told to mark one main: never a finale at turn one
    assert arc_progress(game) == (0, 3) and not arc_complete(game)


def test_a_minor_milestone_is_never_overdue_or_counted_behind(game):
    _weighted(game, MAIN, MINOR, MAIN)
    game.force_director = False
    game.milestone_status.update(m1="reached", m2="active")
    game.milestone_active_since = {"m2": 1, "m3": 1}
    game.turn = game.last_advance_turn = game.last_arc_turn = 9
    game.last_director_turn = 5
    assert stale_milestones(game) == []  # m2 is minor; m3 is pending, not in view
    game.milestone_status["m3"] = "active"
    assert [m.id for m, _ in stale_milestones(game)] == ["m3"]
    # 1 of 3 milestones done at chapter turn 9 of 20 (0.45 of the budget against 0.33): not behind
    assert not behind_budget(game, 20)


def test_every_milestone_reached_counts_toward_the_budget(game):
    # EXP-041.F5a (Thistle, chapter 2): one main milestone, two minor ones reached early; counted on the main one
    # alone the clock fired at chapter turn 5 and the director fixed eight beats on it
    _weighted(game, MINOR, MINOR, MAIN, MINOR)
    game.milestone_status.update(m1="reached", m2="reached")
    game.turn = 5
    assert not behind_budget(game, 20)
    assert "Milestones done before the climax: 2 of 4 (main: 0 of 1)" in P.pacing(game, 20)
    game.turn = 14  # 0.70 of the budget against 0.50
    assert not behind_budget(game, 20)
    game.turn = 15  # 0.75 against 0.50: behind, and the beat must still carry the main one
    assert behind_budget(game, 20)
    minor = DirectorTurn(
        candidates=[BeatCandidate(description="the side errand", milestone_id="m4")]
    )
    assert any("open main milestone" in p for p in director_problems(game, minor, 20))


def test_with_the_main_milestones_done_the_clock_presses_nothing(game):
    _weighted(game, MAIN, MINOR, MINOR, MINOR)
    game.milestone_status["m1"] = "reached"
    game.turn = 19  # 0.95 of the budget against 0.25 done, but no main milestone is open to move
    assert not behind_budget(game, 20)
    assert (
        director_problems(game, DirectorTurn(candidates=[BeatCandidate(description="x")]), 20) == []
    )


def test_behind_the_budget_a_beat_must_carry_a_main_milestone(game):
    _weighted(game, MAIN, MINOR, MAIN)
    game.turn = 12
    assert behind_budget(game, 20)
    minor = DirectorTurn(
        candidates=[BeatCandidate(description="the side errand", milestone_id="m2")]
    )
    assert any("open main milestone" in p for p in director_problems(game, minor, 20))
    main = DirectorTurn(
        candidates=[BeatCandidate(description="the deal, step by step", milestone_id="m1")]
    )
    assert director_problems(game, main, 20) == []
    # ticking the minor one off in the same answer does not help the budget (EXP-040 rung 2, Leo T18)
    ticked = DirectorTurn(
        candidates=[BeatCandidate(description="the side errand", milestone_id="m2")],
        milestone_updates=[MilestoneUpdate(milestone_id="m2", status="reached")],
    )
    assert any("open main milestone" in p for p in director_problems(game, ticked, 20))
    assert "move an open main milestone" not in P.pacing(game, 20)
    assert "moves an open main milestone" in P.pacing(game, 20)


def test_the_planners_see_each_milestone_s_weight(game):
    _weighted(game, MAIN, MINOR, MAIN)
    action = PlayerAction(summary="x")
    director = P.director_user(game, action, "scene start")
    adjudicator = P.adjudicator_user(game, action, {}, [])
    for text in (director, adjudicator):
        assert '"weight": "minor"' in text and P.MILESTONE_WEIGHT_NOTE in text


# --- the held moment -------------------------------------------------------------------------------------------------


def _hold(game, note="slow down, I want a quiet moment with her"):
    game.ooc_hold, game.ooc_hold_turn = note, game.turn


def test_a_held_moment_keeps_the_finale_waiting(game):
    _weighted(game, MAIN, MAIN, MAIN)
    game.turn = 5
    _hold(game)
    done = [MilestoneUpdate(milestone_id=f"m{i}", status="reached") for i in (1, 2, 3)]
    commit(game, {}, Adjudication(milestone_updates=done))
    assert arc_complete(game) and game.arc_state == "active"  # the finale waits for the player
    game.ooc_hold = ""
    game.turn = 6
    commit(game, {}, Adjudication())
    assert game.arc_state == "finale"


def test_a_held_finale_is_neither_staged_nor_pressed(game):
    _weighted(game, MAIN, MAIN, MAIN)
    game.arc_state, game.finale_staged = "finale", False
    game.force_director = False
    game.turn = game.last_director_turn = game.last_advance_turn = 3  # no periodic or idling call
    action = PlayerAction(summary="x", ooc_request="steer", ooc_note="slow down", ooc_hold=True)
    _hold(game, "slow down")
    assert director_reason(game, action) == "player's out-of-character request"
    assert director_reason(game, PlayerAction(summary="x")) == ""
    assert P.finale_note(game) == ""
    text = P.director_user(game, action, "player's out-of-character request")
    assert "IN ITS FINALE" not in text and "THE PLAYER'S STANDING WISHES" in text
    assert "slow down (held until the player moves on)" in text
    adjudicator = P.adjudicator_user(game, action, {}, [])
    assert "THIS IS THE CHAPTER FINALE" not in adjudicator
    quiet = DirectorTurn(candidates=[BeatCandidate(description="the view", pressure="low")])
    assert director_problems(game, quiet, 20, action) == []  # no finale move is asked for
    apply_director(game, quiet, action)
    assert not game.finale_staged  # the question is put once the player moves on
    # nor does a beat tagged as the question have anyone put it (0.4.2's asker, TASK-002.1)
    asked = DirectorTurn(
        candidates=[BeatCandidate(description="Lucy speaks", finale_move="question")],
        finale_asker_id="lucy",
    )
    apply_director(game, asked, action)
    assert not game.finale_staged and "put the choice" not in game.actor_directions.get("lucy", "")
    game.ooc_hold = ""
    assert (
        director_reason(game, PlayerAction(summary="x"))
        == "the chapter has come to its finale — stage it"
    )


def test_a_held_moment_silences_the_arc_s_alarms(game):
    _weighted(game, MAIN, MAIN, MAIN)
    game.force_director = False
    game.milestone_status["m1"] = "active"
    game.milestone_active_since = {"m1": 1}
    game.turn = 12
    game.scene_start_turn = 1
    game.last_director_turn = game.last_advance_turn = 8
    loud = P.pacing(game, 20)
    assert "BEHIND ITS BUDGET" in loud and "HAS BEEN IN VIEW" in loud and "RUN LONG" in loud
    assert director_reason(game, PlayerAction(summary="x"), 20) != ""
    _hold(game)
    quiet = P.pacing(game, 20)
    assert not any(
        w in quiet for w in ("BEHIND ITS BUDGET", "HAS BEEN IN VIEW", "RUN LONG", "IDLING")
    )
    assert director_reason(game, PlayerAction(summary="x"), 20) == ""


def test_only_the_player_releases_a_held_moment(game):
    assert not releases_hold(game, PlayerAction(summary="x", releases_hold=True))  # nothing held
    _hold(game)
    assert held(game)
    assert not releases_hold(game, PlayerAction(summary="I keep looking at the sea"))
    assert releases_hold(game, PlayerAction(summary="x", releases_hold=True))
    assert releases_hold(game, PlayerAction(summary="I head inside", leaves_scene=True))
    assert releases_hold(game, PlayerAction(summary="x", ooc_request="skip_time"))


def _turn(game, action, adjudication):
    planner = FakeLLM(
        {
            "interpreter": [action],
            "director": [
                DirectorTurn(candidates=[BeatCandidate(description="the view", pressure="low")])
            ],
            "actor": [
                ActorProposal(intent="enjoy the view", speech_intent="it is lovely", mood="calm")
            ],
            "adjudicator": [adjudication],
        }
    )
    # the fake beat sheet has a line of speech: prose without a quote is rewritten, so give one for each try
    writer = FakeLLM({}, prose=['The road curves along the cliff. "It is lovely," she says.'] * 3)
    asyncio.run(run_turn(game, action.summary, models(planner, writer)))


def test_a_held_moment_outlives_the_scene_and_ends_on_the_player_s_word(game):
    game.force_director = False
    ask = PlayerAction(
        summary="I watch the sea",
        ooc_request="steer",
        ooc_note="slow down, let me enjoy the drive",
        ooc_hold=True,
        ooc_for_now=True,
    )
    closes = Adjudication(beat_sheet=sheet(), scene_closed=True, scene_summary="They drive on.")
    _turn(game, ask, closes)
    assert game.ooc_hold == "slow down, let me enjoy the drive" and game.ooc_scene_notes == []
    assert game.scene_index == 1 and held(game)  # the scene closed; the moment is still held
    _turn(
        game, PlayerAction(summary="I keep looking at the water"), Adjudication(beat_sheet=sheet())
    )
    assert held(game)
    _turn(
        game,
        PlayerAction(summary="So, where are we going?", releases_hold=True),
        Adjudication(beat_sheet=sheet()),
    )
    assert not held(game) and game.ooc_hold_turn == 0
