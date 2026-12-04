"""TASK-055: at scene close the record lane writes each witness's memories of the scene, checked in code; the leak
guard; reading the memories in the actor prompt; and the lane's log cut by undo, swipes and forks."""

import asyncio

from agentic_tavern import replay as R
from agentic_tavern.game import budget as B
from agentic_tavern.game import knowledge as K
from agentic_tavern.game import memory as M
from agentic_tavern.game import prompts as P
from agentic_tavern.game import record_lane, transcript
from agentic_tavern.game.context import TurnContext
from agentic_tavern.game.enums import EntityKind, EntryKind
from agentic_tavern.game.llm_schemas import (
    AcceptedEvent,
    ActorProposal,
    Adjudication,
    BeatCandidate,
    DirectorTurn,
    PlayerAction,
    SceneMemories,
    SceneMemory,
)
from agentic_tavern.game.state import Entity, EventRecord, LastAction, MemoryRecord
from agentic_tavern.game.turn import run_turn
from agentic_tavern.llm.models import Models
from agentic_tavern.models import PLAYER_ID
from agentic_tavern.settings import FactsSettings, MemorySettings, Paths, Settings
from tests.fakes import sheet
from tests.test_replay import PLANNER, WRITER, Scripted, saved

ON = MemorySettings(consolidation=True)
PROMISE = "Lucy promises Kael the shard by midnight"
WHISPER = "Lucy whispers to Kael that the vault code is 4471"


def _json(*xs) -> list[str]:
    return [x.model_dump_json() for x in xs]


def memories(*texts: str, sources: tuple[int, ...] = (1,)) -> SceneMemories:
    return SceneMemories(
        memories=[
            SceneMemory(text=t, importance=7, sources=list(sources), about=[2]) for t in texts
        ]
    )


def closing_turn(consolidate: list[str]) -> dict[str, list]:
    """One turn that closes the scene: Lucy's promise, seen by all present, and her whisper to Kael alone."""
    return {
        "interpreter": _json(
            PlayerAction(
                summary="Kael asks Lucy for a deal",
                speech="Deal?",
                observable_by_npcs="Kael: Deal?",
                addressed_character_ids=["lucy"],
                materiality="material",
            )
        ),
        "director": _json(DirectorTurn(candidates=[BeatCandidate(description="Lucy deals")])),
        "actor": _json(
            ActorProposal(intent="deal", speech_intent="a promise", mood="sly"),
            ActorProposal(intent="watch", mood="bored"),
        ),
        "adjudicator": _json(
            Adjudication(
                beat_sheet=sheet(),
                turn_summary="Lucy promises; the scene ends.",
                scene_closed=True,
                scene_summary="Lucy promised Kael the shard.",
                accepted_events=[
                    AcceptedEvent(
                        description=PROMISE,
                        actor_ids=["lucy"],
                        witness_ids=[PLAYER_ID, "lucy", "maine"],
                        public=True,
                    ),
                    AcceptedEvent(
                        description=WHISPER,
                        actor_ids=["lucy"],
                        witness_ids=[PLAYER_ID, "lucy"],
                        public=False,
                    ),
                ],
            )
        ),
        "consolidate": consolidate,
    }


def play_closing(game, tmp_path, consolidate: list[str], memory: MemorySettings = ON) -> Settings:
    settings = Settings(paths=Paths.under(tmp_path), planner=PLANNER, writer=WRITER, memory=memory)
    planner = Scripted(PLANNER, closing_turn(consolidate))
    writer = Scripted(WRITER, {"writer": ['Lucy smiles. "By midnight."']})
    ctx = TurnContext(Models(planner, writer), settings)
    transcript.add(game, EntryKind.NARRATION, text="the opening")
    game.force_director = True
    game.last_action = LastAction(text="Deal?")
    asyncio.run(run_turn(game, "Deal?", ctx))
    asyncio.run(record_lane.run_pending(game, ctx))  # as sessions run it after the turn
    return settings


