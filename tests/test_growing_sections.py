"""TASK-065: the fixed prompt sections that grow with the game keep their newest or relevant part, so a long game's
prompts stay bounded: the times set, what introduced people know, the director's profiles and NPC state, the threads
(and the open ones shelved beyond a cap), the continuity check's secrets and the director's asks lists."""

import pytest

from agentic_tavern.game import prompts as P
from agentic_tavern.game import scene_clock as SC
from agentic_tavern.game import threads as TH
from agentic_tavern.game.enums import EventSource, ThreadStatus
from agentic_tavern.game.ids import register
from agentic_tavern.game.llm_schemas import (
    Adjudication,
    BeatSheet,
    Moment,
    PlayerAction,
    SceneUpdate,
    ThreadUpdate,
    TimeSet,
)
from agentic_tavern.game.stages.commit import commit
from agentic_tavern.game.state import AskItem, EventRecord, GameState, NPCRuntime
from agentic_tavern.game.world import add_threads
from agentic_tavern.models import CastRole, CharacterRecord, Thread


def play(game: GameState, res: Adjudication | None = None) -> None:
    game.turn += 1
    commit(
        game,
        {},
        res or Adjudication(scene_update=SceneUpdate(elapsed="moments")),
        PlayerAction(summary="talks"),
    )


def person(game: GameState, name: str, *, promoted: bool = False, spoke: int = -1) -> str:
    cid = register(game, name, f"{name}, a regular")
    assert cid is not None
    if promoted:
        next(c for c in game.extras if c.id == cid).role = CastRole.SECONDARY
    game.npc_state[cid] = NPCRuntime(last_spoke_turn=spoke)
    return cid


# --- 1. TIMES SET ---------------------------------------------------------------------------------------------------


def test_the_planners_see_the_past_due_and_the_nearest_times_ahead(game):
    game.scene.time = "9:00 AM"
    SC.start(game)
    res = Adjudication(scene_update=SceneUpdate(elapsed="moments"))
    res.times_set = [TimeSet(what=f"meeting {h}", at=f"{h}:00 PM") for h in range(11, 0, -1)]
    res.times_set.append(TimeSet(what="the bell rang", at="8:55 AM"))
    play(game, res)
    text = SC.planner_lines(game)
    listed = [line for line in text.splitlines() if line.startswith("- [")]
    assert len(listed) == SC.TIMES_SHOWN
    assert "the bell rang" in text  # past due, shown first
    assert "meeting 1:" in text and "meeting 7:" in text and "meeting 8:" not in text
    assert (
        "…4 more times set later: [a4], [a3], [a2], [a1]" in text
    )  # 8, 9, 10, 11 PM, soonest first
    assert len(SC.open_appointments(SC.of(game))) == 12  # none forgotten: their ids still end them
    assert SC.problems(game, Adjudication(times_done=["a1"]), None) == []


def test_a_past_due_time_leaves_after_ten_turns(game):
    game.scene.time = "9:00 AM"
    SC.start(game)
    res = Adjudication(scene_update=SceneUpdate(elapsed="moments"))
    res.times_set = [TimeSet(what="the call", at="9:00 AM")]
    play(game, res)
    a = SC.of(game).appointments[0]
    assert a.due_turn == game.turn
    for _ in range(SC.PAST_DUE_TURNS - 1):
        play(game)
    assert a.done_turn < 0 and "the call" in SC.planner_lines(
        game
    )  # moments: well within SHOWN_FOR
    play(game)
    assert a.done_turn == game.turn and "TIMES SET: none" in SC.planner_lines(game)


# --- 2. WHAT INTRODUCED PEOPLE KNOW ----------------------------------------------------------------------------------


def knows(game: GameState, cid: str, n: int, *, source: EventSource = EventSource.GM) -> list[str]:
    ids = []
    for i in range(n):
        e = EventRecord(
            id=f"{cid}-{source}-{i}", turn=i + 1, description=f"{cid} saw thing {i}", source=source
        )
        game.ledger.append(e)
        game.knowledge.setdefault(cid, []).append(e.id)
        ids.append(e.id)
    return ids


def test_a_voiced_person_keeps_their_reveals_and_their_newest_events(game):
    cid = person(game, "Mrs Pell", spoke=1)
    game.scene.present_character_ids.append(cid)
    revealed = knows(game, cid, 1, source=EventSource.REVEAL)
    seen = knows(game, cid, 16)
    text = P.introduced_memory(game)
    assert revealed[0] in text
    assert all(f"[{e}]" in text for e in seen[-P.INTRODUCED_ITEMS :])
    assert not any(f"[{e}]" in text for e in seen[: -P.INTRODUCED_ITEMS])
    assert "(…6 older events they remember only vaguely)" in text


