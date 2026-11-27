"""TASK-048: the chat mode's book. The keeper's answer merged (aliases, deleted, locked, quotes, the player), the
choice by presence, the core chosen at a cut and frozen until the next, the newcomers at depth 3, the switch, a
failed or slow keeper, the player's changes, replay and the API."""

import asyncio
import json
from itertools import pairwise
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any, cast

import pytest
from fastapi.testclient import TestClient

from agentic_tavern import replay as R
from agentic_tavern.api.app import create_app
from agentic_tavern.api.deps import Services
from agentic_tavern.chat.book import (
    Book,
    KeeperAnswer,
    KeptEntry,
    ReviewAnswer,
    Same,
    block,
    chosen,
    core_for,
    join,
    merge,
    named_in,
    newcomers,
    norm,
    unfound_quotes,
)
from agentic_tavern.chat.keeper import system, user_message
from agentic_tavern.chat.preset import DEFAULT
from agentic_tavern.chat.prompt import ChatLine, build
from agentic_tavern.game import chat as C
from agentic_tavern.game.context import TurnContext
from agentic_tavern.game.enums import EntryKind, StepStatus
from agentic_tavern.game.state import LastAction
from agentic_tavern.llm.models import Models
from agentic_tavern.llm.trace import LLMCall
from agentic_tavern.models import PlayerProfile, SessionState
from agentic_tavern.settings import ChatSettings, Paths, Settings, SettingsSource
from agentic_tavern.storage import traces
from agentic_tavern.storage.games import GameStore
from tests.fakes import FakeLLM, model_info
from tests.test_chat_mode import PRESET, card
from tests.test_replay import WRITER, Scripted
from tests.test_store import FakeCards, wait

if TYPE_CHECKING:
    from pathlib import Path

ABOUT = "A fae debt collector with a ledger of names, thin and amused, who keeps every bargain to the letter."


@pytest.fixture
def chat_game():
    base = SessionState(
        card_id="fae-1",
        card_name="Thistle",
        source_file="fae.png",
        player=PlayerProfile(name="Mira"),
    )
    game = C.new_chat_game(base, card(), game_id="g1")
    asyncio.run(C.start_chat(game))
    return game


def kept(name, about="", **kw):
    return KeptEntry(name=name, about=about, **kw)


def answer(present=(), *entries):
    return KeeperAnswer(present=list(present), entries=list(entries))


# --- the merge ----------------------------------------------------------------------------------------------------


def test_a_new_name_is_an_entry_and_a_known_name_or_alias_joins_it():
    book = Book()
    done = merge(book, answer(["Wren"], kept("Wren", ABOUT, aliases=["the clerk"])), 1, "")
    assert done.added == ["Wren"] and done.present == ["Wren"]
    (wren,) = book.entries
    assert (wren.aliases, wren.first_turn, wren.seen, wren.rev) == (["the clerk"], 1, [1], 1)
    # the same person under a new name, named by an alias: joined, the new name an alias
    done = merge(book, answer(["Clerk"], kept("Wren Ashby", aliases=["The Clerk"])), 2, "")
    assert len(book.entries) == 1 and wren.aliases == ["the clerk", "Wren Ashby"]
    assert done.changed == ["Wren (alias)"] and wren.seen == [1, 2]
    assert book.find("wren ashby") is wren and book.find("Clerk") is wren


def test_the_player_is_never_an_entry_and_a_stub_is_free():
    book = Book()
    done = merge(
        book, answer(["Mira", "Oak"], kept("Mira", ABOUT), kept("Oak")), 1, "", player=["Mira"]
    )
    assert [e.name for e in book.entries] == ["Oak"] and done.added == ["Oak (stub)"]
    assert book.live() == []  # a stub is never sent


def test_a_deleted_entry_stays_deleted_and_a_locked_one_keeps_its_text():
    book = Book()
    merge(book, answer((), kept("Wren", ABOUT), kept("Oak", "An oak.")), 1, "")
    wren, oak = book.entries
    wren.deleted, oak.locked = True, True
    done = merge(
        book,
        answer(["Wren", "Oak"], kept("Wren", "Back again."), kept("Oak", "A birch.", where="here")),
        2,
        "",
    )
    assert done.refused == ["Wren: deleted by the player"]
    assert (oak.about, oak.where) == ("An oak.", "") and book.present == [oak.id]
    assert len(book.entries) == 2


