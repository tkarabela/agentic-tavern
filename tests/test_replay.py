"""Engine replay: a game played against a scripted endpoint replays to the same state from its trace files, and a
changed request is reported as a divergence."""

import asyncio
import dataclasses
from typing import Any

import pytest
from openai.types import CompletionUsage
from openai.types.chat import ChatCompletion, ChatCompletionChunk
from openai.types.chat.chat_completion import Choice
from openai.types.chat.chat_completion_chunk import Choice as ChunkChoice
from openai.types.chat.chat_completion_chunk import ChoiceDelta
from openai.types.chat.chat_completion_message import ChatCompletionMessage
from openai.types.completion_usage import CompletionTokensDetails, PromptTokensDetails

from agentic_tavern import replay as R
from agentic_tavern.game import story
from agentic_tavern.game.context import TurnContext
from agentic_tavern.game.llm_schemas import (
    AcceptedEvent,
    ActorProposal,
    Adjudication,
    BeatCandidate,
    ContinuityCheck,
    DirectorTurn,
    NarrationPlan,
    PlayerAction,
)
from agentic_tavern.game.record_lane import run_pending
from agentic_tavern.game.stages.director import apply_director
from agentic_tavern.game.state import LastAction
from agentic_tavern.game.turn import run_turn
from agentic_tavern.llm.client import LLMClient, LLMError
from agentic_tavern.llm.context import ContextInfo
from agentic_tavern.llm.models import Models
from agentic_tavern.llm.replay import Cassette, ReplayClient, _raised
from agentic_tavern.llm.trace import LLMCall
from agentic_tavern.settings import LLMConfig, Paths, Settings
from agentic_tavern.storage import traces
from agentic_tavern.storage.games import GameStore
from tests.fakes import sheet

PLANNER = LLMConfig(base_url="http://planner/v1", api_key="x", model="p-model")
WRITER = LLMConfig(base_url="http://writer/v1", api_key="x", model="w-model", role="writer")
SERVED = "-0731"  # the scripted endpoints answer under a dated name, as a hosted alias does


class Scripted(LLMClient):
    """A live client whose endpoint is a script: queued answers per stage (an exception is raised instead)."""

    def __init__(self, config: LLMConfig, answers: dict[str, list]) -> None:
        super().__init__(config)
        self.answers = answers
        self._probed = True

    async def _create(self, call: LLMCall, **request: Any) -> Any:
        queue = self.answers.get(call.stage) or []
        answer = queue.pop(0) if queue else ContinuityCheck().model_dump_json()
        if isinstance(answer, Exception):
            raise answer
        # each answer comes with reasoning apart from it; the writer's endpoint reports its count, the planner's
        # does not (as llama.cpp), so the client estimates it (TASK-049.4)
        thought = f"Thinking about the {call.stage} answer."
        usage = CompletionUsage(
            prompt_tokens=100,
            completion_tokens=len(answer) // 4 + 9,
            total_tokens=100 + len(answer) // 4 + 9,
            prompt_tokens_details=PromptTokensDetails(cached_tokens=64),
            completion_tokens_details=CompletionTokensDetails(reasoning_tokens=9)
            if call.role == "writer"
            else None,
        )
        if not request.get("stream"):
            message = ChatCompletionMessage(
                role="assistant", content=answer, reasoning_content=thought
            )  # pyrefly: ignore[unexpected-keyword] - an extra field, as a server sends it
            return ChatCompletion(
                id="x",
                object="chat.completion",
                created=0,
                model=request["model"] + SERVED,
                system_fingerprint="fp_test",
                choices=[Choice(index=0, finish_reason="stop", message=message)],
                usage=usage,
            )

        async def stream():
            for piece in (
                thought[:9],
                thought[9:],
            ):  # reasoning streams before the text, apart from it
                yield ChatCompletionChunk(
                    id="x",
                    object="chat.completion.chunk",
                    created=0,
                    model=request["model"] + SERVED,
                    system_fingerprint="fp_test",
                    choices=[ChunkChoice(index=0, delta=ChoiceDelta(reasoning_content=piece))],  # pyrefly: ignore[unexpected-keyword] - an extra field
                )
            for i in range(0, len(answer), 7):
                delta = ChoiceDelta(content=answer[i : i + 7])
                yield ChatCompletionChunk(
                    id="x",
                    object="chat.completion.chunk",
                    created=0,
                    model=request["model"] + SERVED,
                    system_fingerprint="fp_test",
                    choices=[ChunkChoice(index=0, delta=delta)],
                )
            done = ChunkChoice(index=0, delta=ChoiceDelta(), finish_reason="stop")
            for choices, u in (([done], None), ([], usage)):
                yield ChatCompletionChunk(
                    id="x",
                    object="chat.completion.chunk",
                    created=0,
                    model=request["model"] + SERVED,
                    system_fingerprint="fp_test",
                    choices=choices,
                    usage=u,
                )

        return stream()


