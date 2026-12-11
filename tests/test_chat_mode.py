"""TASK-047: the chat mode. A SillyTavern preset read from its file, the request built as SillyTavern builds it (the
order, the markers, the card's overrides, the examples, the in-chat injections, the squash), the cap cut in blocks,
and a chat game's turns, edits, rerolls and replay."""

import asyncio
import json
import random
from itertools import pairwise
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any, cast

import pytest
from fastapi.testclient import TestClient

from agentic_tavern import replay as R
from agentic_tavern.api.app import create_app
from agentic_tavern.api.deps import Services
from agentic_tavern.cards import NormalizedCard, normalize_card
from agentic_tavern.chat.macros import Macros
from agentic_tavern.chat.persona import persona_text
from agentic_tavern.chat.preset import DEFAULT, PresetError, load_preset, parse_preset
from agentic_tavern.chat.prompt import ChatLine, Injection, build, cut_points, estimate, fit
from agentic_tavern.game import chat as C
from agentic_tavern.game.context import TurnContext
from agentic_tavern.game.enums import EntryKind, GameMode
from agentic_tavern.game.state import LastAction
from agentic_tavern.llm.models import Models
from agentic_tavern.llm.trace import LLMCall
from agentic_tavern.models import PlayerProfile, SessionState
from agentic_tavern.settings import (
    ChatSettings,
    GameSettings,
    Paths,
    Settings,
    SettingsError,
    load_settings,
)
from agentic_tavern.storage import traces
from agentic_tavern.storage.games import GameStore
from tests.fakes import FakeLLM, model_info
from tests.test_replay import WRITER, Scripted
from tests.test_store import FakeCards, wait

if TYPE_CHECKING:
    from pathlib import Path


def _dice(seed: int) -> random.Random:
    return random.Random(seed)  # noqa: S311 - a story's dice


def card(**kw: Any) -> NormalizedCard:
    fields: dict[str, Any] = {
        "card_id": "fae-1",
        "source_file": "fae.png",
        "spec": "chara_card_v2",
        "name": "Thistle",
        "description": "{{char}} is a fae who collects debts from {{user}}.",
        "first_mes": "*{{char}} folds her arms.* Sit, {{user}}.",
    }
    return NormalizedCard(**(fields | kw))


def p(identifier, content="", **kw):
    return {
        "identifier": identifier,
        "name": identifier,
        "role": "system",
        "content": content,
        **kw,
    }


# a small preset in pixijb's shape: its own prompts around the markers, a comment as the main prompt
PRESET = parse_preset(
    {
        "prompts": [
            p("intro", "You simulate a world around {{user}}.", system_prompt=False),
            p("main", "{{// empty for the card's override }}", system_prompt=True),
            p("desc", "{Description}\n{{description}}\n", system_prompt=False),
            p("charPersonality", marker=True, system_prompt=True),
            p("scenario", marker=True, system_prompt=True),
            p("persona", "{Human's avatar}\n{{persona}}", system_prompt=False),
            p("dialogueExamples", marker=True, system_prompt=True),
            p("chatHistory", marker=True, system_prompt=True),
            p("jailbreak", "", system_prompt=True),
            p("charDescription", marker=True, system_prompt=True),
        ],
        "prompt_order": [
            {
                "character_id": 100001,
                "order": [
                    {"identifier": i, "enabled": i != "charDescription"}
                    for i in (
                        "intro",
                        "main",
                        "desc",
                        "charPersonality",
                        "scenario",
                        "persona",
                        "dialogueExamples",
                        "chatHistory",
                        "jailbreak",
                        "charDescription",
                    )
                ],
            }
        ],
        "new_chat_prompt": "{History start}",
        "new_example_chat_prompt": "{Example start}",
        "personality_format": "{{{char}}'s personality}\n{{personality}}\n",
        "squash_system_messages": True,
        "temperature": 1,
        "top_p": 0.92,
        "openai_max_tokens": 2048,
    },
    "small",
)
GREETING = ChatLine("assistant", "*She folds her arms.* Sit.")


def chat(turns: int, size: int = 40) -> list[ChatLine]:
    lines = [GREETING]
    for i in range(turns):
        lines += [
            ChatLine("user", f"u{i} " + "x" * size),
            ChatLine("assistant", f"a{i} " + "y" * size),
        ]
    return lines[:-1]  # ends with the player's message