def test_a_quote_the_chat_does_not_hold_is_refused():
    source = "Wren says, “I never forget a name.”"
    assert unfound_quotes('She said "I never forget a name."', source) == []
    assert unfound_quotes('She said "I forgive every debt."', source) == ["i forgive every debt."]
    assert unfound_quotes('"Short one"', source) == []  # under three words: a name or a phrase
    book = Book()
    done = merge(
        book, answer((), kept("Wren", 'Says "I forgive every debt".', lately="kind")), 1, source
    )
    assert done.refused and book.entries[0].about == "" and book.entries[0].lately == "kind"


def test_a_new_entry_starts_where_the_chat_first_names_it_and_a_place_has_no_where():
    book = Book()
    lines = [
        (1, "We pass the Lace Market."),
        (2, "Nothing."),
        (5, "Back at the lace market, Wren waits."),
    ]
    merge(
        book,
        answer(
            ["Wren"],
            kept("the Lace Market", ABOUT, kind="place", where="Mira stands at its end"),
            kept("Wren", ABOUT, where="at the market"),
        ),
        5,
        "",
        lines=lines,
    )
    market, wren = book.entries
    assert (market.first_turn, wren.first_turn) == (1, 5)
    merge(
        book,
        answer([], kept("the grey", ABOUT, kind="place")),
        9,
        "",
        lines=[(2, "a grey sky"), (9, "")],
    )
    grey = book.find("the grey")
    assert grey is not None and grey.first_turn == 9  # one common word: not matched
    assert market.where == "" and wren.where == "at the market"
    assert "Last seen" not in market.text() and "Last seen" in wren.text()


def test_the_keeper_is_shown_the_scene_before_and_the_exchange_before_as_context():
    book = Book()
    merge(book, answer(["Wren"], kept("Wren", ABOUT)), 1, "")
    before = [ChatLine(role="user", text="Three coppers?", turn=1)]
    passage = [ChatLine(role="assistant", text="Two, then.", turn=2)]
    text = user_message(book, passage, "Mira", "Thistle", before=before)
    assert "In the scene before the passage: Wren" in text
    assert text.index("Three coppers?") < text.index("The new passage") < text.index("Two, then.")
    assert "already kept" not in user_message(book, passage, "Mira", "Thistle")


def test_a_review_corrects_entries_but_adds_none_and_leaves_the_scene():
    book = Book()
    merge(book, answer(["Wren"], kept("Wren", ABOUT, where="at the gate")), 1, "")
    done = merge(
        book,
        KeeperAnswer(entries=[kept("Wren", where="gone home"), kept("Oak", ABOUT)]),
        5,
        "",
        review=True,
    )
    (wren,) = book.entries
    assert wren.where == "gone home" and done.changed == ["Wren (where)"]
    assert done.refused == ["Oak: not in the book (a review does not add)"]
    assert book.present == [wren.id] and book.kept_to == 1


def test_two_entries_found_to_be_one_are_joined():
    book = Book()
    merge(
        book,
        answer(["the muddy man"], kept("the muddy man", ABOUT, where="across the street")),
        2,
        "",
    )
    merge(book, answer(["the muddy man"], kept("Hallow", "")), 6, "")
    hallow = book.find("Hallow")
    assert hallow is not None
    hallow.seen = [6]
    assert join(book, "Hallow", "the muddy man") == "the muddy man joined into Hallow"
    (one,) = book.entries
    assert one is hallow and one.aliases == ["the muddy man"] and one.about == ABOUT
    assert (one.first_turn, one.seen, one.where) == (2, [2, 6], "across the street")
    assert book.present == [one.id] and book.find("the muddy man") is one
    assert "not two entries" in join(book, "Hallow", "nobody")


def test_names_compare_without_case_article_or_punctuation():
    assert norm("The Gilded  Hook!") == norm("gilded hook") == "gilded hook"
    book = Book()
    merge(book, answer((), kept("The Gilded Hook", ABOUT, kind="place")), 1, "")
    assert [e.name for e in named_in(book, ["we sail to the gilded hook tonight"])] == [
        "The Gilded Hook"
    ]
    assert named_in(book, ["a gilded hooks"]) == []


# --- the choice and the core --------------------------------------------------------------------------------------


def _book(*names, turn=1):
    book = Book()
    merge(book, answer(names, *(kept(n, f"{n} {ABOUT}") for n in names)), turn, "")
    return book


