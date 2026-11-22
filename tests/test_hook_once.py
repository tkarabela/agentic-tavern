"""TASK-031: a closing hook that says a moment again is not written as a second ending, and the hook follows the
beat's pressure (EXP-054.F3)."""

from agentic_tavern.game import prompts as P
from agentic_tavern.game import writer as W
from agentic_tavern.game.llm_schemas import BeatSheet, Moment


def _sheet(hook: str) -> BeatSheet:
    return BeatSheet(
        outcome="The speakers click on.",
        moments=[
            Moment(who="", does="The corridor cools.", says=""),
            Moment(
                who="",
                does="Answers over the open speakers.",
                says="Four cups, one chipped.",
                key_phrase="Four cups, dear. Four.",
            ),
        ],
        closing_hook=hook,
    )


def test_a_hook_that_repeats_a_moment_is_found():
    assert W.hook_restates(_sheet('"Four cups, dear. Four." The speakers click off.'))
    assert not W.hook_restates(_sheet("Abara holds the door open for you and waits."))
    assert not W.hook_restates(_sheet(""))


def test_the_writer_ends_once_on_a_restated_hook(game):
    note = W._note(_sheet('"Four cups, dear. Four." The speakers click off.'), game)
    assert "The beat ends on what the moments above already say" in note
    assert "write it once, then stop" in note and "a second time" in note
    assert "End on this" not in note


def test_a_new_hook_is_said_once(game):
    note = W._note(_sheet("Abara holds the door open for you and waits."), game)
    assert "End on this, said once, then stop" in note and "Abara holds the door open" in note


def test_the_hook_is_usually_empty_and_follows_the_pressure():
    rule = P.ADJUDICATOR_SYSTEM
    assert (
        "optional, and usually empty" in rule and "a hook would only say it a second time" in rule
    )
    assert "Never a moment's line or act said again" in rule
    assert "in the hook and in the last moment alike" in rule and "no order and no demand" in rule