def _json(*models) -> list[str]:
    return [m.model_dump_json() for m in models]


class Routing(Scripted):
    """A scripted planner whose routed stages (TASK-008) are scripted too, from the same answers."""

    def __init__(self, config: LLMConfig, answers: dict[str, list]) -> None:
        self.answers = answers  # before the routed clients are built
        super().__init__(config, answers)

    def _route_client(self, config: LLMConfig) -> LLMClient:
        client = Scripted(config, self.answers)
        client.context = ContextInfo(
            32_768, "server"
        )  # as a local server reports it: the cap is a quarter
        return client


CLOUD = LLMConfig(base_url="http://cloud/v1", api_key="sk", model="c-model", alias="cloud")
ROUTED = dataclasses.replace(
    PLANNER,
    alias="local",
    routes=dict.fromkeys(
        ("director", "adjudicator"),
        dataclasses.replace(CLOUD, roles={"director": {}, "adjudicator": {}}),
    ),
)


def play(game, tmp_path, planner_config: LLMConfig = PLANNER) -> Settings:
    """The opening and one turn against scripted endpoints: a malformed answer, a failed request, a second actor."""
    planner = Routing(
        planner_config,
        {
            "opening": _json(NarrationPlan(beat_sheet=sheet(outcome=""))),
            "interpreter": [
                '{"summary": 3, "speech": ',  # not JSON: retried with the validation error
                *_json(
                    PlayerAction(
                        summary="Kael asks for the shard",
                        speech="Give it back.",
                        observable_by_npcs="Kael: Give it back.",
                        addressed_character_ids=["Lucy"],
                        materiality="material",
                    )
                ),
            ],
            "director": _json(
                DirectorTurn(
                    candidates=[BeatCandidate(description="Lucy bargains", thread_id="t1")],
                    scene_goal="bargain",
                    enter_character_ids=["kiwi"],
                )
            ),
            "actor": _json(
                ActorProposal(
                    intent="bargain", speech_intent="asks what it's worth", mood="amused"
                ),
                ActorProposal(intent="watch", mood="bored", action="sits down"),
            ),
            "adjudicator": _json(
                Adjudication(
                    beat_sheet=sheet(),
                    turn_summary="Kael demands the shard; Lucy bargains.",
                    beat_status="landed",
                    accepted_events=[
                        AcceptedEvent(description="Kiwi arrives", actor_ids=["kiwi"], public=True)
                    ],
                )
            ),
        },
    )
    writer = Scripted(
        WRITER,
        {
            "writer": [
                'Neon hums. Lucy looks up. "Took you long enough."',
                ConnectionError("the server went away"),  # retried
                'Lucy leans in. "What\'s it worth to you?"',
            ]
        },
    )
    settings = Settings(paths=Paths.under(tmp_path), planner=planner_config, writer=WRITER)
    ctx = TurnContext(Models(planner, writer), settings)
    asyncio.run(story.start_game(game, ctx))
    game.last_action = LastAction(text="Give it back.")  # as ``GameSessions.take_turn`` records it
    asyncio.run(run_turn(game, "Give it back.", ctx))
    asyncio.run(
        run_pending(game, ctx)
    )  # the record lane, as ``GameSessions`` runs it after the turn (TASK-084: asks)
    return settings