def consolidate_steps(game):
    return [e.step for e in game.transcript if e.step and e.step.name.startswith("consolidate:")]


# --- the lane ------------------------------------------------------------------------------------------------


def test_a_closed_scene_gives_each_witness_memories_of_what_it_knows(game, tmp_path):
    play_closing(
        game,
        tmp_path,
        _json(
            memories("Lucy told Kael the vault code is 4471.", sources=(2,)),  # Lucy's: she said it
            memories("Lucy promised Kael the shard by midnight."),  # Maine's
        ),
    )
    assert game.record_due == []
    by = {m.character_id: m for m in game.memories}
    assert set(by) == {"lucy", "maine"}  # Kiwi was not there; the player has no memory log
    assert by["maine"].source_event_ids == ["T1.1"] and by["maine"].scene == 0
    assert by["maine"].about == [PLAYER_ID] and by["maine"].id == "M0.maine.1"
    assert by["lucy"].source_event_ids == ["T1.2"]
    maine_request = next(s for s in consolidate_steps(game) if s.name == "consolidate:maine")
    sent = " ".join(m["content"] for m in maine_request.calls[0].messages)
    assert PROMISE in sent and "4471" not in sent and "whispers" not in sent


def test_a_leak_is_shown_to_one_repair_and_dropped_if_it_stays(game, tmp_path):
    leak = "Maine knows the vault code is 4471."
    play_closing(
        game,
        tmp_path,
        _json(
            memories("Lucy keeps her word, mostly."),  # Lucy's: clean
            memories(leak, "Lucy promised Kael the shard by midnight."),  # Maine's first answer
            memories(
                leak, "Lucy promised Kael the shard by midnight."
            ),  # the repair keeps the leak
            memories(leak, "Lucy promised Kael the shard by midnight."),
        ),
    )
    maine = next(s for s in consolidate_steps(game) if s.name == "consolidate:maine")
    repair = maine.calls[1].messages[-1]["content"]
    assert "Memory 1: “4471” occurs only in events the character does not know (T1.2)" in repair
    assert [m.text for m in game.memories if m.character_id == "maine"] == [
        "Lucy promised Kael the shard by midnight."
    ]
    [dropped] = game.dropped_memories
    assert dropped.character_id == "maine" and dropped.text == leak
    assert any("4471" in r for r in dropped.reasons)
    assert maine.data["dropped"][0]["text"] == leak


def test_a_failed_call_leaves_the_raw_events(game, tmp_path):
    play_closing(game, tmp_path, ["not json", "still not", "no"] * 2)
    assert game.memories == [] and game.record_due == []
    assert {s.status for s in consolidate_steps(game)} == {"error"}


def test_off_queues_nothing_and_calls_nothing(game, tmp_path):
    play_closing(game, tmp_path, [], memory=MemorySettings())
    assert game.record_due == [] and game.memories == [] and consolidate_steps(game) == []


def test_a_game_with_its_lane_replays_identically(game, tmp_path):
    settings = play_closing(
        game,
        tmp_path,
        _json(
            memories("Lucy keeps her word, mostly."),
            memories("Maine knows the code is 4471.", "Lucy promised Kael the shard."),
            memories("Lucy promised Kael the shard by midnight."),
        ),
    )
    recorded, calls = saved(game, tmp_path)
    # from the state before the turn: the replay plays the turn and then the lane, as the session did
    result = asyncio.run(R.replay(recorded, calls, settings, start=story_start(recorded)))
    assert result.divergences == []
    assert [m.text for m in result.game.memories] == [m.text for m in recorded.memories]


def story_start(recorded):
    """The state ``recorded`` started its first turn from (its opening entries, nothing played)."""
    from agentic_tavern.game import story

    g = story.new_game(recorded.base, recorded.card_first_mes, game_id=recorded.game_id)
    g.created_at = recorded.created_at
    g.transcript = [e.model_copy(deep=True) for e in recorded.transcript if e.turn == 0]
    g.seq = recorded.transcript[len(g.transcript) - 1].seq
    return g