# --- the preset ---------------------------------------------------------------------------------------------------


def test_a_preset_file_is_read_with_its_order_formats_and_samplers(tmp_path):
    path = tmp_path / "small.json"
    data = {
        "prompts": [p("main", "hi")],
        "prompt_order": [{"character_id": 7, "order": [{"identifier": "main"}]}],
    }
    path.write_text(json.dumps(data), encoding="utf-8")
    preset = load_preset(path)
    assert (preset.name, len(preset.sha), [o.identifier for o in preset.order]) == (
        "small",
        12,
        ["main"],
    )
    # SillyTavern's own defaults for what the file leaves out
    assert (preset.new_chat_prompt, preset.max_tokens, preset.squash_system_messages) == (
        "[Start a new Chat]",
        300,
        False,
    )
    assert PRESET.sampling() == {"top_p": 0.92, "frequency_penalty": 0.0, "presence_penalty": 0.0}
    assert PRESET.max_tokens == 2048
    (tmp_path / "bad.json").write_text("{}", encoding="utf-8")
    with pytest.raises(PresetError):
        load_preset(tmp_path / "bad.json")
    with pytest.raises(PresetError):
        load_preset(tmp_path / "missing.json")


# --- macros -------------------------------------------------------------------------------------------------------


def test_macros_substitute_names_fields_comments_and_draw_random_from_the_game():
    m = Macros(user="Mira", char="Thistle", fields={"persona": "a scholar"}, rng=_dice(1))
    assert (
        m.sub("{{user}} and <BOT> and <user>; {{{char}}'s}")
        == "Mira and Thistle and Mira; {Thistle's}"
    )
    assert m.sub("a{{// a note}}b{{noop}}c {{persona}} {{unknown}}") == "abc a scholar {{unknown}}"
    assert m.sub("x\n\n{{trim}}\ny") == "xy"
    assert m.sub("[{{original}}]", original="old") == "[old]"
    draws = {m.sub("{{random:100,120,140}}") for _ in range(30)}
    assert draws <= {"100", "120", "140"} and len(draws) > 1
    again = Macros(user="Mira", char="Thistle", rng=_dice(1))
    first = Macros(user="Mira", char="Thistle", rng=_dice(1))
    assert again.sub("{{random::a::b::c}}") == first.sub("{{random::a::b::c}}")
    assert Macros("u", "c", seed="g").sub("{{pick:a,b,c}}") == Macros("u", "c", seed="g").sub(
        "{{pick:a,b,c}}"
    )


def test_the_persona_is_written_from_the_profile():
    profile = PlayerProfile(
        name="Mira", pronouns="she/her", background="A scholar.", tone_preferences="Mystery."
    )
    assert (
        persona_text(profile)
        == "Mira (she/her)\nBackground: A scholar.\nTone preferences: Mystery."
    )


# --- the request ----------------------------------------------------------------------------------------------------


def test_the_request_is_built_in_the_presets_order_and_squashed():
    c = card(personality="Prickly.", scenario="An inn.")
    built = build(PRESET, c, "Mira (she/her)", "Mira", [GREETING, ChatLine("user", "Hello.")])
    roles = [m["role"] for m in built.messages]
    assert roles == ["system", "system", "assistant", "user"]
    system = built.messages[0]["content"]
    # the preset's prompts and the card's fields, joined in order; the comment (main) and the disabled marker gone
    assert system == (
        "You simulate a world around Mira.\n"
        "{Description}\nThistle is a fae who collects debts from Mira.\n\n"
        "{Thistle's personality}\nPrickly.\n\n"
        "An inn.\n"
        "{Human's avatar}\nMira (she/her)"
    )
    assert built.messages[1] == {"role": "system", "content": "{History start}"}  # never squashed
    assert built.tokens == estimate(built.messages) > 0