def saved(game, tmp_path):
    """``game`` saved and read back, as the replay command reads it (calls and whole step records in the trace
    files)."""
    store = GameStore(tmp_path / "games")
    store.save(game)
    loaded = store.with_data(store.load(game.game_id))
    return loaded, lambda entry: traces.calls(tmp_path / "games" / game.game_id, entry)


def test_a_recorded_game_replays_identically(game, tmp_path):
    settings = play(game, tmp_path)
    recorded, calls = saved(game, tmp_path)
    attempts = [(c.stage, c.attempt, c.error[:15]) for _, c in R.recorded_calls(recorded, calls)]
    assert ("interpreter", 2, "") in attempts and ("writer", 1, "ConnectionError") in attempts

    assert [a.kind for a in R.actions(recorded)] == ["opening", "turn"]
    result = asyncio.run(R.replay(recorded, calls, settings))
    assert result.done == 2 and result.divergences == []
    assert result.cassette.served == len(result.cassette)
    assert R.differences(R.normalized(recorded, calls), R.normalized(result.game)) == []


def test_calls_record_what_answered_and_a_replay_keeps_it(game, tmp_path):
    settings = play(game, tmp_path)
    recorded, calls = saved(game, tmp_path)
    live = [c for _, c in R.recorded_calls(recorded, calls)]
    answered = [c for c in live if c.ok]
    assert {(c.role, c.model, c.served_model, c.host) for c in answered} == {
        ("planner", "p-model", "p-model-0731", "planner"),
        ("writer", "w-model", "w-model-0731", "writer"),
    }
    assert {c.fingerprint for c in answered} == {"fp_test"}
    refused = next(c for c in live if c.error.startswith("ConnectionError"))
    assert (
        refused.served_model == "" and refused.host == "writer"
    )  # nothing answered; the endpoint is still known

    # replayed under other endpoints: the calls keep what the recording says answered them
    elsewhere = dataclasses.replace(
        settings,
        planner=dataclasses.replace(PLANNER, base_url="http://other/v1"),
        writer=dataclasses.replace(WRITER, base_url="http://other/v1"),
    )
    result = asyncio.run(R.replay(recorded, calls, elsewhere))
    again = [
        c
        for _, c in R.recorded_calls(
            result.game, lambda entry: entry.step.calls if entry.step else []
        )
    ]
    assert [(c.served_model, c.fingerprint, c.host) for c in again] == [
        (c.served_model, c.fingerprint, c.host) for c in live
    ]
    assert all(c.replayed for c in again) and not any(c.replayed for c in live)


def test_calls_keep_their_reasoning_and_a_replay_keeps_it(game, tmp_path):
    """TASK-049.4: the reasoning a server returns apart from the answer is kept with its token count, reported or
    estimated, and a replay gives back the same."""
    settings = play(game, tmp_path)
    recorded, calls = saved(game, tmp_path)
    live = [c for _, c in R.recorded_calls(recorded, calls) if c.ok]
    writer = next(c for c in live if c.role == "writer")
    planner = next(c for c in live if c.stage == "director")
    assert writer.reasoning == "Thinking about the writer answer."
    assert (writer.reasoning_tokens, writer.reasoning_estimated) == (
        9,
        False,
    )  # as the server reported it
    assert planner.reasoning == "Thinking about the director answer."
    assert (planner.reasoning_tokens, planner.reasoning_estimated) == (
        9,
        True,
    )  # 35 characters / 4, rounded up
    result = asyncio.run(R.replay(recorded, calls, settings))
    again = [
        c
        for _, c in R.recorded_calls(
            result.game, lambda entry: entry.step.calls if entry.step else []
        )
        if c.ok
    ]
    keep = [(c.stage, c.reasoning, c.reasoning_tokens, c.reasoning_estimated) for c in live]
    assert [
        (c.stage, c.reasoning, c.reasoning_tokens, c.reasoning_estimated) for c in again
    ] == keep