def test_the_choice_is_pinned_then_present_then_named_and_never_fresh():
    book = _book("Wren", "Oak", "Ash", "Elm", turn=1)
    wren, oak, ash, elm = book.entries
    book.present = [oak.id]
    elm.pinned = True
    # at turn 2 everything was first seen in the last exchange: only the pinned entry
    assert chosen(book, 2, ["Ash?"], 9999) == [elm]
    assert chosen(book, 5, ["Where is Ash?"], 9999) == [elm, oak, ash]
    # the budget: what does not fit is left out, in order
    assert chosen(book, 5, ["Ash"], elm.tokens() + oak.tokens()) == [elm, oak]
    del wren


def test_the_core_holds_the_entries_most_present_since_the_cut():
    book = _book("Wren", "Oak", "Ash", turn=1)
    wren, oak, ash = book.entries
    for t in (10, 11, 12):
        merge(book, answer(["Oak"]), t, "")
    merge(book, answer(["Ash"]), 12, "")
    core = core_for(book, 6, 10, 9999)
    assert core.ids == [oak.id, ash.id] and core.cut == 6  # Wren not seen since turn 10
    assert core.text == block([oak, ash])
    assert core.holds(oak) and not core.holds(wren)
    oak.rev += 1  # changed since the core was frozen: a newcomer again
    assert newcomers([oak, ash, wren], core) == [oak, wren]
    assert core_for(book, 6, 10, 0).ids == []


def test_the_book_goes_in_the_world_info_marker_and_at_depth_3():
    lines = [
        ChatLine("assistant", "Hello."),
        ChatLine("user", "Hi."),
        ChatLine("assistant", "So."),
        ChatLine("user", "Go."),
    ]
    plain = build(DEFAULT, card(), "Mira", "Mira", lines)
    from agentic_tavern.chat.prompt import Injection

    built = build(
        DEFAULT,
        card(),
        "Mira",
        "Mira",
        lines,
        world_before="CORE",
        injections=[Injection("NEW", 3, "system", "the book")],
    )
    assert "CORE" in built.messages[0]["content"] and "CORE" not in plain.messages[0]["content"]
    assert built.messages[-4] == {"role": "system", "content": "NEW"}
    assert built.injections == ["depth 3: the book (system)"]
    # pixijb-like: the preset's wi_format wraps it
    wrapped = PRESET.model_copy(update={"wi_format": "[World]\n{0}"})
    from agentic_tavern.chat.prompt import format_world_info

    assert (
        format_world_info("CORE", wrapped) == "[World]\nCORE"
        and format_world_info("", wrapped) == ""
    )


# --- in a chat game -----------------------------------------------------------------------------------------------


def ctx_book(planner, writer, tmp_path: Path, **chat: Any) -> TurnContext:
    options: dict[str, Any] = {"book": True, **chat}
    settings = Settings(paths=Paths.under(tmp_path), chat=ChatSettings(**options))
    return TurnContext(Models(planner, writer), settings)  # type: ignore[arg-type]


def _steps(game, name):
    return [e.step for e in game.transcript if e.step and e.step.name == name]


def test_the_keeper_runs_after_the_reply_and_the_next_request_carries_the_book(chat_game, tmp_path):
    planner = FakeLLM(
        {
            "keeper": [
                answer(["Wren"], kept("Wren", ABOUT, where="at the gate")),
                answer(["Wren"]),
                answer(["Wren"]),
            ]
        }
    )
    writer = FakeLLM({}, prose=["Wren waits.", "Wren nods.", "Wren smiles."], model="w")
    ctx = ctx_book(planner, writer, tmp_path)
    asyncio.run(C.run_chat_turn(chat_game, "I sit.", ctx))
    # the first request: an empty book, so the plain request
    plain = build(
        DEFAULT, chat_game.chat.card, chat_game.chat.persona, "Mira", C.chat_lines(chat_game)[:2]
    )
    assert writer.prose_messages[0] == plain.messages
    assert [e.kind for e in chat_game.transcript][-2:] == ["prose", "step"]
    (keeper,) = _steps(chat_game, "keeper")
    assert keeper.data["added"] == ["Wren"] and keeper.data["turns"] == [0, 1]
    assert chat_game.chat.book.kept_to == 1
    # turn 2: Wren was first seen in the last exchange, so not sent; turn 3: sent at depth 3
    asyncio.run(C.run_chat_turn(chat_game, "Hello, Wren.", ctx))
    assert not any("debt collector" in m["content"] for m in writer.prose_messages[1])
    asyncio.run(C.run_chat_turn(chat_game, "And then?", ctx))
    last = writer.prose_messages[2]
    assert (
        last[-4]["content"].startswith("Wren: A fae debt collector")
        and last[-4]["role"] == "system"
    )
    step = _steps(chat_game, "chat")[-1]
    assert (
        step.data["book"] == ["Wren"]
        and step.data["core"] == []
        and "depth 3: the book (system)" in step.data["injections"]
    )
    # the keeper's prompt: the same system part every turn; the user part the index, the entries, the passage
    sys_parts = {c.split("\n\n")[0] for c in [system(chat_game.chat.card, "Mira", "Thistle")]}
    assert len(sys_parts) == 1
    assert "- Wren (person)" in user_message(
        chat_game.chat.book, C.chat_lines(chat_game)[-2:], "Mira", "Thistle"
    )


