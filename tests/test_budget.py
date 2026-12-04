"""Token budgets (game/budget.py): ceilings on the sections that grow with a game, and the per-role budget that
trims a prompt's oldest parts, lowest priority first."""

from agentic_tavern.game import budget as B
from agentic_tavern.game import prompts as P
from agentic_tavern.game import writer as W
from agentic_tavern.game.enums import EventSource, ThreadStatus
from agentic_tavern.game.ids import PROFILE_ACTIVE_TURNS, profiled, register
from agentic_tavern.game.llm_schemas import PlayerAction
from agentic_tavern.game.state import Chapter, EventRecord, GameState, NPCRuntime
from agentic_tavern.llm.client import LLMClient
from agentic_tavern.models import CastRole, Thread
from agentic_tavern.settings import LLMConfig
from tests.fakes import sheet


def test_drop_oldest_keeps_the_newest_within_the_ceiling_in_chunks():
    items = ["x" * 39] * 10  # 10 tokens each, 11 with the line break
    assert B.drop_oldest(items, 1000) == 0
    assert B.drop_oldest(items, 55) == 5
    assert B.drop_oldest(items, 55, chunk=4) == 8
    assert B.drop_oldest(items, 0, keep=3) == 7


def test_fit_trims_the_lowest_priority_first_and_never_below_keep_or_pinned():
    def sections():
        return [
            B.Section("FIXED\n" + "f" * 400 + "\n"),
            B.Section(
                "A:\n",
                [f"a{i} " + "a" * 36 for i in range(10)],
                "\n",
                priority=2,
                keep=2,
            ),
            B.Section(
                "B:\n",
                [f"b{i} " + "b" * 36 for i in range(10)],
                "\n",
                priority=1,
                keep=1,
                pinned=[True] + [False] * 9,
                omitted=lambda n: f"(…{n} left out)",
            ),
        ]

    whole = B.fit(sections())
    assert B.fit(sections(), 100_000) == whole  # under budget: unchanged
    tight = B.fit(sections(), 250)
    assert B.tokens(tight) <= 250
    assert (
        "b0 " in tight and "b9 " in tight and "b1 " not in tight
    )  # B gives way first; its pinned b0 stays
    assert "(…" in tight and "a0 " in tight  # A untouched while B could give way
    smallest = B.fit(sections(), 1)
    assert "b0 " in smallest and "b9 " in smallest and "b8 " not in smallest  # pinned + keep 1
    assert "a8 " in smallest and "a9 " in smallest and "a7 " not in smallest  # keep 2
    assert smallest.startswith("FIXED")


def test_fit_can_drop_a_vanishing_section_whole():
    s = [B.Section("X:\n", ["x" * 400], "\n\n", priority=1, vanish=True), B.Section("END")]
    assert B.fit(s, 10) == "END"


def test_role_budget_comes_from_the_setting_or_the_context():
    client = LLMClient(LLMConfig(base_url="http://x/v1", api_key="k", model="m", context=32_000))
    assert B.role_budget(client, "actor", 0, max_tokens=16_000) == 32_000 - 16_000 - B.RETRY_RESERVE
    assert B.role_budget(client, "actor", 0, max_tokens=16_000, fixed="x" * 4000) == (
        32_000 - 16_000 - B.RETRY_RESERVE - 1000
    )
    assert B.role_budget(client, "actor", 8000, max_tokens=16_000) == 8000
    assert B.role_budget(client, "actor", -1, max_tokens=16_000) == 0
    unknown = LLMClient(LLMConfig(base_url="http://x/v1", api_key="k", model="m"))
    assert B.role_budget(unknown, "actor", 0, max_tokens=600) == 0


def test_chapter_history_keeps_the_newest_summaries_and_older_titles(game: GameState):
    game.chapters = [
        Chapter(number=i, title=f"T{i}", summary=f"chapter {i} " + "s" * 400) for i in range(1, 41)
    ]
    items = P.history_items(game)
    assert items[0].startswith(
        "Earlier chapters, by title: …; "
    )  # more than HISTORY_TITLES of them
    assert "(T1)" not in items[0] and "(T20)" in items[0]
    assert items[-1].startswith("Chapter 40 (T40)")
    assert sum(B.tokens(i) for i in items[1:]) <= P.HISTORY_CHAPTER_TOKENS
    game.chapters = game.chapters[:2]
    assert P.history_items(game)[0].startswith("Chapter 1 (T1)")  # under the ceiling: unchanged


def test_the_calls_made_every_turn_see_less_of_the_story_before_this_scene(game: GameState):
    """TASK-080: the director, adjudicator and writer see the newest chapter and this chapter's newest scene once the
    parts are over their smaller ceilings; the calls made once a chapter or for one person keep the larger ones."""
    game.chapters = [Chapter(number=i, title=f"T{i}", summary="s" * 1200) for i in range(1, 5)]
    game.scene_summaries = ["the first scene " + "x" * 1000, "the second scene " + "y" * 1000]
    turn = P.turn_history_items(game)
    assert turn == [
        "Earlier chapters, by title: 1 (T1); 2 (T2); 3 (T3)",
        f"Chapter 4 (T4): {'s' * 1200}",
        "(…1 earlier scenes of this chapter are not listed)",
        f"Scene 2: the second scene {'y' * 1000}",
    ]
    assert P.history_section(game).items == turn
    assert "Chapter 3 (T3): s" in P.scene_history(game) and "Scene 1: the first" in P.scene_history(
        game
    )
    director = P.director_user(game, PlayerAction(summary="waits"), "test")
    assert "Chapter 3 (T3): s" not in director and "Chapter 4 (T4): s" in director


