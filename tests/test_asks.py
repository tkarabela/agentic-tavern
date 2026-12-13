"""TASK-022: the list of what each NPC has asked for, and what came of it, shown to its actor and the director."""

import asyncio

from agentic_tavern.game import prompts as P
from agentic_tavern.game.enums import EntryKind, EventSource
from agentic_tavern.game.llm_schemas import AskedPoint, AsksList, CharacterAsks, PlayerAction
from agentic_tavern.game.migrations import load_game
from agentic_tavern.game.stages import Turn, asks, promote
from agentic_tavern.game.state import AskItem, Entry, EventRecord
from agentic_tavern.game.steps import AsksStep, step_data
from agentic_tavern.game.transcript import add
from agentic_tavern.game.turn import STAGES
from tests.fakes import FakeLLM, models

SIGN = AskItem(
    what="sign the contract",
    first_turn=2,
    times_since=3,
    status="refused",
    outcome="Kael said no at T4",
)
NAME = AskItem(what="the courier's name", first_turn=5, status="open")


class Broken(FakeLLM):
    """A planner whose every call fails."""

    async def structured(self, **kw):
        await super().structured(**kw)
        raise RuntimeError("no answer")


def _turn(game):
    entry = Entry(id=0, seq=0, turn=game.turn, kind=EntryKind.PLAYER)
    return Turn(text="", first=len(game.transcript), player_entry=entry)


def _recorded(game) -> AsksStep:
    """The record of the latest step, an asks step."""
    st = game.transcript[-1].step
    data = step_data(st.name, st.data)
    assert isinstance(data, AsksStep)
    return data


def _played(game, turns: int) -> None:
    """``turns`` turns, each with the player's input and one of Lucy's events."""
    for t in range(1, turns + 1):
        game.turn = t
        add(game, EntryKind.PLAYER, text=f"input {t}")
        game.ledger.append(
            EventRecord(
                id=f"t{t}", turn=t, actor_ids=["lucy"], description=f"Lucy asks for thing {t}"
            )
        )


def _answer(*characters: CharacterAsks) -> FakeLLM:
    return FakeLLM({"asks": [AsksList(characters=list(characters))]})


# --- when it runs ---------------------------------------------------------------------------------------------------


def test_a_list_never_built_is_due_then_every_four_turns(game):
    game.turn = 1
    assert asks.due(game)
    game.asks_turn = 1
    for t in (2, 3, 4):
        game.turn = t
        assert not asks.due(game)
    game.turn = 5
    assert asks.due(game)


def test_after_a_failure_it_waits_two_turns(game):
    game.turn = 3
    planner = Broken({})
    asyncio.run(asks.run(game, models(planner), _turn(game)))  # never raises
    assert game.asks_failed_turn == 3 and game.asks_turn == -1
    game.turn = 4
    assert not asks.due(game)
    game.turn = 5
    assert asks.due(game)


def test_it_is_queued_last_in_the_turn_after_promote():
    # TASK-084: the turn queues it; the record lane makes it (test_record_lane)
    assert STAGES[-2:] == (promote.run, asks.queue)


# --- the call -------------------------------------------------------------------------------------------------------


def test_the_list_is_built_from_the_turn_log(game):
    _played(game, 2)
    game.ledger.append(
        EventRecord(id="w", turn=2, description="Rain starts", source=EventSource.GM)
    )
    planner = _answer(
        CharacterAsks(
            id="lucy",
            items=[
                AskedPoint(
                    what="thing 1",
                    first_turn=1,
                    times_since=1,
                    status="answered",
                    outcome="given at T2",
                )
            ],
        )
    )
    asyncio.run(asks.run(game, models(planner), _turn(game)))
    assert game.asks == {
        "lucy": [
            AskItem(
                what="thing 1",
                first_turn=1,
                times_since=1,
                status="answered",
                outcome="given at T2",
            )
        ]
    }
    assert game.asks_turn == 2
    st = game.transcript[-1].step
    assert st.name == "asks" and st.status == "done" and step_data(st.name, st.data).kind == "asks"
    user = st.calls[0].messages[0]["content"]
    assert (
        "CHARACTERS:\n- id=lucy | Lucy Kushinada\n- id=maine | Maine\n- id=kiwi | Kiwi\n\n" in user
    )
    assert (
        "TURN LOG (turns before T3):\n"
        "T1 player: input 1\nT1 [lucy] Lucy asks for thing 1\n"
        "T2 player: input 2\nT2 [lucy] Lucy asks for thing 2\nT2 [world] Rain starts\n"
    ) in user
    assert "Lucy stole the shard" not in user  # the seed events are not turns