def test_with_the_book_off_there_is_no_keeper_and_the_request_is_plain(chat_game, tmp_path):
    planner = FakeLLM({})
    writer = FakeLLM({}, prose=["One.", "Two."], model="w")
    ctx = ctx_book(planner, writer, tmp_path, book=False)
    chat_game.chat.book = _book("Thistle", turn=0)
    for text in ("I sit.", "Thistle?"):
        asyncio.run(C.run_chat_turn(chat_game, text, ctx))
    assert planner.calls == [] and _steps(chat_game, "keeper") == []
    expected = build(
        DEFAULT, chat_game.chat.card, chat_game.chat.persona, "Mira", C.chat_lines(chat_game)[:-1]
    )
    assert writer.prose_messages[-1] == expected.messages


def test_a_failed_keeper_leaves_the_book_and_the_next_one_reads_what_it_missed(chat_game, tmp_path):
    planner = FakeLLM({"keeper": [RuntimeError("down"), answer(["Wren"], kept("Wren", ABOUT))]})

    async def structured(*, stage, label, output, trace, **_):
        trace.append(LLMCall(stage=stage, label=label, ok=True))
        result = planner.outputs[stage].pop(0)
        if isinstance(result, Exception):
            raise result
        return result

    planner.structured = structured  # type: ignore[method-assign]
    writer = FakeLLM({}, prose=["One.", "Two."], model="w")
    ctx = ctx_book(planner, writer, tmp_path)
    asyncio.run(C.run_chat_turn(chat_game, "I sit.", ctx))
    first = _steps(chat_game, "keeper")[0]
    assert first.status == StepStatus.ERROR and chat_game.chat.book.entries == []
    assert chat_game.transcript[-2].kind == EntryKind.PROSE  # the reply stands
    asyncio.run(C.run_chat_turn(chat_game, "Go on.", ctx))
    second = _steps(chat_game, "keeper")[1]
    assert second.data["turns"] == [0, 1, 2] and [e.name for e in chat_game.chat.book.entries] == [
        "Wren"
    ]


def test_a_slow_keeper_is_skipped(chat_game, tmp_path):
    planner = FakeLLM({})

    async def structured(**_):
        await asyncio.sleep(5)

    planner.structured = structured  # type: ignore[method-assign]
    writer = FakeLLM({}, prose=["One."], model="w")
    ctx = ctx_book(planner, writer, tmp_path, keeper_timeout_s=0.05)
    asyncio.run(C.run_chat_turn(chat_game, "I sit.", ctx))
    (keeper,) = _steps(chat_game, "keeper")
    assert keeper.status == StepStatus.SKIPPED and chat_game.chat.book.kept_to == -1


