"""TASK-120: a person the player added is handed on. The next chapter's plan gives a waiting person a way in (checked,
one close's grace), the director is told who is due until a chosen beat plays it (checked after three calls passed
them over), and the player's asking brings in the director and shows the adjudicator where the person is."""

import asyncio

import pytest

from agentic_tavern import replay as R
from agentic_tavern.game import handoff as H
from agentic_tavern.game import prompts as P
from agentic_tavern.game import story
from agentic_tavern.game.context import TurnContext
from agentic_tavern.game.enums import ActionKind, ArcState, MilestoneStatus
from agentic_tavern.game.llm_schemas import (
    BeatCandidate,
    CastingCheck,
    ChapterOutcome,
    ChapterPlan,
    DirectorTurn,
    EntryChapterPlan,
    NarrationPlan,
    PlannedEntry,
    PlayerAction,
    chapter_output,
)
from agentic_tavern.game.record_lane import run_pending
from agentic_tavern.game.stages import promote
from agentic_tavern.game.stages.director import director_reason
from agentic_tavern.game.state import LastAction
from agentic_tavern.llm.client import schema_hint
from agentic_tavern.llm.models import Models
from agentic_tavern.models import DirectorArc, Milestone, SceneSnapshot
from tests.fakes import FakeLLM, models, sheet
from tests.test_commands import vera
from tests.test_replay import PLANNER, WRITER, Scripted, _json, play, saved

ACTION = PlayerAction(summary="Kael waits", observable_by_npcs="Kael waits.")


def add(game, **kw) -> str:
    return asyncio.run(
        promote.add_character(game, models(FakeLLM({"promote": [vera(**kw)]})), "Vera")
    )


def plan(*entries: PlannedEntry, ids: tuple[str, ...] = ("c2m1", "c2m2")) -> EntryChapterPlan:
    return EntryChapterPlan(
        title="Night market",
        previous_summary="Lucy left.",
        scene=SceneSnapshot(location="Bar"),
        arc=DirectorArc(
            premise="p2",
            central_question="Does Lucy pay?",
            milestones=[
                Milestone(id=i, title=f"Step {i}", completion_condition="done") for i in ids
            ],
        ),
        entries=list(entries),
    )


def entry(**kw) -> PlannedEntry:
    fields = {
        "character_id": "vera_lasko",
        "way_in": "a courier brings word from her stall",
        "milestone_id": "c2m2",
        "why_now": "Lucy's debt comes due",
    } | kw
    return PlannedEntry(**fields)


def chapter_two(game, *entries: PlannedEntry, ids: tuple[str, ...] = ("c2m1", "c2m2")) -> list[str]:
    """The close's plan applied, as ``continue_story`` applies it."""
    game.turn += 1
    return story.apply_chapter(game, plan(*entries, ids=ids))


@pytest.fixture
def waiting(game):
    game.turn = 3
    cid = add(game)
    assert cid == "vera_lasko"
    return game


# --- the plan's entry (TASK-120.1) ----------------------------------------------------------------------------------


def test_a_close_with_someone_waiting_asks_the_plan_for_their_way_in(waiting, game):
    user = P.chapter_user(game)
    assert (
        P.WAITING_HEAD in user
        and "- id=vera_lasko | Vera Lasko: added at turn 3, waiting 0 turns" in user
    )
    assert P.WAITING_RULE in user
    assert "entries" in schema_hint(chapter_output(dated=False, waiting=True))
    # nobody waiting: the close is as before
    game.scene.present_character_ids.append("vera_lasko")
    assert P.WAITING_HEAD not in P.chapter_user(game)
    assert chapter_output(dated=False, waiting=False) is ChapterPlan
    assert "entries" not in schema_hint(ChapterPlan)