def test_the_cards_main_prompt_and_post_history_line_replace_the_presets():
    c = card(
        system_prompt="Narrate for {{user}}. {{original}}",
        post_history_instructions="End with a status line.",
    )
    built = build(PRESET, c, "", "Mira", [GREETING, ChatLine("user", "Hi.")])
    assert (
        "Narrate for Mira. \n" in built.messages[0]["content"]
    )  # the comment it replaced was empty
    assert built.messages[-1] == {"role": "system", "content": "End with a status line."}


def test_examples_go_in_named_system_messages_block_by_block():
    c = card(
        mes_example="<START>\n{{user}}: Who are you?\n{{char}}: Your creditor.\n<START>\n{{char}}: Pay up."
    )
    msgs = build(PRESET, c, "", "Mira", [GREETING, ChatLine("user", "Hi.")]).messages
    assert msgs[1:6] == [
        {"role": "system", "content": "{Example start}"},
        {"role": "system", "content": "Who are you?", "name": "example_user"},
        {"role": "system", "content": "Your creditor.", "name": "example_assistant"},
        {"role": "system", "content": "{Example start}"},
        {"role": "system", "content": "Pay up.", "name": "example_assistant"},
    ]


def test_the_depth_prompt_goes_in_at_its_depth_and_an_injection_at_depth_3():
    c = card(depth_prompt="Remember: {{char}} lies.", depth_prompt_depth=4)
    lines = chat(5)
    built = build(
        PRESET, c, "", "Mira", lines, injections=[Injection("The book's entry.", 3, source="book")]
    )
    history = built.messages[2:]
    assert [m["content"] for m in history][-6:] == [
        "Remember: Thistle lies.",
        lines[-4].text,
        "The book's entry.",
        *[x.text for x in lines[-3:]],
    ]
    assert built.injections == ["depth 3: book (system)", "depth 4: card's depth prompt (system)"]


def test_empty_chat_messages_are_not_sent():
    msgs = build(
        PRESET,
        card(),
        "",
        "Mira",
        [GREETING, ChatLine("user", "a"), ChatLine("assistant", ""), ChatLine("user", "b")],
    ).messages
    assert [m["content"] for m in msgs[2:]] == [GREETING.text, "a", "b"]


def test_the_built_in_preset_builds_a_plain_request():
    built = build(DEFAULT, card(), "Mira (she/her)", "Mira", [GREETING, ChatLine("user", "Hi.")])
    assert [m["role"] for m in built.messages] == ["system", "system", "assistant", "user"]
    assert "A human plays Mira" in built.messages[0]["content"]
    assert "Mira (she/her)" in built.messages[0]["content"]


# --- the cap (TASK-047.6) -------------------------------------------------------------------------------------------


def _make(lines):
    return lambda cut: build(PRESET, card(), "", "Mira", lines, cut=cut)


def test_under_the_cap_the_whole_chat_is_sent():
    lines = chat(10)
    assert fit(_make(lines), lines, 100_000, 1000).cut == 0
    assert fit(_make(lines), lines, 0, 0).cut == 0  # no cap


def test_over_the_cap_whole_exchanges_go_in_a_block_and_the_prefix_holds_until_the_next_cut():
    cap, block = 2000, 600
    lines = chat(200, size=200)
    cut, previous, cuts = 0, None, []
    for n in range(2, len(lines) + 1, 2):  # turn by turn: the chat up to each player's message
        now = lines[:n]
        built = fit(_make(now), now, cap, block, cut)
        assert built.tokens <= cap
        if built.cut != cut:
            cuts.append(built.cut)
            assert built.tokens <= cap - block  # a block under the cap
        elif previous is not None:
            assert (
                built.messages[: len(previous) - 1] == previous[:-1]
            )  # the request before, then the new turn
        assert built.cut in (0, *cut_points(now)) and now[built.cut].role == "assistant"
        cut, previous = built.cut, built.messages
    assert len(cuts) >= 3 and cuts == sorted(cuts)
    # the cuts are blocks: many turns between two
    assert min(b - a for a, b in pairwise(cuts)) > 4


def test_the_last_message_is_never_cut():
    lines = [GREETING, ChatLine("user", "x" * 10_000)]
    assert fit(_make(lines), lines, 100, 10).cut == 0


# --- a chat game ----------------------------------------------------------------------------------------------------