def test_a_changed_request_is_a_divergence(game, tmp_path):
    settings = play(game, tmp_path)
    recorded, calls = saved(game, tmp_path)

    def edited(entry):
        out = [c.model_copy(deep=True) for c in calls(entry)]
        for c in out:
            if c.stage == "adjudicator":
                c.messages[-2]["content"] += "\nAn instruction the engine no longer sends."
        return out

    result = asyncio.run(R.replay(recorded, edited, settings))
    (d,) = result.divergences
    assert (d.kind, d.turn, d.stage) == ("prompt", 1, "adjudicator")
    assert "-An instruction the engine no longer sends." in d.detail
    # the recorded answer was still served: the state is the same
    assert R.differences(R.normalized(recorded, calls), R.normalized(result.game)) == []


def test_missing_and_unused_calls(game, tmp_path):
    settings = play(game, tmp_path)
    recorded, calls = saved(game, tmp_path)

    def renamed(
        entry,
    ):  # as if the engine had stopped asking for the director and asked for a new stage
        out = [c.model_copy() for c in calls(entry)]
        for c in out:
            if c.stage == "director":
                c.stage = "planner2"
        return out

    result = asyncio.run(R.replay(recorded, renamed, settings))
    kinds = {(d.kind, d.stage) for d in result.divergences}
    assert ("missing", "director") in kinds and ("unused", "planner2") in kinds


def test_until_stops_after_a_turn(game, tmp_path):
    settings = play(game, tmp_path)
    recorded, calls = saved(game, tmp_path)
    result = asyncio.run(R.replay(recorded, calls, settings, until_turn=0))
    assert result.game.turn == 0 and result.done == 1 and result.divergences == []


def test_cassette_series_and_attempts():
    def call(attempt: int, answer: str) -> LLMCall:
        return LLMCall(stage="s", label="l", role="planner", attempt=attempt, raw_response=answer)

    cassette = Cassette([(1, call(1, "a")), (1, call(2, "b")), (1, call(1, "c"))])
    assert len(cassette) == 3
    cassette.bind(lambda: 1)
    take = cassette.take
    assert take(call(1, "")).raw_response == "a"
    assert take(call(2, "")).raw_response == "b"
    assert (
        take(call(3, "")).raw_response == "b"
    )  # an attempt more than recorded: the last answer again
    assert take(call(1, "")).raw_response == "c"
    with pytest.raises(LookupError):
        take(call(1, ""))
    assert [d.kind for d in cassette.divergences] == ["attempt", "missing"]


def _structured(client: ReplayClient, stage: str, output: type, trace: list[LLMCall], **kw: Any):
    return asyncio.run(
        client.structured(
            stage=stage,
            label=f"{stage} turn",
            system="s",
            user="u",
            output=output,
            trace=trace,
            **kw,
        )
    )


def test_a_director_call_the_recording_lacks_is_served_as_no_direction():
    """TASK-075: an older recording without the director call today's engine makes: the replay serves what the
    director answers when it has nothing to change, once, without the checks a model's answer must pass, and counts
    the missing call."""
    cassette = Cassette([])
    cassette.bind(lambda: 7)
    cassette.neutral["director"] = lambda: {"candidates": []}
    client = ReplayClient(PLANNER, cassette)
    trace: list[LLMCall] = []
    d = _structured(
        client,
        "director",
        DirectorTurn,
        trace,
        require=("candidates",),
        check=lambda _: ["a rule a model's answer must keep"],
    )
    assert d.candidates == [] and d.enter_character_ids == []
    (call,) = trace
    assert (call.stage, call.attempt, call.ok, call.replayed) == ("director", 1, True, True)
    (div,) = cassette.divergences
    assert (div.kind, div.turn, div.stage) == ("missing", 7, "director") and "neutral" in div.detail