def test_only_the_three_most_recently_active_voiced_people_are_listed(game):
    ids = [person(game, f"Clerk {n}") for n in ("Ada", "Bea", "Cy", "Dot")]
    for i, cid in enumerate(ids):
        game.npc_state[cid].last_spoke_turn = i + 1
        game.scene.present_character_ids.append(cid)
        knows(game, cid, 1)
    text = P.introduced_memory(game)
    assert all(f"({cid}):" in text for cid in ids[1:])
    assert f"({ids[0]}):" not in text
    assert f"also present (what they know is not listed): Clerk Ada ({ids[0]})" in text


# --- 3. NPC PROFILES, NPC STATE NOW ----------------------------------------------------------------------------------


def test_the_director_profiles_the_promoted_people_of_this_scene_and_the_four_latest_before(game):
    game.turn = 60
    game.scene_start_turn = 50
    here = person(game, "Here Now", promoted=True, spoke=10)
    game.scene.present_character_ids.append(here)
    acted = person(game, "Spoke Just Now", promoted=True, spoke=55)
    before = [
        person(game, f"Earlier {n}", promoted=True, spoke=t)
        for n, t in zip("ABCDE", (49, 48, 47, 46, 45), strict=True)
    ]
    gone = person(game, "Long Gone", promoted=True, spoke=20)
    game.chapter_start_turn = 0  # all are in play (``ids.profiled``)
    full, brief = P.director_profiles(game)
    full_ids = {c.id for c in full}
    assert {"lucy", "maine", "kiwi", here, acted, *before[:4]} == full_ids
    assert [c.id for c in brief] == [before[4], gone]
    text = P.director_user(game, PlayerAction(summary="talks"), "test")
    assert f"- {gone} | Long Gone: Long Gone, a regular" in text
    assert "OTHER PEOPLE IN PLAY" in text


def test_npc_state_now_leaves_out_entries_with_no_mood_and_no_intent(game):
    game.npc_state["maine"] = NPCRuntime(mood="", current_intent="")
    game.npc_state["lucy"] = NPCRuntime(mood="wary", current_intent="")
    text = P.director_user(game, PlayerAction(summary="talks"), "test")
    now = text[text.index("NPC STATE NOW") :]
    assert '"lucy"' in now[:200] and '"maine"' not in now[: now.index("CURRENT SCENE GOAL")]


# --- 4. THREADS ------------------------------------------------------------------------------------------------------


def threads(game: GameState, n: int) -> list[str]:
    return add_threads(
        game, [Thread(id=f"x{i}", title=f"Matter of the {w}") for i, w in enumerate(WORDS[:n])], "x"
    )


WORDS = [
    "lantern", "harbour", "violin", "orchard", "glacier", "falcon", "ledger", "copper", "mirror", "cellar",
    "compass", "saddle", "furnace", "thimble", "anchor", "quarry",
]  # fmt: skip


def test_the_director_sees_the_threads_moved_lately_in_full_and_the_rest_by_one_line(game):
    ids = threads(game, 12)
    game.turn = 40
    TH.moved(game, ids[:3])  # three moved at turn 40; t1, t2 and the rest at 0
    full, quiet, _ = P.director_threads(game)
    shown = [t["id"] for t in full]
    assert set(ids[:3]) <= set(shown) and len(shown) == TH.FULL_THREADS
    assert len(quiet) == 14 - TH.FULL_THREADS  # the card's two threads and the twelve
    assert quiet[-1] == f"- [{ids[-1]}] Matter of the {WORDS[11]} (last moved at turn 0)"


def test_the_director_sees_the_closed_threads_by_one_line(game):
    """TASK-080: a resolved or dropped thread's stakes are settled: the director sees its id, title and status."""
    ids = threads(game, 3)
    game.thread_status[ids[0]] = ThreadStatus.RESOLVED
    game.thread_status[ids[1]] = ThreadStatus.DROPPED
    full, _, closed = P.director_threads(game)
    assert {t["id"] for t in full}.isdisjoint(ids[:2])
    assert closed == [
        f"- [{ids[0]}] Matter of the {WORDS[0]} (resolved)",
        f"- [{ids[1]}] Matter of the {WORDS[1]} (dropped)",
    ]
    text = P.director_user(game, PlayerAction(summary="talks"), "test")
    assert f"THREADS RESOLVED OR DROPPED (the latest):\n{closed[0]}\n{closed[1]}\n" in text


def test_beyond_the_cap_the_stalest_open_threads_are_shelved_and_listed_nowhere(game):
    ids = threads(game, 14)  # 16 open with the card's t1 and t2
    game.turn = 29
    play(game)
    assert game.shelved_threads == ["t1", "t2", *ids[:2]]  # untouched 30 turns, the earliest first
    assert len(TH.open_ids(game)) == TH.OPEN_CAP
    assert not any(t["id"] in game.shelved_threads for t in P.thread_list(game))
    assert game.thread_status[ids[0]] == ThreadStatus.OPEN  # stored with its status


