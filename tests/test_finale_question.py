"""TASK-013: the stored finale question stays in step with the question in play (EXP-032.R6, EXP-031 follow-ups):
a question counts as put only when a beat puts it, a beat that changes the decision restages it in the same scene,
the input is read against the question the player heard, the director's climax mark waits for the read, and a
staged answer names the act and nothing after it."""

import asyncio
import dataclasses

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
from agentic_tavern.game.stages.director import apply_director, director_reason
from agentic_tavern.game.transcript import add
from agentic_tavern.game.world import question_changed, question_put, reads_answer
from tests.fakes import SETTINGS, FakeLLM, models, sheet
from tests.test_director import _four_milestones

BOAT = "Does Tobias board the midnight boat to Genoa, or stay with the colonel?"
BOAT_ANSWERS = ["board the midnight boat", "stay with the colonel"]
SECRETS = "Does Tobias hand the guidance secrets to the colonel for safe passage, or refuse him to his face?"
SECRETS_ANSWERS = ["hand the colonel the secrets", "refuse the colonel to his face"]


def _finale(game):
    """Only the climax (m4) left: the chapter has come to its finale, nothing staged yet."""
    _four_milestones(game)
    game.turn = 10
    updates = [MilestoneUpdate(milestone_id=f"m{i}", status="reached") for i in (1, 2, 3)]
    commit(game, {}, Adjudication(milestone_updates=updates))
    assert game.arc_state == "finale" and not game.finale_staged
    game.turn += 1


def _beat(move: str, **kw) -> DirectorTurn:
    return DirectorTurn(candidates=[BeatCandidate(description="a beat", finale_move=move)], **kw)


def _staged(game):
    """The boat question put by Lucy at turn 11, the player answering from turn 12."""
    _finale(game)
    apply_director(
        game,
        _beat("question", finale_climax=BOAT, finale_answers=BOAT_ANSWERS, finale_asker_id="lucy"),
    )
    commit(game, {}, Adjudication())
    game.turn += 1
    assert reads_answer(game)


def _turn(game, text: str) -> Turn:
    turn = Turn(
        text=text, first=len(game.transcript), player_entry=add(game, EntryKind.PLAYER, text=text)
    )
    turn.action = PlayerAction(summary=text, speech=text)
    return turn


# --- 1. a question counts as put only when a beat puts it ---------------------------------------------------------


def test_a_first_finale_beat_that_puts_no_question_leaves_the_finale_unstaged(game):
    """Thistle ch. 2 on Gemma, turn 30: an opposition beat with no question was marked as the question put."""
    _finale(game)
    opposition = _beat("opposition")
    problems = PC.director_problems(game, opposition)
    assert any("its question has not been put yet" in p for p in problems)
    apply_director(game, opposition)
    assert not game.finale_staged and game.climax_put_turn == 0
    commit(game, {}, Adjudication())
    game.turn += 1
    assert not reads_answer(game)  # nothing was put: nothing to read
    assert "stage it" in director_reason(game, PlayerAction(summary="looks around"))
    # turn 34: the director's proper question is accepted, not refused as "already put in this scene"
    question = _beat(
        "question", finale_climax=BOAT, finale_answers=BOAT_ANSWERS, finale_asker_id="lucy"
    )
    assert not any("already been put" in p for p in PC.director_problems(game, question))
    apply_director(game, question)
    assert game.finale_staged and game.climax_put_turn == game.turn
    assert game.arc.milestones[-1].completion_condition == BOAT


def test_a_question_beat_stages_the_finale(game):
    _finale(game)
    apply_director(game, _beat("question", finale_asker_id="lucy"))  # the climax as it stands
    assert game.finale_staged and game.climax_put_turn == game.turn


def test_a_restage_stages_the_finale(game):
    _finale(game)
    apply_director(game, _beat("stakes", finale_climax=BOAT, finale_answers=BOAT_ANSWERS))
    assert (
        game.finale_staged and game.climax_put_turn == game.turn
    )  # a restage puts the question too