def test_a_recorded_director_call_is_served_as_recorded_and_other_stages_still_raise():
    recorded = DirectorTurn(candidates=[BeatCandidate(description="Lucy bargains")])
    cassette = Cassette(
        [
            (
                7,
                LLMCall(
                    stage="director",
                    label="director turn",
                    role="planner",
                    ok=True,
                    raw_response=recorded.model_dump_json(),
                ),
            )
        ]
    )
    cassette.bind(lambda: 7)
    cassette.neutral["director"] = lambda: {"candidates": []}
    client = ReplayClient(PLANNER, cassette)
    assert _structured(client, "director", DirectorTurn, []) == recorded
    trace: list[LLMCall] = []
    with pytest.raises(LLMError, match="ReplayMissingError"):
        _structured(client, "adjudicator", Adjudication, trace)
    assert [c.attempt for c in trace] == [1, 2, 3]
    assert [(d.kind, d.stage) for d in cassette.divergences] == [("missing", "adjudicator")] * 3


def test_no_direction_keeps_the_beat_and_the_directions(game):
    assert (
        R.no_direction(game) is None
    )  # a scene start: no beat to go on, so the call fails as before
    game.current_beat = BeatCandidate(description="Lucy bargains")
    game.actor_directions = {"lucy": "name a price"}
    d = DirectorTurn.model_validate(R.no_direction(game))
    before = game.model_copy(deep=True)
    apply_director(game, d)
    assert game.current_beat == before.current_beat and game.beat_turn == before.beat_turn
    assert game.actor_directions == before.actor_directions
    assert game.scene == before.scene and game.beat_history == before.beat_history


def test_only_exceptions_are_raised_again():
    def raised(error: str) -> str:
        found = _raised(LLMCall(stage="s", error=error))
        return f"{type(found).__name__}: {found}" if found else ""

    assert (
        raised("APIConnectionError: Connection error.") == "APIConnectionError: Connection error."
    )
    assert raised("prompt too long for the model's context - BadRequestError: 400") == (
        "BadRequestError: 400"
    )
    # answers that came back and were refused by the client: served as answers
    for error in (
        "check: Lucy speaks for the player",
        "empty response",
        "required fields empty: x",
    ):
        assert raised(error) == ""


def test_the_recorded_latency_is_reported(game, tmp_path):
    settings = play(game, tmp_path)
    recorded, calls = saved(game, tmp_path)
    result = asyncio.run(R.replay(recorded, calls, settings))
    latencies = [
        c.latency_s
        for _, c in R.recorded_calls(result.game, lambda e: e.step.calls if e.step else [])
    ]
    assert latencies == [c.latency_s for _, c in R.recorded_calls(recorded, calls)]


def test_the_nlp_timings_are_not_state():
    data = {
        "memory": {"recalled": ["e1"], "candidates": 3, "ms": 12.5},
        "nlp": {"agency": {"hits": [], "ms": 3}, "moments": {"scores": [0.5], "ms": 4}},
        "nlp_names": {"Lucy": {"names": ["Lucy"], "ms": 1}, "error": "model unavailable"},
    }
    R._mask_timings(data)
    assert data == {
        "memory": {"recalled": ["e1"], "candidates": 3},
        "nlp": {"agency": {"hits": []}, "moments": {"scores": [0.5]}},
        "nlp_names": {"Lucy": {"names": ["Lucy"]}, "error": "model unavailable"},
    }
    R._mask_timings(None)  # a step with no data
    R._mask_timings({"memory": None, "nlp": "x"})