def test_a_shelved_thread_is_open_again_when_the_turn_names_it_or_an_answer_moves_it(game):
    ids = threads(game, 14)
    game.turn = 29
    play(game)
    assert ids[0] in game.shelved_threads
    game.turn += 1
    assert TH.reopen_named(game, f"I light the {WORDS[0]}s again") == [ids[0]]
    res = Adjudication(scene_update=SceneUpdate(elapsed="moments"))
    res.thread_updates = [ThreadUpdate(thread_id=ids[1], status=ThreadStatus.ADVANCED)]
    commit(game, {}, res, PlayerAction(summary="talks"))
    assert ids[0] not in game.shelved_threads and ids[1] not in game.shelved_threads
    assert TH.last_moved(game, ids[0]) == TH.last_moved(game, ids[1]) == game.turn


def test_a_word_many_titles_share_names_none_of_them(game):
    add_threads(
        game,
        [Thread(title="The red letter"), Thread(title="The blue letter"), Thread(title="A letter")],
        "y",
    )
    game.shelved_threads = [t.id for t in game.threads]
    assert TH.named(game, "a letter came") == []
    assert TH.named(game, "the red one") == []  # 'red' is under four letters


def test_a_save_from_before_counts_its_threads_as_moved_when_read(game):
    game.thread_moved = {}
    game.turn = 50
    TH.note_unknown(game)
    assert TH.last_moved(game, "t1") == 50 and TH.shelve(game) == []


# --- 5. CHARACTER SECRETS --------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("present", "sheet", "shown"),
    [
        (["lucy", "player"], BeatSheet(), True),
        (["player"], BeatSheet(moments=[Moment(who="lucy", does="calls")]), True),
        (["player"], BeatSheet(outcome="Kael thinks of Lucy and the shard"), True),
        (["player"], BeatSheet(outcome="the bar empties"), False),
    ],
)
def test_the_continuity_check_sees_the_secrets_of_those_in_the_beat(game, present, sheet, shown):
    game.scene.present_character_ids = present
    text = P.continuity_user(game, "prose", sheet, "", [], "")
    assert ("SECRET-works-for-arasaka" in text) is shown


# --- 6. the asks lists -----------------------------------------------------------------------------------------------


def test_the_director_sees_the_whole_list_of_those_about_and_the_open_items_of_the_rest(game):
    away = CharacterRecord(id="vex", name="Vex", source_card_id="c", role=CastRole.SECONDARY)
    game.extras.append(away)
    settled = AskItem(what="SETTLED", first_turn=1, status="answered", outcome="given")
    for cid in ("lucy", "vex", "kiwi"):
        game.asks[cid] = [settled, AskItem(what=f"OPEN-{cid}", first_turn=2)]
    game.turn = 20
    game.ledger.append(EventRecord(id="ev", turn=18, actor_ids=["kiwi"], description="Kiwi calls"))
    note = P.asks_note(game)
    assert (
        note.count("SETTLED") == 2
    )  # lucy is present, kiwi acted at turn 18; vex shows only the open item
    assert "OPEN-vex" in note


def test_the_others_open_items_are_capped_at_the_newest(game):
    away = CharacterRecord(id="vex", name="Vex", source_card_id="c", role=CastRole.SECONDARY)
    game.extras.append(away)
    game.asks["vex"] = [
        AskItem(what=f"VEX-{i}", first_turn=i) for i in range(P.ASKS_AWAY_ITEMS + 5)
    ]
    game.turn = 40
    note = P.asks_note(game)
    assert note.count("VEX-") == P.ASKS_AWAY_ITEMS
    assert "VEX-0 " not in note and f"VEX-{P.ASKS_AWAY_ITEMS + 4} " in note
    assert "(…5 older open items" in note


def test_the_bounded_sections_stop_growing(game):
    """Bounded by construction (TASK-065's acceptance, decision 3): past their caps the sections do not grow."""
    game.scene.time = "9:00 AM"
    SC.start(game)
    res = Adjudication(scene_update=SceneUpdate(elapsed="moments"))
    res.times_set = [TimeSet(what=f"meeting {i}", at=f"in {i + 1} hours") for i in range(40)]
    play(game, res)
    lines = SC.planner_lines(game).splitlines()
    assert (
        sum(line.startswith("- ") for line in lines) == SC.TIMES_SHOWN + 1
    )  # and the one line for the rest
    threads(game, 16)
    game.turn = 100
    play(game)
    assert len(TH.open_ids(game)) == TH.OPEN_CAP