# --- the leak guard -------------------------------------------------------------------------------------------


def hidden_game(game):
    """Maine knows the promise; a private event Maine never heard holds a code, a name and a place."""
    game.entities.append(Entity(id="p9", kind=EntityKind.PLACE, name="the Saltmarsh Depot"))
    for i, (text, who) in enumerate(
        [
            (PROMISE, ["lucy", "maine", PLAYER_ID]),
            (
                "Lucy tells Kiwi the locker code is QX-7731 and that Ilse Varga waits at the Saltmarsh Depot",
                ["lucy", "kiwi"],
            ),
        ],
        1,
    ):
        game.ledger.append(
            EventRecord(
                id=f"T1.{i}",
                turn=1,
                actor_ids=["lucy"],
                witness_ids=who,
                description=text,
                public=i == 1,
            )
        )
        for cid in who:
            game.knowledge.setdefault(cid, []).append(f"T1.{i}")
    return game


def test_the_guard_refuses_a_private_code_a_name_never_heard_and_a_place_never_told(game):
    g = hidden_game(game)
    for planted in ("QX-7731", "Ilse Varga", "the Saltmarsh Depot", "Varga"):
        found = K.leaks(g, "maine", f"Maine thinks about {planted} and the shard.")
        assert found, planted
        assert all("T1.2" in f.reason for f in found)
    assert {
        f.span for f in K.leaks(g, "maine", "Lucy promised Kael the shard by midnight.")
    } == set()
    # Kiwi heard it: no leak for Kiwi
    assert K.leaks(g, "kiwi", "Ilse Varga waits at the Saltmarsh Depot; the code is QX-7731.") == []


def test_the_guard_passes_what_the_viewer_knows_or_its_card_says(game):
    g = hidden_game(game)
    # Maine's own record names Lucy; numbers in what Maine knows are its own
    assert K.leaks(g, "maine", "Lucy Kushinada said midnight.") == []
    assert K.leaks(g, "lucy", "QX-7731, Ilse Varga, the Saltmarsh Depot.") == []


def test_one_guard_checks_many_texts_as_the_function_does_with_one_tokenising_of_what_is_known(
    game, monkeypatch
):
    """TASK-081: an actor's held facts are checked with one guard; tokenising what the viewer knows for each line
    held the server's event loop for a minute a turn in a long game (EXP-105.F4)."""
    g = hidden_game(game)
    texts = [
        "Maine thinks about QX-7731 and the shard.",
        "Lucy promised Kael the shard by midnight.",
        "Ilse Varga waits at the Saltmarsh Depot.",
        "Nothing of note, and the Depot.",
        "",
        "Varga, Varga and QX-7731 again.",
    ]
    expected = {v: [K.leaks(g, v, t) for t in texts] for v in ("maine", "kiwi", "lucy")}
    assert any(expected["maine"])
    calls = []
    tokens = K.tokens
    monkeypatch.setattr(K, "tokens", lambda text: calls.append(text) or tokens(text))
    for viewer, found in expected.items():
        guard = K.Guard(g, viewer)
        assert [guard.leaks(t) for t in texts] == found, viewer
    assert len(calls) <= 3  # at most once a viewer, not once a text
    calls.clear()
    known = K.viewer_text(g, "maine")
    guard = K.Guard(g, "maine", known, tokens(known))
    assert [guard.leaks(t) for t in texts] == expected["maine"]
    assert calls == []  # the tokens given are used