def test_a_replay_starts_from_a_saved_state(game, tmp_path):
    settings = play(game, tmp_path)
    recorded, calls = saved(game, tmp_path)
    opening = asyncio.run(R.replay(recorded, calls, settings, until_turn=0))
    assert opening.game.turn == 0

    rest = asyncio.run(R.replay(recorded, calls, settings, start=opening.game))
    assert [a.kind for a in rest.actions] == ["turn"] and rest.start_turn == 0
    assert rest.done == 1 and rest.divergences == [] and rest.notes == []
    assert rest.cassette.served == len(rest.cassette)  # only the later turns' calls were on offer
    assert R.differences(R.normalized(recorded, calls), R.normalized(rest.game)) == []

    other = recorded.model_copy(update={"game_id": "another"})
    with pytest.raises(ValueError, match="another"):
        asyncio.run(R.replay(other, calls, settings, start=opening.game))


def test_the_command_replays_from_a_saved_state(game, tmp_path, monkeypatch, capsys):
    settings = play(game, tmp_path)
    recorded, calls = saved(game, tmp_path)
    opening = asyncio.run(R.replay(recorded, calls, settings, until_turn=0))
    fork = tmp_path / "fork"
    GameStore(fork).save(
        opening.game
    )  # its calls go to the fork's trace files, as --save leaves them
    monkeypatch.setattr(R, "load_settings", lambda _paths: settings)

    game_dir, fork_dir = tmp_path / "games" / game.game_id, fork / game.game_id
    assert R.main([str(game_dir), "--from", str(fork_dir)]) == 0
    out = capsys.readouterr().out
    assert "from turn 0, replayed 1 of 1 actions" in out and out.endswith("identical\n")

    # the save of such a replay holds the whole game: the turns before the start keep their calls
    again = tmp_path / "again"
    assert R.main([str(game_dir), "--from", str(fork_dir), "--save", str(again)]) == 0
    resaved = GameStore(again).with_data(GameStore(again).load(game.game_id))
    assert (
        R.differences(
            R.normalized(recorded, calls),
            R.normalized(resaved, lambda e: GameStore(again).calls(game.game_id, e)),
        )
        == []
    )


def test_a_changed_model_name_is_a_note_not_a_divergence(game, tmp_path):
    settings = play(game, tmp_path)
    recorded, calls = saved(game, tmp_path)

    def renamed(entry):  # as if the game had changed provider before turn 1
        out = [c.model_copy(deep=True) for c in calls(entry)]
        for c in out:
            if entry.turn >= 1 and c.role == "planner":
                c.model = "p-model-b"
        return out

    result = asyncio.run(R.replay(recorded, renamed, settings))
    assert result.divergences == []
    (note,) = result.notes  # once, not for each of the planner's calls
    assert "planner" in note and "p-model-b" in note and "turn 1" in note
    # the calls keep the recorded names, so the state is the same
    assert R.differences(R.normalized(recorded, renamed), R.normalized(result.game)) == []


def test_a_game_with_routed_stages_records_each_call_s_endpoint_and_replays_identically(
    game, tmp_path
):
    """TASK-008: a local planner with a cloud director and adjudicator."""
    settings = play(game, tmp_path, ROUTED)
    recorded, calls = saved(game, tmp_path)
    answered = {(c.stage, c.model, c.host) for _, c in R.recorded_calls(recorded, calls) if c.ok}
    assert {s for s, _, _ in answered} >= {
        "interpreter",
        "director",
        "actor",
        "adjudicator",
        "writer",
    }
    for stage, model, host in answered:
        expected = {
            "director": ("c-model", "cloud"),
            "adjudicator": ("c-model", "cloud"),
            "writer": ("w-model", "writer"),
        }
        assert (model, host) == expected.get(stage, ("p-model", "planner")), stage
    caps = {c.stage: c.params["max_tokens"] for _, c in R.recorded_calls(recorded, calls)}
    assert (
        caps["director"] == 8192 and caps["interpreter"] == 16000
    )  # the routed model's own context
    result = asyncio.run(R.replay(recorded, calls, settings))
    assert result.done == 2 and result.divergences == []
    assert result.cassette.served == len(result.cassette)
    assert R.differences(R.normalized(recorded, calls), R.normalized(result.game)) == []