def test_a_later_build_reads_the_lists_and_the_turns_since(game):
    """TASK-064: the lists as last built, and the log of the turns after them only."""
    _played(game, 9)
    game.asks, game.asks_turn = {"lucy": [SIGN, NAME], "maine": []}, 5
    planner = _answer(CharacterAsks(id="lucy", items=[AskedPoint(what="thing 7", first_turn=7)]))
    asyncio.run(asks.run(game, models(planner), _turn(game)))
    user = game.transcript[-1].step.calls[0].messages[0]["content"]
    assert (
        "THE LISTS AS LAST BUILT (at T5):\n"
        "lucy:\n"
        "  - sign the contract (first put at T2, put 3 more times) — refused: Kael said no at T4\n"
        "  - the courier's name (first put at T5) — open: \n\n"
        "TURN LOG (the turns since, T6 to T9):\n"
        "T6 player: input 6\nT6 [lucy] Lucy asks for thing 6\n"
    ) in user
    assert "T9 [lucy] Lucy asks for thing 9\n" in user
    assert "T5 player" not in user and "thing 5" not in user and "maine:" not in user
    assert game.asks == {"lucy": [AskItem(what="thing 7", first_turn=7)]} and game.asks_turn == 9
    assert _recorded(game).since == 5 and _recorded(game).upto == 9


def test_lists_built_empty_say_so(game):
    _played(game, 6)
    game.asks, game.asks_turn = {}, 4
    user = P.asks_user(game)
    assert (
        "THE LISTS AS LAST BUILT (at T4):\n(no points yet)\n\nTURN LOG (the turns since, T5 to T6):\n"
        in user
    )


def test_a_failed_build_leaves_its_turns_for_the_next(game):
    _played(game, 9)
    game.asks, game.asks_turn = {"lucy": [NAME]}, 5
    asyncio.run(asks.run(game, models(Broken({})), _turn(game)))
    assert game.asks_turn == 5
    _played(game, 11)
    user = P.asks_user(game)
    assert (
        "TURN LOG (the turns since, T6 to T11):\nT6 player: input 6\n" in user
        and "T11 player" in user
    )


def test_the_prompt_does_not_grow_with_the_game(game):
    """The same lists and four turns of log at turn 12 and at turn 100: the same size, give or take the numbers."""
    sizes = []
    for t in (12, 100):
        _played(game, t)
        game.asks, game.asks_turn = {"lucy": [SIGN, NAME] * 3}, t - 4
        sizes.append(len(P.asks_user(game)))
    assert abs(sizes[1] - sizes[0]) <= 12


def test_unknown_ids_and_the_player_are_dropped_and_six_items_kept(game):
    game.turn = 1
    many = [AskedPoint(what=f"point {i}", first_turn=1) for i in range(8)]
    planner = _answer(
        CharacterAsks(id="lucy", items=many),
        CharacterAsks(id="nobody", items=many[:1]),
        CharacterAsks(id="player", items=many[:1]),
        CharacterAsks(id="maine", items=[]),
    )
    asyncio.run(asks.run(game, models(planner), _turn(game)))
    assert list(game.asks) == ["lucy"] and len(game.asks["lucy"]) == asks.MAX_ITEMS
    assert _recorded(game).dropped_ids == ["nobody", "player"]


def test_a_failed_call_keeps_the_list_and_the_turn(game):
    game.turn = 9
    game.asks, game.asks_turn = {"lucy": [SIGN]}, 4
    asyncio.run(asks.run(game, models(Broken({})), _turn(game)))
    assert game.asks == {"lucy": [SIGN]} and game.asks_turn == 4 and game.asks_failed_turn == 9
    st = game.transcript[-1].step
    assert st.status == "error" and "no answer" in _recorded(game).error