def test_the_core_is_frozen_between_cuts_and_chosen_again_at_a_cut(chat_game, tmp_path):
    turns = 14
    planner = FakeLLM({"keeper": [answer(["Wren"], kept("Wren", ABOUT)) for _ in range(turns)]})
    writer = FakeLLM({}, prose=["Wren " + "y" * 3000 for _ in range(turns)], model="w")
    ctx = ctx_book(planner, writer, tmp_path, prompt_tokens=4000, cut_tokens=1500)
    for i in range(turns):
        asyncio.run(C.run_chat_turn(chat_game, f"turn {i} " + "x" * 1500, ctx))
        if (
            i == 5
        ):  # the keeper's text changes between cuts: the core stays, the entry goes in at depth 3
            C.edit_book(chat_game, chat_game.chat.book.entries[0].id, {"where": "by the well"})
    steps = _steps(chat_game, "chat")
    cuts = [s.data["cut"] for s in steps]
    assert len(set(cuts)) >= 3, cuts
    systems = [m[0]["content"] for m in writer.prose_messages]
    pairs = list(zip(cuts, systems, strict=True))
    for (c1, s1), (c2, s2) in pairwise(pairs):
        if c1 == c2:  # the same cut: the same system part, byte for byte
            assert s1 == s2
    after_first_cut = next(s for s in steps if s.data["cut"])
    assert after_first_cut.data["core"] == ["Wren"] and after_first_cut.data["core_cut"]
    later = [s for s in steps if s.data["cut"] == after_first_cut.data["cut"]][1:]
    assert all(not s.data["core_cut"] for s in later)


def test_the_players_change_locks_the_entry_and_is_a_step(chat_game):
    chat_game.chat.book = _book("Wren", turn=0)
    wren = chat_game.chat.book.entries[0]
    rev = wren.rev
    C.edit_book(chat_game, wren.id, {"about": "A changed paragraph.", "pinned": True})
    assert wren.locked and wren.pinned and wren.rev == rev + 1
    (step,) = _steps(chat_game, "book")
    assert step.data["changes"] == {"about": "A changed paragraph.", "pinned": True, "locked": True}
    C.edit_book(chat_game, wren.id, {"locked": False})
    assert not wren.locked
    for bad in ({"kind": "ghost"}, {"name": ""}, {"seen": [1]}, {"pinned": "yes"}):
        with pytest.raises(ValueError, match="cannot"):
            C.edit_book(chat_game, wren.id, bad)
    with pytest.raises(ValueError, match="no entry"):
        C.edit_book(chat_game, 999, {"pinned": True})


def test_a_chat_game_with_a_book_replays_with_no_divergence(chat_game, tmp_path):
    keeper = [
        json.dumps(
            {"present": ["Wren"], "entries": [{"name": "Wren", "kind": "person", "about": ABOUT}]}
        ),
        json.dumps({"present": ["Wren"], "entries": []}),
        json.dumps({"present": ["Wren"], "entries": [{"name": "Wren", "where": "at the gate"}]}),
        # the review after the third reply
        json.dumps({"entries": [{"name": "Wren", "where": "by the well"}], "same": []}),
    ]
    client = Scripted(WRITER, {"chat": ["One.", "Two.", "Three."], "keeper": keeper})
    settings = Settings(
        paths=Paths.under(tmp_path),
        planner=WRITER,
        writer=WRITER,
        chat=ChatSettings(book=True, review_every=3),
    )
    ctx = TurnContext(Models(client, client), settings)
    for i, text in enumerate(("I sit.", "Go on.", "And?")):
        chat_game.last_action = LastAction(text=text)
        asyncio.run(C.run_chat_turn(chat_game, text, ctx))
        if i == 0:
            C.edit_book(chat_game, chat_game.chat.book.entries[0].id, {"pinned": True})
    assert chat_game.chat.book.entries[0].where == "by the well"
    store = GameStore(tmp_path / "games")
    store.save(chat_game)
    recorded = store.load(chat_game.game_id)

    def calls(entry):
        return traces.calls(tmp_path / "games" / chat_game.game_id, entry)

    assert [a.kind for a in R.actions(recorded)] == ["opening", "turn", "book", "turn", "turn"]
    result = asyncio.run(R.replay(recorded, calls, settings))
    assert result.divergences == []
    assert R.differences(R.normalized(recorded, calls), R.normalized(result.game)) == []
    assert result.game.chat is not None and recorded.chat is not None
    assert result.game.chat.book == recorded.chat.book


# --- through the API ----------------------------------------------------------------------------------------------