def test_a_climax_settled_before_its_question_was_put_still_offers_the_end(game):
    _finale(game)
    reached = [MilestoneUpdate(milestone_id="m4", status="reached")]
    commit(game, {}, Adjudication(milestone_updates=reached))
    assert game.finale_staged and game.climax_resolved_turn == game.turn
    assert not director_reason(game, PlayerAction(summary="breathes")).endswith("stage it")


# --- 2. a beat that changes the decision restages it ---------------------------------------------------------------


def test_a_beat_that_changes_the_decision_restages_it_in_the_same_scene(game):
    """Katya ch. 2 on Gemma, turn 40: the Colonel demanded the secrets instead, and the boat stayed on record."""
    _staged(game)
    stakes = _beat(
        "question", finale_climax=SECRETS, finale_answers=SECRETS_ANSWERS, finale_asker_id="lucy"
    )
    assert question_changed(game, SECRETS, SECRETS_ANSWERS)
    assert not any("already been put" in p for p in PC.director_problems(game, stakes))
    apply_director(game, stakes)
    assert game.arc.milestones[-1].completion_condition == SECRETS
    assert game.climax_answers == SECRETS_ANSWERS and game.climax_put_turn == game.turn


def test_the_same_question_is_not_put_again_in_the_scene(game):
    _staged(game)
    again = _beat(
        "question",
        finale_climax=BOAT.replace("Does", "Will"),
        finale_answers=BOAT_ANSWERS,
        finale_asker_id="lucy",
    )
    assert not question_changed(game, again.finale_climax, again.finale_answers)
    assert any("already been put" in p for p in PC.director_problems(game, again))
    put = game.climax_put_turn
    apply_director(game, again)
    assert game.arc.milestones[-1].completion_condition == BOAT and game.climax_put_turn == put
    # a bare new condition with no answers is the goalposts moved, not a question put
    apply_director(game, _beat("stakes", finale_climax="The colonel gives up and leaves."))
    assert game.arc.milestones[-1].completion_condition == BOAT


def test_the_director_is_told_to_restate_a_decision_its_beat_changes(game):
    _staged(game)
    note = P.finale_note(game)
    assert "the question on record must change with it" in note


def test_a_beat_said_to_change_the_decision_must_restate_it(game):
    """Katya ch. 2 t40 on Gemma (EXP-063): the Colonel's new demand in an opposition beat, nothing restated."""
    _staged(game)
    silent = _beat("opposition", finale_question_changes=True)
    assert any("not restated" in p for p in PC.director_problems(game, silent))
    restated = _beat(
        "question",
        finale_question_changes=True,
        finale_climax=SECRETS,
        finale_answers=SECRETS_ANSWERS,
        finale_asker_id="lucy",
    )
    assert not any("not restated" in p for p in PC.director_problems(game, restated))
    assert not any("not restated" in p for p in PC.director_problems(game, _beat("opposition")))


# --- the read runs against the question the player heard -----------------------------------------------------------


def test_the_input_is_read_against_the_question_heard_when_the_beat_restages_it(game):
    _staged(game)
    turn = _turn(game, "I'm not getting on any boat.")
    turn.asked = question_put(game)
    apply_director(game, _beat("question", finale_climax=SECRETS, finale_answers=SECRETS_ANSWERS))
    assert not reads_answer(game)  # put this turn, by the rule of the state
    planner = FakeLLM(
        {
            "answer": [FinaleRead(answer="refused", words="I'm not getting on any boat.")],
            "adjudicator": [Adjudication(beat_sheet=sheet())],
        }
    )
    asyncio.run(adjudicator.run(game, models(planner), turn))
    assert planner.calls[0] == "read the finale answer"
    prompt = P.answer_read_user(game, turn.action, turn.text, turn.asked)
    assert BOAT in prompt and SECRETS not in prompt


# --- 3. the director's climax mark waits for the read ---------------------------------------------------------------


def _director_turn(game, d: DirectorTurn, settings=SETTINGS) -> Turn:
    game.last_director_turn = 0  # the director runs this turn (FINALE_DIRECTOR_PERIOD)
    turn = _turn(game, "I'll take the boat.")
    asyncio.run(director.run(game, models(FakeLLM({"director": [d]}), settings=settings), turn))
    return turn


