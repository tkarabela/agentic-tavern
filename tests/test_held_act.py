"""TASK-107: an act of a character's that a milestone waits on is given or refused when the player asks for it, the
arc's alarms name whose act it is, and the arc planner sees what it has carried over already."""

from agentic_tavern.game import prompts as P
from agentic_tavern.game.llm_schemas import PlayerAction
from agentic_tavern.game.stages.director import asked_for_act, director_reason
from agentic_tavern.game.state import Chapter
from agentic_tavern.models import DirectorArc, Milestone, MilestoneWeight

MAIN = MilestoneWeight.MAIN


def _arc(game, *milestones):
    game.arc.milestones = list(milestones)
    game.milestone_status = {m.id: "pending" for m in milestones}


def _stale(game, involved):
    _arc(
        game,
        Milestone(id="m1", title="She Names It", weight=MAIN, involved_character_ids=involved),
        Milestone(id="m2", title="The Answer", weight=MAIN),
    )
    game.force_director = False
    game.milestone_status["m1"] = "active"
    game.milestone_active_since = {"m1": 1}
    game.turn = 12
    game.scene_start_turn = 1
    game.last_director_turn = game.last_advance_turn = 8


def test_the_director_is_told_to_give_or_refuse_an_act_the_player_asks_for():
    assert "WHEN THE PLAYER ASKS FOR AN ACT, IT IS GIVEN OR REFUSED" in P.DIRECTOR_SYSTEM
    assert "Once a condition has been named in the story there is no other" in P.DIRECTOR_SYSTEM
    assert '"not yet" are never a condition' in P.DIRECTOR_SYSTEM


def test_the_climax_line_says_a_character_s_act_asked_for_is_not_the_finale_s(game):
    _stale(game, ["lucy"])
    assert "is staged by the finale" + P.CLIMAX_ASKED in P.pacing(game, 20)


def test_the_alarms_name_whose_act_the_milestone_waits_on(game):
    _stale(game, ["player", "lucy"])
    text = P.pacing(game, 20)
    assert "BEHIND ITS BUDGET" in text and P.BEHIND_ACT in text
    assert (
        "HAS BEEN IN VIEW FOR 11 TURNS: let this beat land it, or abandon it if the story has moved past it. "
        "If its condition is an act of Lucy Kushinada's own, direct that character in this beat to make it"
    ) in text
    assert (
        "never press it in the scene goal while the direction to that character holds it back"
        in text
    )


def test_a_milestone_of_the_player_alone_gets_no_name(game):
    _stale(game, ["player"])
    text = P.pacing(game, 20)
    assert "if the story has moved past it.\n" in text + "\n" and "is an act of" not in text


def test_two_characters_are_named_as_either(game):
    _stale(game, ["lucy", "maine"])
    names = P.characters(game)
    assert f"an act of {names['lucy'].name} or {names['maine'].name}'s own" in P.pacing(game, 20)


def _carried(game, *conditions_by_chapter, title="Step"):
    game.chapters = [
        Chapter(
            number=n,
            arc=DirectorArc(
                milestones=[Milestone(id=f"c{n}m1", title=title, completion_condition=c)]
            ),
        )
        for n, c in enumerate(conditions_by_chapter, 1)
    ]
    game.chapter = len(conditions_by_chapter) + 1


def test_a_milestone_planned_again_in_the_chapters_before_counts_as_carried(game):
    now = Milestone(id="c3m1", title="Step", completion_condition="Lucy names the price.")
    _carried(game, "Lucy names the price.", "Lucy names the price.")
    assert P.times_carried(game, now) == 2
    _carried(game, "Something else.", "Lucy names the price.", title="Other")
    assert P.times_carried(game, now) == 1  # only the run up to the chapter now ending
    _carried(game, "Lucy names the price.", "Something else.", title="Other")
    assert P.times_carried(game, now) == 0


def test_a_carried_title_counts_with_its_condition_reworded(game):
    now = Milestone(
        id="c3m1", title="The Price (carried from c2m1)", completion_condition="Reworded."
    )
    _carried(game, "Lucy names the price.", title="The Price")
    assert P.times_carried(game, now) == 1


def test_the_arc_planner_sees_what_was_carried_already(game):
    _arc(
        game,
        Milestone(id="c2m1", title="Step", completion_condition="Lucy names the price."),
        Milestone(id="c2m2", title="New", completion_condition="Maine opens the door."),
    )
    _carried(game, "Lucy names the price.")
    text = P.chapter_user(game)
    assert text.count('"carried_over_before"') == 1
    assert '"carried_over_before": 1' in text[text.index('"c2m1"') : text.index('"c2m2"')]
    assert "carried_over_before was carried over already" in P.ARC_PLANNER_SYSTEM
    assert "planned with that character ready to make it" in P.ARC_PLANNER_SYSTEM


def test_with_nothing_carried_the_arc_planner_s_list_is_as_before(game):
    _arc(game, Milestone(id="m1", title="Step", completion_condition="Lucy names the price."))
    assert '"carried_over_before"' not in P.chapter_user(game)


def test_the_actor_makes_an_act_its_direction_tells_it_to_make(game):
    text = P.actor_system(game, "lucy")
    assert P.ACTOR_ACT in text
    assert "who is listening, where you are and your own earlier" in text
    assert text.index("never invent names, details or terms.") < text.index(P.ACTOR_ACT)


def _quiet(game):
    """A beat in progress, the director called last turn: nothing else brings it in."""
    _arc(
        game,
        Milestone(
            id="m1", title="She Names It", weight=MAIN, involved_character_ids=["player", "lucy"]
        ),
        Milestone(id="m2", title="The Answer", weight=MAIN),
    )
    game.force_director = False
    game.turn = game.last_director_turn = game.last_advance_turn = game.beat_turn = 3


def test_pressing_a_character_for_an_act_brings_in_the_director(game):
    _quiet(game)
    assert director_reason(game, PlayerAction(summary="x")) == ""
    asked = PlayerAction(summary="x", asks_act_of_ids=["lucy"])
    assert "milestone m1 is open" in director_reason(game, asked)
    game.milestone_status["m1"] = "reached"
    assert director_reason(game, asked) == ""


def test_an_ask_of_someone_no_open_milestone_has_does_not(game):
    _quiet(game)
    assert asked_for_act(game, PlayerAction(summary="x", asks_act_of_ids=["player"])) == ""
    assert asked_for_act(game, PlayerAction(summary="x", asks_act_of_ids=["nobody"])) == ""


def test_the_interpreter_is_asked_whom_the_player_presses_for_an_act():
    assert "asks_act_of_ids" in PlayerAction.model_fields
    assert "goes in asks_act_of_ids" in P.INTERPRETER_SYSTEM


def test_the_arc_planner_keeps_an_act_the_climax_needs_as_a_milestone_of_its_own():
    assert "the act is a milestone of its own before the climax" in P.ARC_PLANNER_SYSTEM
