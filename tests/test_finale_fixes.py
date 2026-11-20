"""The fifth finale run's proposal and the regression check's early climax (devel/docs/experiments/
0.4.x-chapter-pacing-live.md): the player's answer read on its own, a staged refusal reached, a re-frame that keeps
the question's size, the outcome told the climax turn, a conditional threat that waits, and no climax before the
finale."""

import asyncio

from agentic_tavern.game import planner_checks as PC
from agentic_tavern.game import prompts as P
from agentic_tavern.game.enums import EntryKind
from agentic_tavern.game.llm_schemas import (
    Adjudication,
    BeatCandidate,
    DirectorTurn,
    FinaleRead,
    MilestoneUpdate,
    PlayerAction,
)
from agentic_tavern.game.stages import Turn, adjudicator
from agentic_tavern.game.stages.commit import commit
from agentic_tavern.game.stages.director import apply_director
from agentic_tavern.game.transcript import add
from tests.fakes import FakeLLM, models, sheet
from tests.test_director import _four_milestones, _in_finale

REFUSAL = FinaleRead(
    answer="refused", matches="their own", words="I won't sell it, to you or to anyone"
)


def _put(game):
    """The finale staged with a question and its answers, put to the player on an earlier turn."""
    _in_finale(game)
    game.arc.milestones[
        -1
    ].completion_condition = "Tobias sells the ledger to the colonel or burns it"
    game.climax_answers = ["sell it to the colonel", "burn it in the stove"]
    commit(game, {}, Adjudication())  # the turn the question was put: commit records where
    game.turn += 1


# --- 1. the answer is read on its own ----------------------------------------------------------------------------


def test_the_answer_is_read_only_while_the_question_is_open_and_put(game):
    _in_finale(game)
    assert not adjudicator.reads_answer(game)  # staged this turn: the player has not heard it yet
    commit(game, {}, Adjudication())
    game.turn += 1
    assert adjudicator.reads_answer(game)
    # the player answers and walks out in one input: the director re-frames for the move, the answer is still read
    # (sixth finale run, The Orison ch. 2)
    leaving = PlayerAction(summary="refuses and leaves", leaves_scene=True)
    apply_director(game, DirectorTurn(candidates=[BeatCandidate(description="the climb")]), leaving)
    assert adjudicator.reads_answer(game)
    restaged = DirectorTurn(
        candidates=[BeatCandidate(description="on the landing")],
        finale_climax="Does Ines sell the ledger or burn it, here on the landing?",
        finale_answers=["sell it", "burn it"],
    )
    game.turn += 1
    apply_director(game, restaged, leaving)  # a new question put this turn: nothing to read yet
    assert game.climax_put_turn == game.turn and not adjudicator.reads_answer(game)
    game.turn += 1
    game.milestone_status["m4"] = "reached"
    assert not adjudicator.reads_answer(game)


def test_the_reader_is_told_that_not_knowing_and_stepping_in_are_not_answers():
    assert "do not know or cannot answer" in P.ANSWER_READ_SYSTEM
    assert "that is not a refusal" in P.ANSWER_READ_SYSTEM
    assert "going in, sitting down to listen" in P.ANSWER_READ_SYSTEM


def test_a_refusal_read_on_its_own_settles_the_climax_as_reached(game):
    _put(game)
    text = "I won't sell it, to you or to anyone on this landing."
    turn = Turn(
        text=text, first=len(game.transcript), player_entry=add(game, EntryKind.PLAYER, text=text)
    )
    turn.action = PlayerAction(summary="Tobias refuses to sell the ledger", speech=text)
    abandoned = [MilestoneUpdate(milestone_id="m4", status="abandoned")]
    planner = FakeLLM(
        {
            "answer": [REFUSAL],
            "adjudicator": [Adjudication(milestone_updates=abandoned, beat_sheet=sheet())],
        }
    )
    asyncio.run(adjudicator.run(game, models(planner), turn))
    assert planner.calls == ["read the finale answer", "adjudicate beat"]
    assert turn.res.finale_answer == "refused"
    assert turn.res.milestone_updates[0].status == "reached"  # a staged answer, never abandoned
    assert game.finale_reads[game.turn].words.startswith("I won't sell it")
    step = next(e.step for e in reversed(game.transcript) if e.kind == "step")
    assert step.summary.startswith("answer refused")


def test_the_adjudicator_is_told_the_answer_and_pressed_when_it_leaves_the_climax_open(game):
    _put(game)
    action = PlayerAction(summary="refuses")
    prompt = P.adjudicator_user(game, action, {}, read=REFUSAL)
    assert "THE PLAYER'S ANSWER THIS TURN, read against the question: refused" in prompt
    assert "settles the chapter's question on this turn" in prompt
    problems = PC.adjudication_problems(game, {}, Adjudication(beat_sheet=sheet()), action, REFUSAL)
    assert any("the player refused the chapter's question this turn" in p for p in problems)
    # a read of none: the adjudicator's own wrong label is not pressed, and it is cleared
    none = FinaleRead()
    res = Adjudication(beat_sheet=sheet(), finale_answer="decided")
    assert not any(
        "finale_answer" in p for p in PC.adjudication_problems(game, {}, res, action, none)
    )
    PC.fix_finale(game, res, action, none)
    assert res.finale_answer == "none"