def test_the_names_found_in_a_known_text_are_those_the_name_pattern_finds():
    """TASK-081: the names are looked for in a folded copy first; the result is the pattern's own."""
    # the dotted capital I, the long s and the Kelvin sign: re.IGNORECASE matches them with i, s and k
    text = (
        "Lucy Kushinada met the DEPOT-7 crew at the saltmarsh depot. İlse came; ſalt and Kelvin ran. "  # noqa: RUF001 - deliberate look-alikes
        "Maines, kaelish, Seo-yerim's book. Dürer's mill. naïve Zoë"
    )
    names = (
        "lucy kushinada", "lucy", "kushinada", "depot-7", "saltmarsh depot", "ilse", "salt", "kelvin",
        "maine", "kael", "seo-yerim", "dürer", "zoë", "naive", "crew at", "nobody here", "dep",
    )  # fmt: skip
    expected = {n for n in names if K.phrase(n).search(text)}
    assert {"lucy", "ilse", "salt", "kelvin", "seo-yerim", "dürer"} <= expected
    assert not {"maine", "kael", "naive", "dep"} & expected
    assert K._named_in(text, names) == expected


def test_names_numbers_and_codes_must_be_in_the_cited_events(game):
    g = hidden_game(game)
    req = M.Request(
        cid="maine",
        scene=0,
        events=[g.ledger[-2]],
        people=["maine", PLAYER_ID, "lucy"],
        system="",
        user="",
        known=K.viewer_text(g, "maine"),
        known_tokens=K.tokens(K.viewer_text(g, "maine")),
    )
    ok = SceneMemory(text="Lucy promised Kael the shard by midnight.", sources=[1])
    assert M.faults(g, req, ok) == []
    assert any(
        "“Paris”" in f
        for f in M.faults(g, req, SceneMemory(text="Lucy promised it in Paris.", sources=[1]))
    )
    assert M.faults(g, req, SceneMemory(text="Lucy promised.", sources=[]))[0].startswith(
        "it cites no event"
    )
    assert "not in the list" in M.faults(g, req, SceneMemory(text="Lucy promised.", sources=[3]))[0]


# --- reading ----------------------------------------------------------------------------------------------------


def two_scenes(game):
    """Scene 0 (two events Maine saw, both remembered) and scene 1 (the present, one event)."""
    for i, (scene, text) in enumerate(
        [
            (0, "Lucy pays Maine forty eddies"),
            (0, "Maine spits on the floor"),
            (1, "Kiwi comes in"),
        ],
        1,
    ):
        game.ledger.append(
            EventRecord(
                id=f"T{i}.1",
                turn=i,
                scene=scene,
                actor_ids=["lucy"],
                witness_ids=["maine", PLAYER_ID],
                description=text,
            )
        )
        game.knowledge.setdefault("maine", []).append(f"T{i}.1")
    game.scene_index = 1
    return game


def actor_prompt(game, *, consolidation: bool) -> str:
    return P.actor_user(
        game, "maine", PlayerAction(summary="Kael waits"), consolidation=consolidation
    )


def test_off_or_without_memories_the_actor_prompt_is_unchanged(game):
    g = two_scenes(game)
    before = P.actor_user(g, "maine", PlayerAction(summary="Kael waits"))
    assert actor_prompt(g, consolidation=False) == before
    assert actor_prompt(g, consolidation=True) == before  # no memories yet
    g.memories.append(
        MemoryRecord(id="M0.maine.1", character_id="maine", scene=0, turn=2, text="Lucy paid.")
    )
    assert actor_prompt(g, consolidation=False) == before


LONG = ", while the band plays on and the bar fills up with the evening crowd from the docks"


def four_long(game):
    """Scene 0: four long events Maine saw (T1.1 to T4.1); scene 1, the present: one (T5.1)."""
    texts = [
        "Lucy pays Maine forty eddies",
        "Maine spits on the floor",
        "Lucy laughs",
        "Maine pays",
    ]
    for i, (scene, text) in enumerate([*((0, t + LONG) for t in texts), (1, "Kiwi comes in")], 1):
        game.ledger.append(
            EventRecord(
                id=f"T{i}.1",
                turn=i,
                scene=scene,
                actor_ids=["lucy"],
                witness_ids=["maine", PLAYER_ID],
                description=text,
            )
        )
        game.knowledge.setdefault("maine", []).append(f"T{i}.1")
    game.scene_index = 1
    return game