def test_a_long_log_drops_its_oldest_turns_first(game):
    _played(game, 30)
    user = P.asks_user(game, budget=150)
    assert "earlier turns left out)" in user and "T30 player: input 30" in user
    assert "T1 player:" not in user


# --- the prompts ----------------------------------------------------------------------------------------------------


def test_the_director_sees_every_list(game):
    action = PlayerAction(summary="waits")
    assert "WHAT EACH NPC HAS ASKED FOR" not in P.director_user(game, action, "r")
    game.asks, game.asks_turn = {"lucy": [SIGN, NAME], "maine": []}, 4
    assert (
        "\n\nWHAT EACH NPC HAS ASKED FOR, AND WHAT CAME OF IT (kept by the engine; answered, refused, done or dropped "
        "points are settled):\n"
        "lucy:\n"
        "  - sign the contract (first put at T2, put 3 more times) — refused: Kael said no at T4\n"
        "  - the courier's name (first put at T5) — open: \n"
        "\nCURRENT SCENE GOAL:"
    ) in P.director_user(game, action, "r")
    assert "maine:" not in P.director_user(game, action, "r")


def test_the_actor_sees_its_own_list_once_built(game):
    action = PlayerAction(summary="waits")
    head = "WHAT YOU HAVE ALREADY ASKED FOR"
    assert head not in P.actor_user(game, "lucy", action)  # never built
    game.asks, game.asks_turn = {"lucy": [SIGN]}, 4
    assert (
        "WHAT YOU HAVE ALREADY ASKED FOR, AND WHAT CAME OF IT (answered, refused, done or dropped points are "
        "settled):\n"
        "- sign the contract (first put at T2, put 3 more times) — refused: Kael said no at T4\n"
        "\nJUST NOW, Kael (the player):"
    ) in P.actor_user(game, "lucy", action)
    maine = P.actor_user(game, "maine", action)
    assert (
        f"{head}, AND WHAT CAME OF IT (answered, refused, done or dropped points are settled):\n(nothing yet)\n\nJUST NOW"
        in maine
    )
    assert "sign the contract" not in maine


def test_the_actor_rule_is_shown_on_an_ordinary_turn(game):
    assert game.arc_state == "active"
    user = P.actor_user(game, "lucy", PlayerAction(summary="orders a drink"))
    assert f"{P.ACTOR_NO_REPEAT}\n\nTHE MOMENT:" in user


def test_the_actor_sees_its_own_events_as_said(game):
    """TASK-115: an event the character acted in is marked as its own and said, for its own actor only; its backstory
    is not; the rule names the mark and covers what it stated, refused or offered."""
    game.ledger += [
        EventRecord(
            id="t7",
            turn=7,
            actor_ids=["lucy"],
            witness_ids=["lucy", "maine", "player"],
            description="Lucy states her price: forty crowns, paid tonight.",
        ),
        EventRecord(
            id="lucy.b9",
            actor_ids=["lucy"],
            witness_ids=["lucy"],
            source=EventSource.SEED,
            description="Lucy once sold a forged deed.",
        ),
    ]
    game.knowledge.setdefault("lucy", []).extend(["t7", "lucy.b9"])
    game.knowledge.setdefault("maine", []).append("t7")
    action = PlayerAction(summary="waits")
    lucy = P.actor_user(game, "lucy", action)
    assert f"- [t7] {P.OWN_MARK} Lucy states her price: forty crowns, paid tonight." in lucy
    assert "- [lucy.b9] Lucy once sold a forged deed." in lucy
    assert "- [t7] Lucy states her price" in P.actor_user(game, "maine", action)
    assert P.OWN_MARK in P.ACTOR_NO_REPEAT
    for said in ("stated", "refused", "offered", "terms", "one short line"):
        assert said in P.ACTOR_NO_REPEAT


# --- saves ----------------------------------------------------------------------------------------------------------


def test_an_old_save_without_the_list_loads(game):
    data = game.model_dump(exclude={"asks", "asks_turn", "asks_failed_turn"}) | {"version": "0.4.2"}
    old = load_game(data)
    assert old.asks == {} and old.asks_turn == -1 and old.asks_failed_turn == -1
    old.turn = 1
    assert asks.due(old)