def test_the_plan_gives_the_two_longest_waiting_a_way_in_or_holds_one_a_close(waiting, game):
    game.turn = 6
    asyncio.run(
        promote.add_character(game, models(FakeLLM({"promote": [vera(name="Ada Moss")]})), "Ada")
    )
    game.turn = 9
    asyncio.run(
        promote.add_character(game, models(FakeLLM({"promote": [vera(name="Bo Reyes")]})), "Bo")
    )
    assert H.to_plan(game) == ["vera_lasko", "ada_moss"]  # the longest waiting first; Bo can wait
    problems = H.plan_problems(game, plan())
    assert len(problems) == 2 and "Vera Lasko (vera_lasko) is waiting" in problems[0]
    ada = entry(character_id="Ada Moss", milestone_id="c2m1")  # a name resolves
    assert H.plan_problems(game, plan(entry(), ada)) == []
    assert (
        H.plan_problems(game, plan(entry(milestone_id="Step c2m1"), ada)) == []
    )  # a title is taken
    (bad,) = H.plan_problems(game, plan(entry(milestone_id="m9"), ada))
    assert "'m9', which is not one of the new arc's (c2m1, c2m2)" in bad
    (empty,) = H.plan_problems(game, plan(entry(way_in=" "), ada))
    assert "has no way_in" in empty
    held = entry(way_in="", milestone_id="", held="she is two days' ride off")
    assert H.plan_problems(game, plan(held, ada)) == []  # one close's grace
    game.npc_state[
        "vera_lasko"
    ].entry_held_chapter = game.chapter  # the plan that made this chapter held her
    (again,) = H.plan_problems(game, plan(held, ada))
    assert "held at the last close and is not held again" in again
    assert "held at the last close, so not held again" in P.waiting_section(game)


def test_the_close_keeps_each_entry_with_its_milestones_id(waiting, game):
    changes = chapter_two(
        game, entry(milestone_id="m1"), ids=("m1", "c2m2")
    )  # m1 is taken: renamed
    assert [m.id for m in game.arc.milestones] == ["c2m1", "c2m2"]
    (kept,) = game.planned_entries
    assert kept.character_id == "vera_lasko" and kept.milestone_id == "c2m1"
    assert "Vera Lasko comes in with c2m1" in changes
    # a hold is marked on the person, for the next close
    chapter_two(game, entry(held="away at sea"))
    assert game.npc_state["vera_lasko"].entry_held_chapter == game.chapter == 3
    assert H.planned(game, "vera_lasko") is None


# --- who is due (TASK-120.2) ----------------------------------------------------------------------------------------


def test_a_planned_entry_is_due_with_its_milestone(waiting, game):
    chapter_two(game, entry())
    assert H.due_ids(game) == []  # c2m1 comes first
    game.milestone_status["c2m2"] = MilestoneStatus.ACTIVE
    assert H.due_ids(game) == ["vera_lasko"]
    game.milestone_status["c2m2"] = MilestoneStatus.PENDING
    game.milestone_status["c2m1"] = MilestoneStatus.REACHED
    assert H.due_ids(game) == ["vera_lasko"]  # the current one
    game.npc_state["vera_lasko"].entry_played_turn = game.turn  # a chosen beat played it
    assert H.due_ids(game) == []
    assert "vera_lasko" in H.waiting_order(game)  # still waiting until on stage


def test_with_no_entry_a_person_is_due_after_fifteen_turns_in_the_chapter(waiting, game):
    game.turn = 3 + H.DUE_WAIT_TURNS  # 14 turns played since the add
    assert H.due_ids(game) == []  # not on the turn after the add, nor for a while
    game.turn += 1
    assert H.due_ids(game) == ["vera_lasko"]
    chapter_two(game, entry(held="away at sea"))  # held for the new chapter: not due in it
    game.turn += 30
    assert H.due_ids(game) == []
    chapter_two(game)  # a plan with no entry for her: fifteen turns from the chapter's start
    game.turn += H.DUE_WAIT_TURNS
    assert H.due_ids(game) == []
    game.turn += 1
    assert H.due_ids(game) == ["vera_lasko"]


