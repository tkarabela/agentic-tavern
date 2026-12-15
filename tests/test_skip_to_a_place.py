"""TASK-113: a skip to a place or a moment is the player's skip, lands where they asked, and is not answered by a time
set days off that their words do not name."""

import pytest

from agentic_tavern.game import prompts as P
from agentic_tavern.game import scene_clock as SC
from agentic_tavern.game import time_labels as T
from agentic_tavern.game.enums import OOCRequest
from agentic_tavern.game.llm_schemas import Adjudication, PlayerAction, SceneUpdate, TimeSet
from agentic_tavern.game.stages.interpreter import refile_skip
from agentic_tavern.game.state import Appointment, GameState

H = 60


@pytest.mark.parametrize(
    "note",
    [  # EXP-123's 23 skips filed as a steer or the scene's end, and earlier games' wordings
        "skip to the ring, caps ready to set",
        "((skip along the track to the mill))",
        "((skip to standing before the Court's chair))",
        "((skip to the Court's ruling))",
        "((skip along the prints to wherever they lead))",
        "skip along the trail until we find where it ends",
        "((skip to the loading stone))",
        "((skip to arriving at the nearest household))",
        "skip to the stone; I'll examine it for a surveyor's mark or benchmark",
        "((skip until I find a house, camp, or marker on the rut))",
        "((end the scene here; skip to the start of the Haeundae rehearsal))",
        "((skip ahead to the end of rehearsal, once the drift is fixed))",
        "((skip to the doctor giving her verdict))",
        "after she answers, end the scene and skip to Haeundae",
        "end the scene; skip to the care home",
        "skip to the docking ring airlock, where Abara waits",
        "skip to Deck 4, at the panel Marguerite named",
        "((skip to the result of the throw))",
        "skip back to the inn",
        "((skip back along the road to the mill yard))",
        "((skip the walk to the marsh edge))",
        "skip the drive; arrive at the Haeundae care home",
        "skip ahead: the rest of forty-one to forty-eight woken and walked to the dock",
        "skip through the fan-sign to the end, when the queue has gone",
        "((skip past the hut to the road beyond))",
        "jump to the ruling",
        "end the scene, skip to the night before release",  # a later time: TASK-110's, read here too
    ],
)
def test_a_skip_to_a_place_or_a_moment_is_read(note):
    assert T.asks_skip_to(note)


@pytest.mark.parametrize(
    "note",
    [
        "skip the small talk",
        "skip the vines",
        "don't skip to the end, I want to see the whole hearing",
        "end the scene here",
        "slow down a little, I want a quiet moment with Leo before we go up",
        "let the hatch open and the boy wake in this turn",
        "make Lucy less clingy",
        "",
    ],
)
def test_a_skip_that_goes_nowhere_and_other_remarks_are_not(note):
    assert not T.asks_skip_to(note)


@pytest.mark.parametrize(
    ("note", "named"),
    [
        ("skip to the loading stone", False),
        ("skip to arriving at the Haeundae care home", False),
        ("skip to the doctor giving her verdict", False),
        ("skip to the next morning", True),
        ("skip to noon", True),
        ("skip two days", True),
        ("skip to the release day", True),
        ("Let us get to the dorm now, before the 8pm ward call", True),
        ("skip to Friday, the session finished", True),
    ],
)
def test_a_remark_names_a_time_or_none(note, named):
    assert T.names_time(note) is named


@pytest.mark.parametrize("filed", [OOCRequest.STEER, OOCRequest.END_SCENE])
def test_a_skip_to_a_place_filed_as_a_steer_or_the_scenes_end_is_filed_as_the_skip(filed):
    action = PlayerAction(summary="x", ooc_request=filed, ooc_note="((skip to the loading stone))")
    assert refile_skip(action) == str(filed) and action.ooc_request == OOCRequest.SKIP_TIME
    action = PlayerAction(summary="x", ooc_request=filed, ooc_note="skip the small talk")
    assert refile_skip(action) == "" and action.ooc_request == filed
    action = PlayerAction(
        summary="x", ooc_request=OOCRequest.END_CHAPTER, ooc_note="end the chapter; skip to the inn"
    )
    assert refile_skip(action) == "" and action.ooc_request == OOCRequest.END_CHAPTER


def test_a_skip_that_names_no_time_gets_the_note_for_a_place():
    to_place = PlayerAction(summary="x", ooc_request="skip_time", ooc_note="skip to the care home")
    to_time = PlayerAction(
        summary="x", ooc_request="skip_time", ooc_note="skip to the next morning"
    )
    assert P.ooc_adjudicator_note(to_place) == P.SKIP_TO_ADJUDICATOR
    assert P.ooc_adjudicator_note(to_time) == P.OOC_ADJUDICATOR[OOCRequest.SKIP_TIME]
    steer = PlayerAction(summary="x", ooc_request="steer", ooc_note="make Lucy less clingy")
    assert P.ooc_adjudicator_note(steer) == ""


def _past(game: GameState, until: str, note: str, times_set=()) -> list[str]:
    res = Adjudication(scene_update=SceneUpdate(elapsed="until", until=until))
    res.times_set = list(times_set)
    action = PlayerAction(summary="x", ooc_request="skip_time", ooc_note=note)
    return [p for p in SC.problems(game, res, action) if "named no time" in p]


def test_a_skip_to_a_place_answered_by_a_time_set_days_off_is_sent_back(game):
    """EXP-123's SOLSTICE T70: 'skip to arriving at the Haeundae care home', until '9:16 a.m., day thirteen', Dr.
    Lim's recheck three days off: sent back. Landing the same day, at a time set the remark names, or by a span the
    remark asks for is as before."""
    game.scene.time = "9:20 a.m."
    SC.start(game)
    game.turn += 1
    recheck = 3 * T.DAY + 9 * H + 16
    SC.of(game).appointments.append(
        Appointment(id="a8", what="Yerim's voice recheck with Dr. Lim", at=recheck, set_turn=0)
    )
    asked = "skip to arriving at the Haeundae care home"
    found = _past(game, "9:16 a.m., day 4", asked)
    assert len(found) == 1 and "Yerim's voice recheck with Dr. Lim" in found[0]
    assert _past(game, "the recheck with Dr. Lim, day 4", asked)  # by the words it shares
    assert not _past(game, "11:05 a.m.", asked)  # the way's time, the same day
    assert not _past(game, "9:16 a.m., day 4", "skip to Yerim's recheck with Dr. Lim")  # named
    assert not _past(game, "9:16 a.m., day 4", "skip three days to the recheck")  # a span asked
    # a day or more on at no time set: sent back unless until names where it lands (rung 1's SOLSTICE T97: 'skip to
    # Haeundae', across the city, landed at '9 a.m. the next morning')
    assert any(
        "names nothing they asked for" in p for p in _past(game, "10 a.m. the next morning", asked)
    )
    assert not _past(game, "6 p.m., day 3, at the Haeundae care home", asked)
    # a time the answer sets and lands on excuses nothing (rung 1's SOLSTICE T97 set the visit for the next morning)
    visit = [TimeSet(what="Haeundae care home visit", at="10 a.m. the next morning")]
    assert _past(game, "10 a.m. the next morning", asked, visit)
    # set in the same answer and landed on, not named
    concert = [TimeSet(what="the Busan concert", at="7 p.m., day 5")]
    assert _past(game, "7 p.m., day 5", asked, concert)
