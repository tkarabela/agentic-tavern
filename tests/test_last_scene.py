"""TASK-024: the next chapter's arc planner sees the scene that was still open when the chapter ended."""

from agentic_tavern.game import prompts as P
from agentic_tavern.game.enums import EntryKind
from agentic_tavern.game.transcript import add


def test_the_arc_planner_sees_the_open_last_scene(game):
    game.scene_index = 3
    for t in range(1, 6):
        game.turn = t
        add(game, EntryKind.PLAYER, text=f"input {t}")
        add(game, EntryKind.PROSE, text=f"prose {t}")
    game.turn_summaries = {t: f"summary {t}" for t in range(1, 6)}
    game.turn = 6  # continue_story moves the turn past the chapter's last turn
    text = P.chapter_user(game)
    assert P.LAST_SCENE_HEAD in text
    section = text[text.index(P.LAST_SCENE_HEAD) : text.index("UNFINISHED MILESTONES")]
    # the older turns as summaries, the last three played turns in full
    assert "[turn 2, summary] summary 2" in section
    assert "prose 3" in section
    assert "prose 5" in section
    assert "prose 2" not in section


def test_no_section_when_the_scene_has_nothing(game):
    game.scene_index = 7
    assert P.LAST_SCENE_HEAD not in P.chapter_user(game)