def test_the_director_is_told_who_is_due_and_a_person_not_due_keeps_the_note(waiting, game):
    chapter_two(game, entry())
    before = P.director_user(game, ACTION, "r")
    assert P.NOT_YET_MET_NOTE in before and P.DUE_HEAD not in before
    game.milestone_status["c2m1"] = MilestoneStatus.REACHED
    due = P.director_user(game, ACTION, "r")
    assert P.DUE_HEAD in due and P.NOT_YET_MET_NOTE in due  # her record stays where it was
    assert (
        "- Vera Lasko (vera_lasko): the chapter's plan: a courier brings word from her stall (with or before "
        "c2m2 'Step c2m2'); why now: Lucy's debt comes due" in due
    )
    assert due.index(P.DUE_HEAD) > due.index(
        "SCENE:"
    )  # with the turn, not in the chapter's cached part
    assert "passed over" not in due
    game.npc_state["vera_lasko"].entry_passed = [game.turn] * H.DUE_PASSES
    assert "Vera Lasko has been passed over on 3 calls" in P.director_user(game, ACTION, "r")
    # with no entry, the waiting is said
    game.planned_entries = []
    game.turn += H.DUE_WAIT_TURNS + 1
    assert "waiting 15 turns, and the chapter's plan gives no way in" in P.director_user(
        game, ACTION, "r"
    )


def _turn(description: str, enter: tuple[str, ...] = ()) -> DirectorTurn:
    return DirectorTurn(
        candidates=[
            BeatCandidate(description="Lucy bargains"),
            BeatCandidate(description=description),
        ],
        chosen_index=1,
        enter_character_ids=list(enter),
    )


def test_the_director_check_after_three_passes_and_what_counts_as_played(waiting, game):
    chapter_two(game, entry(milestone_id="c2m1"))
    due = H.due_ids(game)
    assert due == ["vera_lasko"] and H.overdue(game, due) == []
    passed = _turn("Maine counts the take")
    for _ in range(H.DUE_PASSES):
        H.after_director(game, passed, due, deciding_then=False)
        game.turn += 1
    assert H.passes(game, "vera_lasko") == 3 and H.overdue(game, due) == ["vera_lasko"]
    (problem,) = H.director_problems(game, passed, ["vera_lasko"])
    assert "passed over on 3 calls" in problem
    assert H.director_problems(game, _turn("A courier brings word from Vera"), ["vera_lasko"]) == []
    assert (
        H.director_problems(game, _turn("Someone knocks", enter=("Vera Lasko",)), ["vera_lasko"])
        == []
    )
    # the player in the middle of a decision put to them: nothing is checked or counted
    game.arc_state, game.finale_staged = ArcState.FINALE, True
    assert H.deciding(game) and H.overdue(game, due) == []
    H.after_director(game, passed, due, deciding_then=True)
    assert H.passes(game, "vera_lasko") == 3
    game.arc_state, game.finale_staged = ArcState.ACTIVE, False
    H.after_director(game, _turn("Word from Vera Lasko reaches the bar"), due, deciding_then=False)
    assert game.npc_state["vera_lasko"].entry_played_turn == game.turn and H.due_ids(game) == []


def test_the_director_stage_checks_its_choice_once_a_person_is_overdue(waiting, game):
    chapter_two(game, entry(milestone_id="c2m1"))
    game.npc_state["vera_lasko"].entry_passed = [game.turn] * H.DUE_PASSES
    game.turn += 1
    seen: list[list[str]] = []

    class Checked(FakeLLM):
        async def structured(self, **kw):
            answer = await super().structured(**kw)
            if kw.get("stage") == "director":
                seen.append(list(kw["check"](answer)))
            return answer

    from agentic_tavern.game.stages import Turn
    from agentic_tavern.game.stages import director as D

    turn = Turn(text="I wait.", first=0, player_entry=game.transcript[-1], action=ACTION)
    game.force_director = True
    asyncio.run(D.run(game, models(Checked({"director": [_turn("Maine counts the take")]})), turn))
    assert len(seen) == 1 and "passed over on 3 calls" in seen[0][0]
    assert H.passes(game, "vera_lasko") == 4  # this call passed her over too


