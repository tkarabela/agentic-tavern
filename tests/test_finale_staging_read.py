"""TASK-111: an answer given on the turn the finale is first staged is read (EXP-123: the answer read ran on 0 of 91
staging turns; in 8 the story had already put the question and the player answered it there). The input is read
against the question as the director staged it, told that it is put in these words only now; a climax marked on
that turn passes the check when the read found an answer."""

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
from agentic_tavern.game.stages import Turn, adjudicator, director
from agentic_tavern.game.stages.commit import commit
from agentic_tavern.game.transcript import add
from agentic_tavern.game.world import question_put, question_read, reads_answer, stages_question
from tests.fakes import FakeLLM, models, sheet
from tests.test_director import _four_milestones

PRICE = (
    "Will Mira hand the digger to the Court, pay the silver herself, or refuse the Court's terms?"
)
PRICE_ANSWERS = ["hand the digger over", "pay the silver herself", "refuse the Court's terms"]
PUT = (
    "The envoy sets his palms on the table. \"Give the digger up, pay it from your own purse, or refuse the Court's "
    'terms," Thistle says. "Choose."'
)
REFUSAL = "The third. I refuse the terms. Prove the silver was ever hers, envoy."


def _entered(game):
    """The milestones before the climax reached on turn 10: the finale is entered, its question not staged; the
    prose of turn 10 has already put the choice."""
    _four_milestones(game)
    game.turn = 10
    add(game, EntryKind.PROSE, text=PUT)
    updates = [MilestoneUpdate(milestone_id=f"m{i}", status="reached") for i in (1, 2, 3)]
    commit(game, {}, Adjudication(milestone_updates=updates))
    assert game.arc_state == "finale" and not game.finale_staged and game.finale_turn == 10
    game.turn += 1


def _turn(game, text: str) -> Turn:
    turn = Turn(
        text=text, first=len(game.transcript), player_entry=add(game, EntryKind.PLAYER, text=text)
    )
    turn.action = PlayerAction(summary=text, speech=text)
    return turn


def _staging(**kw) -> DirectorTurn:
    return DirectorTurn(
        candidates=[BeatCandidate(description="the Court's price", finale_move="question")],
        finale_climax=PRICE,
        finale_answers=PRICE_ANSWERS,
        **kw,
    )


def _director(game, turn: Turn, d: DirectorTurn) -> None:
    asyncio.run(director.run(game, models(FakeLLM({"director": [d]})), turn))


# --- 1. the staging turn's input is read -------------------------------------------------------------------------


def test_the_staging_turns_question_is_marked_and_the_entry_turn_has_none(game):
    _four_milestones(game)
    game.turn = 10
    assert question_put(game) is None  # the arc is still active: no finale yet
    _entered(game)
    asked = question_put(game)
    assert stages_question(game) and not reads_answer(game)
    assert asked is not None and asked.staging


def test_the_answer_on_the_staging_turn_is_read_against_the_question_as_staged(game):
    """The canary of EXP-123 (T43-T44): the price put in the prose, the player refuses it on the turn the director
    stages the finale with the same answers."""
    _entered(game)
    turn = _turn(game, REFUSAL)
    _director(game, turn, _staging())
    assert turn.asked is not None and turn.asked.staging
    assert game.finale_staged and game.climax_put_turn == game.turn
    read = FinaleRead(
        answer="refused", matches="refuse the Court's terms", words="I refuse the terms"
    )
    reached = MilestoneUpdate(
        milestone_id="m4", status="reached", note="she refuses the Court's terms"
    )
    res = Adjudication(
        beat_sheet=sheet(), milestone_updates=[reached], finale_outcome="She refused."
    )
    assert (
        PC._finale_problems(game, res, turn.action, read) == []
    )  # the mark on this turn passes the check
    planner = FakeLLM({"answer": [read], "adjudicator": [res]})
    asyncio.run(adjudicator.run(game, models(planner), turn))
    assert planner.calls == ["read the finale answer", "adjudicate beat"]
    assert game.finale_reads[game.turn].answer == "refused"
    assert any(u.milestone_id == "m4" and u.status == "reached" for u in turn.res.milestone_updates)
    step = next(
        e.step for e in reversed(game.transcript) if e.step and e.step.name == "adjudicator"
    )
    prompt = step.calls[0].messages[0]["content"]  # the read as sent
    assert prompt == P.answer_read_user(
        game, turn.action, turn.text, question_read(game, turn.asked)
    )
    assert PRICE in prompt and "refuse the Court's terms" in prompt
    assert P.ANSWER_READ_STAGING_NOTE in prompt and PUT in prompt


def test_no_read_when_the_beat_does_not_stage_the_finale(game):
    _entered(game)
    turn = _turn(game, REFUSAL)
    game.ooc_hold = ["stay with this moment"]  # a held moment: the director's beat stages nothing
    _director(game, turn, _staging())
    assert not game.finale_staged and turn.asked is not None
    assert question_read(game, turn.asked) is None
    planner = FakeLLM({"adjudicator": [Adjudication(beat_sheet=sheet())]})
    asyncio.run(adjudicator.run(game, models(planner), turn))
    assert planner.calls == ["adjudicate beat"]


def test_the_question_read_after_staging_is_as_before(game):
    """The turn after the staging turn reads against the question on record, with the passage's end as before."""
    _entered(game)
    turn = _turn(game, "I look at the rider.")
    _director(game, turn, _staging())
    commit(game, {}, Adjudication())
    game.turn += 1
    asked = question_put(game)
    assert reads_answer(game) and asked is not None and not asked.staging
    assert question_read(game, asked) == asked
    prompt = P.answer_read_user(game, PlayerAction(summary="x"), "x", asked)
    assert P.ANSWER_READ_STAGING_NOTE not in prompt and "(its end)" in prompt


# --- 3. the check lets an answer read on the staging or restaging turn through ------------------------------------


def test_a_climax_marked_on_its_restaging_turn_passes_when_the_read_found_an_answer(game):
    _entered(game)
    _director(game, _turn(game, REFUSAL), _staging())
    assert game.climax_restaged_turn == game.turn
    reached = Adjudication(milestone_updates=[MilestoneUpdate(milestone_id="m4", status="reached")])
    early = "marked reached on the turn the director brought it to the player"
    read = FinaleRead(answer="refused", words="I refuse the terms")
    assert not any(early in p for p in PC._finale_problems(game, reached, None, read))
    assert any(early in p for p in PC._finale_problems(game, reached, None, None))
    deferred = FinaleRead(answer="deferred", words="not tonight")
    assert any(early in p for p in PC._finale_problems(game, reached, None, deferred))
    # left open with an answer read: the check asks for the mark, as on any finale turn
    assert any(
        "Mark the climax reached" in p
        for p in PC._finale_problems(game, Adjudication(), None, read)
    )
