"""TASK-110: a skip asked in the same remark as the scene's end is still a skip."""

import pytest

from agentic_tavern.game.time_labels import asks_skip


@pytest.mark.parametrize(
    "note",
    [
        "end the scene, skip to the night before release",
        "end the scene after this, then skip to the release day",
        "end the scene once he answers; skip to the night before release",
        "end the scene; skip to noon",
        "end the scene after her answer; skip to the next day",
        "end the scene here; skip to dawn if nothing else happens",
        "end the scene here; skip to what happens when the hour runs out",
        "skip three weeks ahead: the video shot, the release a month away",
        "skip ahead several hours: the first row is awake",
        "skip to Friday, the session finished",
        "end the chapter; skip to the fifteenth, the first recording day in the studio",
        "jump ahead to tomorrow",
        "fast-forward two days",
    ],
)
def test_a_skip_to_a_later_time_is_read(note):
    assert asks_skip(note)


@pytest.mark.parametrize(
    "note",
    [
        "skip to the count",
        "skip back to the inn",
        "skip the walk to the marsh edge",
        "skip to the end of the passage",
        "skip until Thistle has looked and reports",
        "skip ahead to the count: all two hundred and twelve",
        "skip ahead: the rest of forty-one to forty-eight woken and walked to the dock",
        "end the scene here; skip to inside the inn",
        "skip to the parking figure being read out; end the scene there",
        "end the scene here",
        "make Lucy less clingy",
        "don't skip ahead to tomorrow, I want this evening",
        "",
    ],
)
def test_a_skip_to_a_place_or_a_moment_and_other_remarks_are_not(note):
    assert not asks_skip(note)