@pytest.fixture
def chat_game():
    base = SessionState(
        card_id="fae-1",
        card_name="Thistle",
        source_file="fae.png",
        player=PlayerProfile(name="Mira"),
    )
    game = C.new_chat_game(base, card(depth_prompt="Secret."), game_id="g1")
    asyncio.run(C.start_chat(game))
    return game


def ctx_with(writer, tmp_path: Path, **chat) -> TurnContext:
    settings = Settings(paths=Paths.under(tmp_path), chat=ChatSettings(**chat))
    return TurnContext(Models(FakeLLM({}), writer), settings)  # type: ignore[arg-type]


def test_a_chat_game_opens_on_the_greeting_with_its_macros(chat_game):
    assert chat_game.mode == GameMode.CHAT and chat_game.chat is not None
    (entry,) = chat_game.transcript
    assert (entry.kind, entry.text) == (EntryKind.PROSE, "*Thistle folds her arms.* Sit, Mira.")
    assert chat_game.chat.persona == "Mira (they/them)"


def test_a_turn_is_one_streamed_writer_call_on_the_built_request(chat_game, tmp_path):
    writer = FakeLLM({}, prose=["*She grins.* A debt is a debt."], model="w")
    asyncio.run(C.run_chat_turn(chat_game, "I sit.", ctx_with(writer, tmp_path)))
    (messages,) = writer.prose_messages
    expected = build(
        DEFAULT, chat_game.chat.card, chat_game.chat.persona, "Mira", C.chat_lines(chat_game)[:-1]
    )
    assert messages == expected.messages
    kinds = [e.kind for e in chat_game.transcript]
    assert kinds == ["prose", "player", "step", "prose"]
    step = chat_game.transcript[2].step
    assert (
        step.name == "chat"
        and step.data["preset"] == "built-in"
        and step.data["messages"] == len(messages)
    )
    assert step.data["injections"] == ["depth 4: card's depth prompt (system)"]
    assert [x.role for x in C.chat_lines(chat_game)] == ["assistant", "user", "assistant"]


def test_a_failed_call_leaves_a_note_and_the_players_message(chat_game, tmp_path):
    writer = FakeLLM({}, prose=[RuntimeError("down")])
    with pytest.raises(RuntimeError):
        asyncio.run(C.run_chat_turn(chat_game, "I sit.", ctx_with(writer, tmp_path)))
    assert [e.kind for e in chat_game.transcript][-1] == "system"
    assert "The writer failed" in chat_game.transcript[-1].text


def test_the_cut_is_kept_in_the_game(chat_game, tmp_path):
    writer = FakeLLM({}, prose=["y" * 4000 for _ in range(12)])
    ctx = ctx_with(writer, tmp_path, prompt_tokens=4000, cut_tokens=1500)
    for i in range(12):
        asyncio.run(C.run_chat_turn(chat_game, f"turn {i} " + "x" * 2000, ctx))
    assert chat_game.chat.cut > 0
    assert all(estimate(m) <= 4000 for m in writer.prose_messages)


def test_an_edit_changes_the_text_later_turns_are_built_on(chat_game, tmp_path):
    writer = FakeLLM({}, prose=["First reply.", "Second reply."])
    ctx = ctx_with(writer, tmp_path)
    asyncio.run(C.run_chat_turn(chat_game, "I sit.", ctx))
    reply = next(e for e in reversed(chat_game.transcript) if e.kind == EntryKind.PROSE)
    assert C.edit_message(chat_game, reply.id, "An edited reply.")
    assert not C.edit_message(chat_game, reply.id, "An edited reply.")  # no change, no record
    asyncio.run(C.run_chat_turn(chat_game, "Go on.", ctx))
    assert {"role": "assistant", "content": "An edited reply."} in writer.prose_messages[-1]
    edit = next(e for e in chat_game.transcript if e.step and e.step.name == "edit")
    assert edit.step.data == {
        "kind": "edit",
        "entry_id": reply.id,
        "before": "First reply.",
        "after": "An edited reply.",
    }
    with pytest.raises(ValueError, match="not a message"):
        C.edit_message(chat_game, edit.id, "x")