def memory(n: int, text: str, importance: int, cid: str = "maine") -> MemoryRecord:
    return MemoryRecord(
        id=f"M0.{cid}.{n}", character_id=cid, scene=0, turn=4, text=text, importance=importance
    )


def test_memories_take_the_place_of_the_raw_events_of_their_scene_by_size(game):
    """TASK-082: the oldest events of a remembered scene give way until they cover the memories; a memory that does
    not fit is left out, the next that does goes in; the two sections are no longer than the events alone."""
    g = four_long(game)
    alone = P.memory_sections(g, "maine")
    g.memories += [
        memory(1, "Lucy paid me forty eddies.", 8),
        memory(2, "A long one. " * 40, 5),  # more than the four events: it cannot fit
        memory(3, "I spat.", 2),
        memory(4, "A third.", 1),
        memory(1, "Lucy's own.", 9, cid="lucy"),
    ]
    sections = P.memory_sections(g, "maine", consolidation=True)
    text = actor_prompt(g, consolidation=True)
    assert sections[0].render() == (
        "WHAT YOU REMEMBER OF EARLIER SCENES:\n- (scene 1) Lucy paid me forty eddies.\n"
        "- (scene 1) I spat.\n- (scene 1) A third.\n\n"
    )
    assert "A long one." not in text
    assert "Lucy's own." not in text
    assert "[T1.1]" not in text and "[T2.1]" not in text  # the two oldest cover the three memories
    assert "[T3.1] Lucy laughs" in text and "[T4.1] Maine pays" in text
    assert "[T5.1] Kiwi comes in" in text  # the present scene stays raw
    assert "(…2 older events you witnessed are not listed" in text
    assert sum(len(s.render()) for s in sections) <= len(alone[0].render())
    assert P.listed_raw(g, "maine", consolidation=True) == {"T3.1", "T4.1", "T5.1"}


def test_memories_with_no_room_leave_the_raw_events(game):
    """Two short events of a remembered scene cannot carry the section's head: the events stay, as with no memory."""
    g = two_scenes(game)
    g.memories.append(memory(1, "Lucy paid me forty eddies.", 8))
    assert actor_prompt(g, consolidation=True) == actor_prompt(g, consolidation=False)


def test_a_memory_is_cut_after_two_sentences_and_the_cut_recorded(game, tmp_path):
    """TASK-082: the consolidation prompt asks for one or two sentences; a longer memory keeps its first two."""
    assert M.capped("Lucy paid. Dr. Sato saw it. J. Pell left. Then more.") == (
        "Lucy paid. Dr. Sato saw it.",
        "J. Pell left. Then more.",
    )
    assert M.capped('He said "No." She said "Yes." Fin.') == (
        'He said "No." She said "Yes."',
        "Fin.",
    )
    assert M.capped("One long one; paid 4.50, no end") == ("One long one; paid 4.50, no end", "")
    long = f"{PROMISE}. She meant it. Kael doubted it."
    play_closing(game, tmp_path, _json(memories(long)) * 2)
    steps = [s for s in consolidate_steps(game) if s.data["memories"]]
    assert steps
    for s in steps:
        mid = s.data["memories"][0]["id"]
        assert s.data["memories"][0]["text"] == f"{PROMISE}. She meant it."
        assert s.data["cut"] == {mid: "Kael doubted it."}
    assert all(m.text == f"{PROMISE}. She meant it." for m in game.memories)