@pytest.fixture
def book_client(tmp_path):
    replies = iter(f"Wren says {i}." for i in range(100))
    writer = FakeLLM({}, model="w")

    async def prose(*, stage, label, messages, trace, **_):
        writer.prose_messages.append(messages)
        trace.append(LLMCall(stage=stage, label=label, messages=messages, ok=True, role="writer"))
        await asyncio.sleep(0.01)
        return next(replies)

    async def structured(*, stage, label, output, trace, **_):
        trace.append(LLMCall(stage=stage, label=label, ok=True, role="planner"))
        return answer(["Wren"], kept("Wren", ABOUT))

    writer.prose = prose  # type: ignore[method-assign]
    writer.structured = structured  # type: ignore[method-assign]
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
    paths = Paths.under(tmp_path)
    source = SettingsSource(fixed=Settings(paths=paths, chat=ChatSettings(book=True)))
    services = Services.create(
        source, models=cast("Models", fake_models), cards=FakeCards([card()])
    )
    services.storage.players.save("mira", PlayerProfile(name="Mira", pronouns="she/her"))
    with TestClient(create_app(services)) as c:
        yield c


def test_the_book_through_the_api(book_client):
    client = book_client
    gid = client.post(
        "/api/games", json={"card_id": "fae-1", "mode": "chat", "player": "mira"}
    ).json()["game_id"]
    wait(client, gid)
    assert client.get(f"/api/games/{gid}/book").json()["entries"] == []
    client.post(f"/api/games/{gid}/turn", json={"text": "I sit."})
    wait(client, gid)
    book = client.get(f"/api/games/{gid}/book").json()
    (wren,) = book["entries"]
    assert wren["name"] == "Wren" and book["present"] == [wren["id"]]
    r = client.patch(f"/api/games/{gid}/book/{wren['id']}", json={"lately": "owes a favour"})
    assert r.status_code == 200 and r.json()["locked"] and r.json()["lately"] == "owes a favour"
    assert client.patch(f"/api/games/{gid}/book/999", json={"pinned": True}).status_code == 404
    assert (
        client.patch(f"/api/games/{gid}/book/{wren['id']}", json={"kind": "ghost"}).status_code
        == 400
    )
    # an undo of the turn takes the keeper's entry with it
    client.post(f"/api/games/{gid}/turn", json={"text": "Go on."})
    wait(client, gid)
    client.post(f"/api/games/{gid}/undo")
    assert client.get(f"/api/games/{gid}/book").json()["entries"][0]["lately"] == "owes a favour"


def test_a_pronoun_or_a_bare_word_is_never_a_name():
    book = Book()
    merge(
        book,
        answer(
            ["he"], kept("the debtor", ABOUT, aliases=["he", "the man", "Old Corvel"]), kept("She")
        ),
        1,
        "",
    )
    (debtor,) = book.entries
    assert debtor.aliases == ["Old Corvel"] and book.present == []


def test_the_keeper_can_run_every_nth_reply_and_reads_what_came_since(chat_game, tmp_path):
    planner = FakeLLM({"keeper": [answer(["Wren"], kept("Wren", ABOUT)), answer(["Wren"])]})
    writer = FakeLLM({}, prose=["One.", "Two.", "Three.", "Four."], model="w")
    ctx = ctx_book(planner, writer, tmp_path, keeper_every=2)
    for text in ("a", "b", "c", "d"):
        asyncio.run(C.run_chat_turn(chat_game, text, ctx))
    assert [s.data["turns"] for s in _steps(chat_game, "keeper")] == [[0, 1, 2], [3, 4]]


def test_the_review_runs_after_every_nth_reply_on_the_whole_book(chat_game, tmp_path):
    planner = FakeLLM(
        {
            "keeper": [
                answer(["Wren"], kept("Wren", ABOUT, where="at the gate")),
                answer([]),
                ReviewAnswer(
                    entries=[kept("Wren", where="gone home")], same=[Same(keep="Wren", drop="x")]
                ),
            ]
        }
    )
    writer = FakeLLM({}, prose=["Wren waits.", "Wren leaves."], model="w")
    ctx = ctx_book(planner, writer, tmp_path, review_every=2)
    asyncio.run(C.run_chat_turn(chat_game, "I sit.", ctx))
    assert planner.calls == ["keeper"]
    asyncio.run(C.run_chat_turn(chat_game, "Goodbye.", ctx))
    assert planner.calls == ["keeper", "keeper", "review"]
    review = _steps(chat_game, "keeper")[-1]
    assert review.data["review"] and review.data["turns"] == [1, 2]
    assert (
        review.data["changed"] == ["Wren (where)"] and "not two entries" in review.data["joined"][0]
    )
    assert chat_game.chat.book.entries[0].where == "gone home"