def test_a_chat_game_replays_with_its_edits_and_no_divergence(chat_game, tmp_path):
    writer = Scripted(WRITER, {"chat": ["Reply one.", "Reply two."]})
    settings = Settings(paths=Paths.under(tmp_path), planner=WRITER, writer=WRITER)
    ctx = TurnContext(Models(writer, writer), settings)
    for text in ("I sit.", "Go on."):
        chat_game.last_action = LastAction(text=text)
        asyncio.run(C.run_chat_turn(chat_game, text, ctx))
        player = next(e for e in reversed(chat_game.transcript) if e.kind == EntryKind.PLAYER)
        C.edit_message(
            chat_game, player.id, text + " (edited)"
        )  # the next request carries the new text
    store = GameStore(tmp_path / "games")
    store.save(chat_game)
    recorded = store.with_data(store.load(chat_game.game_id))

    def calls(entry):
        return traces.calls(tmp_path / "games" / chat_game.game_id, entry)

    assert [a.kind for a in R.actions(recorded)] == ["opening", "turn", "edit", "turn", "edit"]
    assert [a.text for a in R.actions(recorded) if a.kind == "turn"] == ["I sit.", "Go on."]
    result = asyncio.run(R.replay(recorded, calls, settings))
    assert result.divergences == []
    assert R.differences(R.normalized(recorded, calls), R.normalized(result.game)) == []


# --- settings and the card ------------------------------------------------------------------------------------------


def test_chat_settings_and_the_mode_are_read_from_the_config(tmp_path):
    cfg = tmp_path / "data" / "tavern.toml"
    cfg.parent.mkdir()
    cfg.write_text(
        '[game]\nmode = "chat"\n[chat]\npreset = "presets/pixi.json"\nprompt_tokens = 16000\n',
        encoding="utf-8",
    )
    s = load_settings(Paths.under(tmp_path))
    assert s.game.mode == "chat" and s.chat.prompt_tokens == 16000
    assert s.chat.preset_path(s.paths.config) == tmp_path / "data" / "presets" / "pixi.json"
    assert ChatSettings().preset_path(cfg) is None
    cfg.write_text('[game]\nmode = "freeform"\n', encoding="utf-8")
    with pytest.raises(SettingsError, match="mode"):
        load_settings(Paths.under(tmp_path))
    with pytest.raises(ValueError, match="cut_tokens"):
        ChatSettings(prompt_tokens=1000, cut_tokens=1000)
    assert GameSettings().mode == "staged"


def test_the_cards_depth_prompt_keeps_its_depth_and_role():
    raw = {
        "spec": "chara_card_v2",
        "data": {
            "name": "X",
            "extensions": {"depth_prompt": {"prompt": " p ", "depth": 2, "role": "user"}},
        },
    }
    c = normalize_card(json.dumps(raw), "x.json")
    assert (c.depth_prompt, c.depth_prompt_depth, c.depth_prompt_role) == ("p", 2, "user")
    raw["data"]["extensions"]["depth_prompt"] = {"prompt": "p"}
    c = normalize_card(json.dumps(raw), "x.json")
    assert (c.depth_prompt_depth, c.depth_prompt_role) == (4, "system")


# --- through the API ------------------------------------------------------------------------------------------------


@pytest.fixture
def chat_client(tmp_path):
    replies = iter(f"Reply {i}." for i in range(100))
    writer = FakeLLM({}, model="w")

    async def prose(*, stage, label, messages, trace, on_delta=None, **_):
        writer.prose_messages.append(messages)

        trace.append(LLMCall(stage=stage, label=label, messages=messages, ok=True, role="writer"))
        await asyncio.sleep(0.01)
        return next(replies)

    writer.prose = prose  # type: ignore[method-assign]
    fake_models = SimpleNamespace(
        describe=lambda: {
            "planner": model_info("w"),
            "writer": model_info("w"),
            "single_model": True,
        },
        detect_context=lambda: asyncio.sleep(0),
        planner=writer,
        writer=writer,
        single_model=True,
    )
    services = Services.under(
        Paths.under(tmp_path), models=cast("Models", fake_models), cards=FakeCards([card()])
    )
    services.storage.players.save("mira", PlayerProfile(name="Mira", pronouns="she/her"))
    with TestClient(create_app(services)) as c:
        yield c, writer


def _texts(g, kind):
    return [e["text"] for e in g["entries"] if e["kind"] == kind]