def test_the_held_block_takes_the_place_of_recalled_events_by_size_only_when_asked():
    """TASK-082, [facts] in_place_of_recalled (off by default): the oldest recalled events give way to the block and
    its rules in the system prompt."""
    assert not FactsSettings().in_place_of_recalled
    recalled = [
        EventRecord(id=f"T{i}.1", turn=i, scene=0, description="x" * (41 - len(str(i))))
        for i in range(1, 21)
    ]  # each line 50 characters with its line break
    room = 600
    left, gone = P.recalled_beside(recalled, room)
    assert len(gone) == -(-room // 50)
    assert gone == [e.id for e in recalled[: len(gone)]]
    assert left == recalled[len(gone) :]
    # TASK-086: the room is the block's most, taken before the block is chosen
    assert P.held_room(600) == 2400 + 2 + len(P.ACTOR_FACTS_RULES)


def test_the_events_the_block_did_not_need_come_back_newest_first_but_not_one_it_says():
    """TASK-086: after the block is chosen, the recalled events that gave way beyond its size and its rules come back,
    the newest first; an event a fact in the block came from stays out; the prompt is still no larger."""
    recalled = [
        EventRecord(id=f"T{i}.1", turn=i, scene=0, description="x" * (41 - len(str(i))))
        for i in range(1, 41)
    ]  # each line 50 characters with its line break
    block = B.Section("WHAT YOU HOLD:\n", ["- " + "y" * 60], "\n\n")
    need = len(block.render()) + len(P.ACTOR_FACTS_RULES)
    _, gone = P.recalled_beside(recalled, need + 230)  # room for the block and four events and more
    left, still = P.given_back(recalled, gone, block, shown_events={gone[-1]})
    freed = 50 * len(still)
    assert (
        need <= freed < need + 50 + 50
    )  # no larger; at most one event's room left over, and the one kept out
    assert gone[-1] in still  # the block says it: it stays out though it is the newest
    back = [i for i in gone if i not in still]
    assert back and back == gone[-1 - len(back) : -1]  # the newest of the rest
    assert [e.id for e in left] == [e.id for e in recalled if e.id not in still]  # in their order


def test_the_token_rules_take_possessives_spelled_words_and_compatibility_forms():
    """EXP-096: false refusals of the first run, each a word the events do have."""
    t = K.tokens("Friday's wages; the board spells W-A-T-E-R, then K, A, E, L; the O₂ reads 19")
    assert {"friday", "water", "kael", "o2", "19"} <= t
    assert "o2" in K.distinctive("The O₂ gauge")
    assert K.distinctive("She said, “Well, I'm here and I'd stay.”") == set()


def test_numbers_written_in_words_count_as_their_digits():
    """EXP-096 (Gemma): the event's 'ninety-four' is the memory's '94'."""
    t = K.tokens(
        "Ninety-four when we came aboard; forty-one, forty-five and forty-seven per cent; one day, four days"
    )
    assert {"94", "41", "45", "47", "1", "4"} <= t
    assert "92" not in t  # 'forty-five and forty-seven' is two numbers
    assert {"112", "2300", "19", "84"} <= K.tokens(
        "one hundred and twelve crew; two thousand three hundred; nineteen eighty-four"
    )


def test_a_name_may_come_from_what_the_character_knows_a_number_only_from_its_sources(game):
    g = hidden_game(game)
    g.ledger.append(
        EventRecord(
            id="T0.9",
            turn=0,
            actor_ids=["maine"],
            witness_ids=["maine"],
            description="Maine sails the Orison at 12 knots",
        )
    )
    g.knowledge["maine"].append("T0.9")
    req = M.build(g, "maine", 0)
    req.events = [g.ledger[-3]]  # the promise alone
    assert (
        M.faults(g, req, SceneMemory(text="Lucy promised it aboard the Orison.", sources=[1])) == []
    )
    [fault] = M.faults(g, req, SceneMemory(text="Lucy promised it at 12 knots.", sources=[1]))
    assert "“12” (a number or a code) is not in the events it cites" in fault