def test_the_adjudicator_stage_is_shown_where_the_person_asked_after_is(waiting, game):
    from agentic_tavern.game.llm_schemas import Adjudication
    from agentic_tavern.game.stages import Turn
    from agentic_tavern.game.stages import adjudicator as A

    planner = FakeLLM({"adjudicator": [Adjudication(beat_sheet=sheet())]})
    turn = Turn(
        text="Where is Vera these days?", first=0, player_entry=game.transcript[-1], action=ACTION
    )
    asyncio.run(A.run(game, models(planner), turn))
    (call,) = [
        c for e in game.transcript if e.step for c in e.step.calls if c.stage == "adjudicator"
    ]
    assert "at her stall in the night market" in call.messages[0]["content"]


# --- the player's asking (TASK-120.3) -------------------------------------------------------------------------------


def test_the_players_ask_brings_in_the_director_and_shows_the_adjudicator_where_they_are(
    waiting, game
):
    quiet = PlayerAction(summary="x")
    game.force_director, game.last_director_turn = False, game.turn
    assert director_reason(game, quiet, 0, "I order a drink.") == ""
    reason = director_reason(game, quiet, 0, "Has anyone seen Vera lately?")
    assert reason.startswith("the player asks after Vera Lasko, not in the story yet")
    game.force_director = True
    assert director_reason(game, quiet, 0, "Where's Lasko?").startswith(
        "scene start; the player asks after"
    )
    plain = P.adjudicator_user(game, ACTION, {})
    asked = P.adjudicator_user(game, ACTION, {}, asked=H.asked_after(game, "Where is Vera?"))
    assert "at her stall in the night market" not in plain
    assert (
        "The player asks after them; where they are now" in asked
        and "at her stall in the night market" in asked
    )
    assert "SECRET-sold-the-player-out-once" not in asked and "retire rich" not in asked
    game.scene.present_character_ids.append("vera_lasko")  # once on stage, nobody is asked after
    assert H.asked_after(game, "Where is Vera?") == []


# --- the replay -----------------------------------------------------------------------------------------------------


def test_a_game_with_an_entry_planned_and_played_replays_identically(game, tmp_path):
    settings = play(game, tmp_path)  # the opening and one turn, against scripted endpoints
    no_entry = plan()
    with_entry = plan(entry(milestone_id="c2m1"))
    planner = Scripted(
        PLANNER,
        {
            "promote": _json(vera(), CastingCheck()),
            "outcome": _json(ChapterOutcome(outcome="Kael pressed Lucy for the shard.")),
            "arc_planner": _json(no_entry, with_entry),  # sent back once: Vera has no way in
            "chapter_opening": _json(NarrationPlan(beat_sheet=sheet())),
        },
    )
    writer = Scripted(WRITER, {"writer": ['Lucy wipes the bar. "Quiet night."']})
    ctx = TurnContext(Models(planner, writer), settings)
    cid = asyncio.run(promote.add_character(game, ctx, "Vera"))
    asyncio.run(run_pending(game, ctx))
    game.last_action = LastAction(kind=ActionKind.CLOSE)
    asyncio.run(story.close_chapter(game, ctx))
    asyncio.run(run_pending(game, ctx))
    game.last_action = LastAction(kind=ActionKind.CHAPTER, choice="continue")
    asyncio.run(story.continue_story(game, ctx))
    asyncio.run(run_pending(game, ctx))
    assert [e.milestone_id for e in game.planned_entries] == ["c2m1"] and H.due_ids(game) == [cid]
    asked = [
        c for e in game.transcript if e.step for c in e.step.calls if c.label == "plan next chapter"
    ]
    assert (
        len(asked) == 2 and '"entries"' in asked[0].messages[0]["content"]
    )  # the schema asks for them

    recorded, calls = saved(game, tmp_path)
    acts = R.actions(recorded)
    assert [a.kind for a in acts][-3:] == ["add_character", "close", "continue"]
    result = asyncio.run(R.replay(recorded, calls, settings))
    assert result.divergences == []
    assert R.differences(R.normalized(recorded, calls), R.normalized(result.game)) == []
    assert result.game.planned_entries == game.planned_entries