def test_a_chat_game_through_the_api_turn_reroll_undo_edit(chat_client):
    client, writer = chat_client
    r = client.post("/api/games", json={"card_id": "fae-1", "mode": "chat", "player": "mira"})
    assert r.status_code == 200, r.text
    gid = r.json()["game_id"]
    g = wait(client, gid)
    assert g["world"]["mode"] == "chat" and _texts(g, "prose") == [
        "*Thistle folds her arms.* Sit, Mira."
    ]

    client.post(f"/api/games/{gid}/turn", json={"text": "I sit."})
    g = wait(client, gid)
    assert _texts(g, "prose")[-1] == "Reply 0."
    # a reroll repeats the one call and keeps the swipe
    assert client.post(f"/api/games/{gid}/reroll").status_code == 202
    g = wait(client, gid)
    assert _texts(g, "prose")[-1] == "Reply 1." and g["world"]["swipe_count"] == 2
    assert client.post(f"/api/games/{gid}/swipe", json={"index": 0}).json()["count"] == 2
    g = client.get(f"/api/games/{gid}").json()
    assert _texts(g, "prose")[-1] == "Reply 0."

    # an edit of the player's message: the reroll answers the message as it now reads
    player = next(e for e in g["entries"] if e["kind"] == "player")
    r = client.post(
        f"/api/games/{gid}/entries/{player['id']}/edit", json={"text": "I sit, warily."}
    )
    assert r.status_code == 200 and r.json() == {"entry_id": player["id"]}
    client.post(f"/api/games/{gid}/reroll")
    wait(client, gid)
    assert writer.prose_messages[-1][-1] == {"role": "user", "content": "I sit, warily."}
    bad = client.post(f"/api/games/{gid}/entries/9999/edit", json={"text": "x"})
    assert bad.status_code == 400

    client.post(f"/api/games/{gid}/turn", json={"text": "Go on."})
    g = wait(client, gid)
    assert client.post(f"/api/games/{gid}/undo").json() == {"turn": 1}
    g = client.get(f"/api/games/{gid}").json()
    assert _texts(g, "player")[-1] == "I sit, warily."
    assert client.post(f"/api/games/{gid}/chapter", json={"choice": "end"}).status_code == 409


def test_a_chat_game_needs_a_player_and_a_known_card(chat_client):
    client, _ = chat_client
    assert client.post("/api/games", json={"card_id": "fae-1", "mode": "chat"}).status_code == 400
    assert (
        client.post(
            "/api/games", json={"card_id": "nope", "mode": "chat", "player": "mira"}
        ).status_code
        == 404
    )
    assert (
        client.post(
            "/api/games", json={"card_id": "fae-1", "mode": "chat", "player": "x"}
        ).status_code
        == 404
    )


def test_an_edit_of_an_earlier_reply_survives_a_reroll_a_swipe_and_an_undo(chat_client):
    client, writer = chat_client
    gid = client.post(
        "/api/games", json={"card_id": "fae-1", "mode": "chat", "player": "mira"}
    ).json()["game_id"]
    wait(client, gid)
    for text in ("I sit.", "Go on."):
        client.post(f"/api/games/{gid}/turn", json={"text": text})
        wait(client, gid)
    client.post(f"/api/games/{gid}/reroll")  # a variant of turn 2 to swipe to later
    g = wait(client, gid)
    first_reply = next(e for e in g["entries"] if e["kind"] == "prose" and e["turn"] == 1)
    client.post(
        f"/api/games/{gid}/entries/{first_reply['id']}/edit", json={"text": "An edited reply."}
    )

    client.post(f"/api/games/{gid}/reroll")
    g = wait(client, gid)
    assert {"role": "assistant", "content": "An edited reply."} in writer.prose_messages[-1]
    for index in (0, 1):
        client.post(f"/api/games/{gid}/swipe", json={"index": index})
        g = client.get(f"/api/games/{gid}").json()
        assert "An edited reply." in _texts(g, "prose")
    client.post(f"/api/games/{gid}/undo")
    g = client.get(f"/api/games/{gid}").json()
    assert _texts(g, "prose")[-1] == "An edited reply." and g["world"]["turn"] == 1
