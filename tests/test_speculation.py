"""TASK-084: calls made ahead while the record lane runs, and the asks list made in the lane (no network)."""

import asyncio

import pytest

from agentic_tavern.game import record_lane as R
from agentic_tavern.game.llm_schemas import AskedPoint, AsksList, CharacterAsks
from agentic_tavern.game.stages import asks
from agentic_tavern.game.turn import AHEAD, STAGES
from agentic_tavern.llm.speculation import ClosedError, Speculation
from agentic_tavern.llm.trace import LLMCall
from tests.fakes import FakeLLM, models
from tests.test_asks import _played, _turn
from tests.test_llm import Reply, client_answering


async def _ask(llm, user: str = "USER") -> Reply:
    return await llm.structured(
        stage="s", label="l", system="SYS", user=user, output=Reply, trace=[]
    )


def test_the_real_call_takes_the_answer_made_ahead_for_the_same_request():
    llm, sent = client_answering(('{"text": "ahead"}', "stop"), ('{"text": "live"}', "stop"))
    spec = Speculation()

    async def go() -> tuple[Reply, Reply, Reply]:
        with spec.recording():
            first = await _ask(llm)
        spec.close()
        with spec.serving():
            again = await _ask(llm)  # the same request: no second call
            other = await _ask(llm, "OTHER")  # another request: sent
        return first, again, other

    first, again, other = asyncio.run(go())
    assert first.text == again.text == "ahead" and other.text == "live"
    assert len(sent) == 2 and spec.sent == 1 and spec.taken == 1 and spec.stages_taken == ["s"]
    assert spec.left() == []


def test_an_answer_made_ahead_answers_once_and_is_left_when_the_request_differs():
    llm, sent = client_answering(('{"text": "ahead"}', "stop"), ('{"text": "live"}', "stop"))
    spec = Speculation()

    async def go() -> Reply:
        with spec.recording():
            await _ask(llm, "BEFORE THE LANE")
        spec.close()
        with spec.serving():
            return await _ask(llm, "AFTER THE LANE")

    assert asyncio.run(go()).text == "live"
    assert len(sent) == 2 and spec.taken == 0 and spec.left() == ["s"]


def test_nothing_is_sent_ahead_once_the_real_turn_has_started():
    llm, sent = client_answering(('{"text": "x"}', "stop"))
    spec = Speculation()
    spec.close()

    async def go() -> None:
        with spec.recording():
            await _ask(llm)

    with pytest.raises(ClosedError):
        asyncio.run(go())
    assert sent == []


def test_a_call_made_ahead_that_failed_is_sent_again():
    llm, sent = client_answering(('{"text": "live"}', "stop"))
    spec = Speculation()
    request = {"model": "m", "messages": [{"role": "user", "content": "x"}]}

    async def broken() -> None:
        raise RuntimeError("the endpoint went away")

    async def go() -> str:
        with spec.recording(), pytest.raises(RuntimeError):
            await spec.ahead(LLMCall(stage="s", label="l"), request, broken)
        spec.close()
        with spec.serving():
            answer = await llm._send(LLMCall(stage="s", label="l"), **request)
        return answer.choices[0].message.content

    answer = asyncio.run(go())
    assert answer == '{"text": "live"}' and len(sent) == 1 and spec.taken == 0


def test_the_stages_made_ahead_are_the_turns_first():
    assert STAGES[: len(AHEAD)] == AHEAD


def test_the_asks_list_is_queued_by_the_turn_and_made_by_the_record_lane(game):
    _played(game, 2)
    planner = FakeLLM(
        {
            "asks": [
                AsksList(
                    characters=[
                        CharacterAsks(
                            id="lucy",
                            items=[AskedPoint(what="thing 1", first_turn=1, status="open")],
                        )
                    ]
                )
            ]
        }
    )
    ctx = models(planner)
    asyncio.run(asks.queue(game, ctx, _turn(game)))
    assert game.asks_due and game.asks_turn == -1 and R.pending(game)
    asyncio.run(R.run_pending(game, ctx))
    assert not game.asks_due and game.asks_turn == 2 and game.asks["lucy"][0].what == "thing 1"
    assert game.transcript[-1].step.name == "asks"


def test_a_failed_build_in_the_lane_keeps_the_list_and_clears_the_queue(game):
    _played(game, 3)

    class Broken(FakeLLM):
        async def structured(self, **kw):
            await super().structured(**kw)
            raise RuntimeError("no answer")

    game.asks_due = True
    asyncio.run(R.run_pending(game, models(Broken({}))))  # never raises
    assert not game.asks_due and game.asks_failed_turn == 3 and game.asks_turn == -1


def test_with_an_asks_build_queued_only_the_interpreter_runs_ahead(game, monkeypatch):
    from agentic_tavern.game import turn as T

    ran: list[str] = []
    stages = []
    for name in ("interpreter", "threads", "director"):

        async def one(game, ctx, turn, name=name):
            ran.append(name)

        stages.append(one)
    monkeypatch.setattr(T, "AHEAD", tuple(stages))
    game.asks_due = True
    asyncio.run(T.speculate(game, "hello", models(FakeLLM({}))))
    assert ran == ["interpreter", "threads"]
    ran.clear()
    game.asks_due = False
    asyncio.run(T.speculate(game, "again", models(FakeLLM({}))))
    assert ran == ["interpreter", "threads", "director"]