def test_closed_threads_beyond_the_ceiling_are_left_out(game: GameState):
    game.threads = [Thread(id=f"t{i}", title=f"T{i}") for i in range(20)]
    for i in range(15):
        game.thread_status[f"t{i}"] = ThreadStatus.RESOLVED
    ids = [t["id"] for t in P.thread_list(game)]
    assert ids == [f"t{i}" for i in range(15 - P.CLOSED_THREADS, 20)]


def test_introduced_people_beyond_the_ceiling_keep_the_present_and_recent(game: GameState):
    for i in range(60):
        cid = register(game, f"Person Number{i}", "a long note about who they are " * 2)
        assert cid
        game.npc_state[cid].last_spoke_turn = i
    first = game.extras[0].id
    game.scene.present_character_ids.append(first)
    text = P.introduced_people(game)
    assert first in text and "Number59" in text and "Number30 " not in text
    assert text.endswith("refer to them by their full name)")
    assert B.tokens(text) <= P.INTRODUCED_TOKENS + 60  # the present one and the closing line on top


def test_long_silent_promoted_people_leave_the_profiles_at_a_chapter_start(game: GameState):
    cid = register(game, "Mr. Pike")
    assert cid
    game.extras[0].role = CastRole.SECONDARY
    game.npc_state[cid] = NPCRuntime(last_spoke_turn=10)
    game.turn = game.chapter_start_turn = 25
    assert cid in [c.id for c in profiled(game)]
    game.turn = game.chapter_start_turn = 10 + PROFILE_ACTIVE_TURNS + 1
    assert cid not in [c.id for c in profiled(game)]
    assert "Mr. Pike" not in W.writer_system(game)
    game.scene.present_character_ids.append(cid)  # back on stage: back in
    assert cid in [c.id for c in profiled(game)]


def _many_events(game: GameState, n: int) -> None:
    for i in range(n):
        rec = EventRecord(
            id=f"x{i}",
            turn=i,
            description=f"event {i} " + "e" * 160,
            witness_ids=["lucy", "player"],
            public=False,
            source=EventSource.GM,
        )
        game.ledger.append(rec)
        game.knowledge["lucy"].append(rec.id)


def test_actor_prompt_fits_its_budget_and_keeps_seed_events(game: GameState):
    _many_events(game, 80)
    action = PlayerAction(summary="x")
    whole = P.actor_user(game, "lucy", action)
    assert P.actor_user(game, "lucy", action, budget=100_000) == whole
    tight = P.actor_user(game, "lucy", action, budget=2000)
    assert B.tokens(tight) <= 2000 < B.tokens(whole)
    assert "Lucy stole the shard" in tight  # a seed event stays
    assert "event 79 " in tight and "event 10 " not in tight
    assert "older events you witnessed are not listed" in tight


def test_director_and_adjudicator_prompts_trim_history_and_private_events(game: GameState):
    _many_events(game, 30)
    game.chapters = [Chapter(number=i, title=f"T{i}", summary="s" * 400) for i in range(1, 4)]
    action = PlayerAction(summary="x")
    for build in (
        lambda b: P.director_user(game, action, "scene start", budget=b),
        lambda b: P.adjudicator_user(game, action, {}, budget=b),
    ):
        whole = build(0)
        tight = build(B.tokens(whole) - 300)
        assert B.tokens(tight) <= B.tokens(whole) - 300
        assert "event 29 " in tight and "event 15 " not in tight  # private events give way first
        assert "Chapter 3 (T3)" in tight


def test_writer_prompt_drops_the_oldest_story_lines_over_budget(game: GameState):
    # within the writer's ceiling on the story before this scene (TASK-080), so only the budget leaves lines out
    game.chapters = [Chapter(number=i, title=f"T{i}", summary="s" * 400) for i in range(1, 4)]
    whole = W.writer_messages(game, "I wait.", sheet())
    size = sum(B.tokens(m["content"]) for m in whole)
    assert W.writer_messages(game, "I wait.", sheet(), budget=size) == whole
    tight = W.writer_messages(game, "I wait.", sheet(), budget=size - 100)
    system = tight[0]["content"]
    assert "Chapter 1 (T1)" not in system and "Chapter 3 (T3)" in system
    assert "earlier lines of the story are left out" in system


def test_a_planner_prompt_on_32k_keeps_what_the_smaller_answer_cap_gives_back():
    """TASK-049.2: on 32k the planner reserves 8192 for its answer, not 16000."""
    client = LLMClient(LLMConfig(base_url="http://x/v1", api_key="k", model="m", context=32_768))
    cap = client.structured_max_tokens()
    assert cap == 8192
    assert B.role_budget(client, "director", 0, max_tokens=cap) == 32_768 - 8192 - B.RETRY_RESERVE