def test_the_directors_climax_mark_waits_for_the_read(game):
    """The Orison ch. 1: the director marked the climax reached on the answer turn, and the read never ran."""
    _staged(game)
    mark = MilestoneUpdate(milestone_id="m4", status="reached", note="turn 12: he takes the boat")
    turn = _director_turn(game, _beat("consequence", milestone_updates=[mark]))
    assert game.milestone_status["m4"] != "reached" and turn.held_marks == [mark]
    planner = FakeLLM(
        {
            "answer": [FinaleRead(answer="decided", words="I'll take the boat.")],
            "adjudicator": [Adjudication(beat_sheet=sheet())],
        }
    )
    asyncio.run(adjudicator.run(game, models(planner), turn))
    assert planner.calls == ["read the finale answer", "adjudicate beat"]
    assert any(u.milestone_id == "m4" and u.status == "reached" for u in turn.res.milestone_updates)
    assert turn.res.finale_answer == "decided"


def test_without_the_read_the_directors_mark_stands(game):
    _staged(game)
    off = dataclasses.replace(
        SETTINGS, game=dataclasses.replace(SETTINGS.game, finale_answer_read=False)
    )
    mark = MilestoneUpdate(milestone_id="m4", status="reached", note="turn 12: he takes the boat")
    turn = _director_turn(game, _beat("consequence", milestone_updates=[mark]), off)
    assert game.milestone_status["m4"] == "reached" and not turn.held_marks


# --- 4. a staged answer is the act and nothing after it -------------------------------------------------------------


def test_what_follows_the_act_is_cut_from_a_staged_answer(game):
    d = _beat(
        "question",
        finale_answers=[
            "Tell Hollis your true name and that you hired Marrin, and let him write it in the file.",
            "Refuse her: tell her the crew is going down to the core",
            "Refuse her: tell Abara no, and that when this is over Ines is going down to the core.",
            "Take her bargain: tell her the holds are enough",  # her own words: kept
            "Take the cold from Bessie's fingers and settle it on Adelaide instead.",
        ],
    )
    fixed = PC.fix_director(game, d)
    assert d.finale_answers == [
        "Tell Hollis your true name and that you hired Marrin",
        "Refuse her",
        "Refuse her: tell Abara no",
        "Take her bargain: tell her the holds are enough",
        "Take the cold from Bessie's fingers and settle it on Adelaide instead.",
    ]
    assert fixed and "let him write it in the file" in fixed[-1]


# --- a read whose words only agree to hear someone out is no answer -------------------------------------------------


def test_a_decision_that_only_agrees_to_listen_is_read_as_none():
    """Katya ch. 2 t40 on Gemma (EXP-063): "I'd be glad to hear what you'd like to say" read as a decision."""
    for words in [
        "I'd be glad to hear what you'd like to say",
        "I'll come in and listen",
        "Let's talk.",
    ]:
        read = FinaleRead(answer="decided", matches="Agree to stay with the colonel", words=words)
        assert PC.fix_read(read) and read.answer == "none" and not read.matches
    for read in [
        FinaleRead(answer="decided", words="I'll hear you out, but I'm getting on that boat"),
        FinaleRead(answer="refused", words="I'll listen, and then no."),
        FinaleRead(answer="decided", words="I board the boat."),
    ]:
        before = read.answer
        assert not PC.fix_read(read) and read.answer == before


def test_the_adjudicator_stage_files_no_answer_for_a_step(game):
    _staged(game)
    turn = _turn(game, "I'd be glad to hear what you'd like to say.")
    planner = FakeLLM(
        {
            "answer": [
                FinaleRead(answer="decided", words="I'd be glad to hear what you'd like to say")
            ],
            "adjudicator": [Adjudication(beat_sheet=sheet())],
        }
    )
    asyncio.run(adjudicator.run(game, models(planner), turn))
    assert game.turn not in game.finale_reads
    step = next(e.step for e in reversed(game.transcript) if e.kind == "step")
    assert "read as none" in step.summary
