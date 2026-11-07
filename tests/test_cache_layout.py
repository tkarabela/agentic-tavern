"""Prompt layout is cache-friendly: shared/static content first, volatile content last (design doc §12)."""

import pytest

from agentic_tavern.config import LLMConfig, load_models
from agentic_tavern.game import engine
from agentic_tavern.game import prompts as P
from agentic_tavern.game import writer as W
from agentic_tavern.game.models import BeatSheet, Moment, PlayerAction
from agentic_tavern.llm import LLMClient


def _common(a: str, b: str) -> int:
    n = min(len(a), len(b))
    i = 0
    while i < n and a[i] == b[i]:
        i += 1
    return i


def _flat(messages: list[dict]) -> str:
    return "".join(f"<{m['role']}>{m['content']}" for m in messages)


@pytest.fixture
def game(base_state):
    return engine.new_game(base_state, "first message")


def _play(game, turn: int) -> None:
    game.turn = turn
    engine._add(game, "player", text=f"input {turn}", audience=["player", "lucy"])
    engine._add(game, "prose", text=f"prose {turn} " + "word " * 50, audience=["player", "lucy"])
    game.turn_summaries[turn] = f"summary {turn}"


SHEET = BeatSheet(outcome="ok", closing_hook="She waits.", moments=[Moment(who="lucy", says="hi")])


def test_every_planner_role_starts_with_the_same_public_prefix(game):
    shared = P.shared_context(game)
    systems = [
        P.system(game, P.INTERPRETER_SYSTEM),
        P.system(game, P.DIRECTOR_SYSTEM),
        P.actor_system(game, "lucy"),
        P.system(game, P.ADJUDICATOR_SYSTEM),
        P.continuity_system(game),
        P.narration_plan_system(game, "opening"),
    ]
    assert all(s.startswith(shared) for s in systems)
    assert (
        "SECRET-" not in shared and "keep the shard" not in shared
    )  # public only: actors see it too
    game.scene.present_character_ids.remove("lucy")
    game.npc_state["lucy"].mood = "furious"
    game.turn = 7
    assert P.shared_context(game) == shared  # nothing volatile in it


def test_director_puts_volatile_content_last(game):
    user = P.director_user(game, PlayerAction(summary="x"), "scene start")
    assert (
        user.index("PREMISE")
        < user.index("MILESTONES")
        < user.index("SCENE:")
        < user.index("WHY YOU ARE CALLED")
    )
    assert user.rstrip().endswith("scene start")


def test_writer_system_is_static_and_volatile_state_is_in_the_note(game):
    before = W.writer_system(game)
    game.npc_state["lucy"].mood = "furious"
    game.avoid_phrases = ["a beat too long"]
    game.scene.location = "Rooftop"
    game.turn = 9
    assert W.writer_system(game) == before
    final = W.writer_messages(game, "hello", SHEET)[-1]["content"]
    assert "furious" in final and "a beat too long" in final and "Rooftop" in final


def test_writer_window_moves_in_chunks():
    assert [W.window_start(t) for t in range(1, 12)] == [0, 0, 0, 0, 0, 0, 4, 4, 4, 4, 8]


def test_consecutive_writer_prompts_share_most_of_their_prefix(game):
    shares = []
    previous = None
    for turn in range(1, 12):
        _play(game, turn)
        game.turn = turn + 1
        text = _flat(W.writer_messages(game, f"input {turn + 1}", SHEET))
        if previous:
            shares.append(_common(previous, text) / len(text))
        previous = text
    # within a chunk only the previous turn and the new note are new; across chunk moves the reuse drops once
    assert sum(s > 0.6 for s in shares) >= len(shares) - 3
    assert min(shares) > 0.3  # the static system prompt is always reused


def test_writer_request_extends_the_previous_one_within_a_window(game):
    previous, extended = None, []
    for turn in range(1, 12):
        game.turn = turn
        engine._add(game, "player", text=f"input {turn}", audience=["player", "lucy"])
        messages = W.writer_messages(game, f"input {turn}", SHEET)
        text = _flat(messages)
        if previous is not None:
            extended.append(text.startswith(previous))
        engine._add(
            game,
            "prose",
            text=f"prose {turn}",
            audience=["player", "lucy"],
            prompt=messages[-1]["content"],
        )
        game.turn_summaries[turn] = f"summary {turn}"
        previous = text
    # only when the window moves (turns 7 and 11) does the prompt not extend the previous request
    assert extended == [True, True, True, True, True, False, True, True, True, False]


def test_role_overrides_merge_into_request_params(tmp_path, monkeypatch):
    for key in (
        "LLM_BASE_URL",
        "LLM_API_KEY",
        "LLM_MODEL",
        "WRITER_BASE_URL",
        "WRITER_API_KEY",
        "WRITER_MODEL",
    ):
        monkeypatch.delenv(key, raising=False)
    (tmp_path / "llm-access.txt").write_text(
        "LiteLLM instance: https://c.example\nAPI key: k\nModel name: big\n"
    )
    toml = tmp_path / "models.toml"
    toml.write_text(  # roles without a [planner] endpoint: attached to the llm-access.txt planner
        '[planner.roles.interpreter]\ntemperature = 0.1\nextra = { reasoning = { effort = "low" } }\n'
        "[planner.roles.adjudicator.extra.reasoning]\nenabled = false\n"
    )
    planner = load_models(toml, root=tmp_path)["planner"]
    assert planner.model == "big" and set(planner.roles) == {"interpreter", "adjudicator"}
    client = LLMClient(
        LLMConfig(
            base_url="http://x/v1",
            api_key="k",
            model="m",
            extra={"min_p": 0.1, "reasoning": {"max_tokens": 900}},
            roles=planner.roles,
        )
    )
    assert client.params("interpreter", 0.3, 100) == {
        "temperature": 0.1,
        "max_tokens": 100,
        "extra_body": {"min_p": 0.1, "reasoning": {"max_tokens": 900, "effort": "low"}},
    }
    assert client.params("adjudicator", 0.6, 100)["extra_body"]["reasoning"] == {
        "max_tokens": 900,
        "enabled": False,
    }
    assert client.params("director", 0.8, 100)["temperature"] == 0.8  # no override