def test_an_entry_names_a_milestone_by_the_id_the_close_will_give_it(waiting, game):
    """Rung 2: Gemma leaves the plan's milestone ids empty and writes the entry's as 'c2m2', the id the close gives."""
    bare = plan(entry(milestone_id="c2m2"), ids=("", ""))
    assert H.plan_problems(game, bare) == []
    (bad,) = H.plan_problems(game, plan(entry(milestone_id="c2s1"), ids=("", "")))
    assert "not one of the new arc's (c2m1, c2m2)" in bad
    game.turn += 1
    story.apply_chapter(game, bare)
    assert [m.id for m in game.arc.milestones] == ["c2m1", "c2m2"]
    assert game.planned_entries[0].milestone_id == "c2m2"


# --- the scene of the add (TASK-120.4) ------------------------------------------------------------------------------


def test_a_person_added_in_this_scene_is_out_of_the_planners_sight_until_it_ends(waiting, game):
    """The add (T3) falls in the scene that began at T0: the director and every scene view leave her out."""
    assert H.quiet_ids(game) == {"vera_lasko"}
    game.turn = 4
    director = P.director_user(game, ACTION, "r")
    assert "PEOPLE THE PLAYER ADDED" not in director and "Vera Lasko" not in director
    assert "Vera Lasko" not in P.introduced_people(game)
    assert "Vera Lasko" not in P.interpreter_user(game, "I order a drink.")
    # the player asks after her: she is shown, with where she is
    assert "Vera Lasko" in P.interpreter_user(game, "Where's Vera tonight?")
    asked = P.director_user(game, ACTION, "r", asked=["vera_lasko"])
    assert "PEOPLE THE PLAYER ADDED" in asked and "at her stall" in asked
    # at a close the next chapter's plan sees her
    game.arc_state = ArcState.AWAITING_CHOICE
    assert H.quiet_ids(game) == set()
    assert "id=vera_lasko | Vera Lasko — " in P.chapter_user(game)
    # the next scene
    game.arc_state, game.scene_start_turn, game.turn = ArcState.ACTIVE, 5, 6
    assert H.quiet_ids(game) == set()
    assert "PEOPLE THE PLAYER ADDED" in P.director_user(game, ACTION, "r")


def test_a_person_due_is_never_quiet(waiting, game):
    game.turn = 3 + H.DUE_WAIT_TURNS + 1  # one long scene: 15 turns played since the add
    assert H.due_ids(game) == ["vera_lasko"]
    assert H.quiet_ids(game) == set()
    assert P.DUE_HEAD in P.director_user(game, ACTION, "r")


def test_the_director_stage_shows_the_person_the_player_asks_after(waiting, game):
    from agentic_tavern.game.stages import Turn
    from agentic_tavern.game.stages import director as D

    game.turn, game.force_director = 4, True
    planner = FakeLLM({"director": [_turn("Lucy pours a drink")]})
    turn = Turn(
        text="Is Vera still at the market?",
        first=0,
        player_entry=game.transcript[-1],
        action=ACTION,
    )
    asyncio.run(D.run(game, models(planner), turn))
    (call,) = [c for e in game.transcript if e.step for c in e.step.calls if c.stage == "director"]
    assert (
        "at her stall in the night market" in call.messages[0]["content"]
    )  # her record, not only the reason
