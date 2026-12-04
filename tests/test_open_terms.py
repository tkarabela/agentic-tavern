"""TASK-085: the next chapter's planning sees the terms and clocks still open as a chapter ends, and is told that a
choice the player made is not put to them again."""

from typing import Literal

from agentic_tavern.game import facts as F
from agentic_tavern.game import prompts as P
from agentic_tavern.game.llm_schemas import ChapterPlan
from agentic_tavern.game.state import FactRecord


def _fact(
    fid: str,
    predicate: str,
    value: str,
    *,
    turn: int,
    kind: Literal["claim", "ends", "established"] = "established",
    to: int | None = None,
) -> FactRecord:
    return FactRecord(
        id=fid,
        subject_name="Bae",
        predicate=predicate,
        value=value,
        valid_from=turn,
        valid_to=to,
        event_id=f"T{turn}.1",
        kind=kind,
    )


def _section(text: str) -> str:
    return text[text.index(P.OPEN_TERMS_HEAD) : text.index("UNFINISHED MILESTONES")]


def test_open_terms_reach_the_arc_planner(game):
    game.chapter_start_turn = 20
    game.turn = 31  # continue_story moves the turn past the chapter's last turn
    game.facts = [
        _fact("F25.1", "rule", "nothing is written until half past twelve", turn=25),
        _fact("F26.1", "due", "the envelope at 12:50", turn=26),
        _fact(
            "F27.1", "promised", "a seat by the door", turn=27, kind="claim"
        ),  # a claim: left out
        _fact("F28.1", "due", "the van by noon", turn=28, to=29),  # closed: left out
        _fact("F29.1", "other", "the room has twelve chairs", turn=29),  # not a term: left out
        _fact(
            "F10.1", "agreed", "the hall for Sunday", turn=10
        ),  # an earlier chapter's, still open
    ]
    section = _section(P.chapter_user(game))
    assert "nothing is written until half past twelve" in section
    assert "the envelope at 12:50" in section
    assert "the hall for Sunday" in section
    assert "a seat by the door" not in section
    assert "the van by noon" not in section
    assert "twelve chairs" not in section


def test_the_ended_chapter_comes_first_under_the_cap(game):
    game.chapter_start_turn = 20
    game.facts = [
        _fact(f"F{t}.1", "rule", f"old rule number {t} " + "word " * 20, turn=t)
        for t in range(1, 20)
    ]
    game.facts += [_fact("F25.1", "due", "the envelope at 12:50", turn=25)]
    lines = F.open_terms(game, ceiling=80)
    assert any("12:50" in x for x in lines)
    assert any("old rule number 19" in x for x in lines)  # the newest older one fills what is left
    assert not any("old rule number 1 " in x for x in lines)


def test_no_section_without_terms(game):
    game.facts = []
    assert P.OPEN_TERMS_HEAD not in P.chapter_user(game)


def test_the_planner_keeps_choices_made_and_the_summary_the_clocks():
    assert (
        "is made: no milestone, central question or possible ending puts it to them again"
        in " ".join(P.ARC_PLANNER_SYSTEM.split())
    )
    assert "set times, deadlines and standing terms" in (
        ChapterPlan.model_fields["previous_summary"].description or ""
    )