def test_the_label_follows_a_climax_marked_on_a_read_of_none(game):
    _put(game)
    res = Adjudication(milestone_updates=[MilestoneUpdate(milestone_id="m4", status="reached")])
    fixed = PC.fix_finale(game, res, None, FinaleRead())
    assert res.finale_answer == "decided" and fixed


# --- 3. a re-frame keeps the question's size -----------------------------------------------------------------------


def test_the_director_sees_the_answers_so_far_and_a_reframe_keeps_the_size(game):
    _put(game)
    game.finale_reads[game.turn - 1] = FinaleRead(
        answer="deferred", words="give me until the boat sails"
    )
    note = P.finale_note(game)
    assert (
        "THE PLAYER'S ANSWERS SO FAR" in note
        and "deferred — “give me until the boat sails”" in note
    )
    assert "as large as before" in P.FINALE_REFRAME_NOTE and "already made" in P.FINALE_REFRAME_NOTE
    prompt = P.answer_read_user(game, PlayerAction(summary="asks"), "What would you give?")
    assert "burn it in the stove" in prompt and "give me until the boat sails" in prompt


# --- 4. the outcome is told the climax turn ------------------------------------------------------------------------


def test_the_outcome_record_names_the_turn_the_question_was_settled(game):
    _put(game)
    settled = game.turn
    add(game, EntryKind.PLAYER, text="I won't sell it. Not to anyone.")
    game.finale_reads[settled] = REFUSAL
    commit(
        game,
        {},
        Adjudication(milestone_updates=[MilestoneUpdate(milestone_id="m4", status="reached")]),
    )
    game.turn += 2
    record = P.outcome_user(game)
    assert f"TURN {settled} (THE QUESTION WAS SETTLED ON THIS TURN)" in record
    assert f"reached, on turn {settled}: the player refused — “I won't sell it" in record
    assert "that turn's input is the answer" in P.OUTCOME_SYSTEM


# --- 5. a conditional threat waits for a later turn ----------------------------------------------------------------


def test_an_actor_told_what_to_do_if_the_player_does_not_waits_first(game):
    cid = game.scene.present_character_ids[0]
    action = PlayerAction(summary="looks at the letter")
    game.actor_directions = {cid: "you want her to say his name; if she does not say it, you will"}
    assert P.ACTOR_WAITS in P.actor_user(game, cid, action)
    game.actor_directions = {cid: "you want her to say his name now"}
    assert P.ACTOR_WAITS not in P.actor_user(game, cid, action)
    assert "never in the beat that gives them the chance" in P.FINALE_NOTE


# --- 6. no climax before the finale --------------------------------------------------------------------------------


def test_the_climax_stays_open_while_the_arc_is_active(game):
    _four_milestones(game)
    early = DirectorTurn(
        candidates=[BeatCandidate(description="she names her price")],
        milestone_updates=[
            MilestoneUpdate(milestone_id="m1", status="reached"),
            MilestoneUpdate(milestone_id="m4", status="reached"),
        ],
    )
    assert PC.fix_director(game, early) == [
        "kept the climax (m4) open: it is settled in the finale, not before"
    ]
    assert [u.milestone_id for u in early.milestone_updates] == ["m1"]
    res = Adjudication(milestone_updates=[MilestoneUpdate(milestone_id="m4", status="abandoned")])
    assert PC.fix_early_climax(game, res.milestone_updates) and not res.milestone_updates


def test_a_climax_settled_before_the_finale_is_reopened_when_it_begins(game):
    _four_milestones(game)
    game.turn = 5
    game.milestone_status["m4"] = "reached"  # an older save, or a mark the fix did not see
    updates = [MilestoneUpdate(milestone_id=f"m{i}", status="reached") for i in (1, 2, 3)]
    commit(game, {}, Adjudication(milestone_updates=updates))
    assert game.arc_state == "finale" and game.milestone_status["m4"] == "active"


def test_the_answer_read_can_be_switched_off_for_a_local_profile(game):
    """[game] finale_answer_read = false: no separate read; the adjudicator labels the answer alone (devel EXP-032)."""
    import dataclasses

    from tests.fakes import SETTINGS

    _put(game)
    text = "I won't sell it, to you or to anyone on this landing."
    turn = Turn(
        text=text, first=len(game.transcript), player_entry=add(game, EntryKind.PLAYER, text=text)
    )
    turn.action = PlayerAction(summary="Tobias refuses to sell the ledger", speech=text)
    reached = [MilestoneUpdate(milestone_id="m4", status="reached")]
    planner = FakeLLM(
        {
            "adjudicator": [
                Adjudication(milestone_updates=reached, beat_sheet=sheet(), finale_answer="refused")
            ]
        }
    )
    off = dataclasses.replace(
        SETTINGS, game=dataclasses.replace(SETTINGS.game, finale_answer_read=False)
    )
    asyncio.run(adjudicator.run(game, models(planner, settings=off), turn))
    assert planner.calls == ["adjudicate beat"]
    assert turn.res.finale_answer == "refused" and not game.finale_reads
