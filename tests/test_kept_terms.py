"""TASK-089: with the fact store off, one call at a chapter's close lists the set times, deadlines, standing terms and
promises still open; the arc planner reads the list, and the story before this scene shows it until the next close."""

import asyncio
from typing import TYPE_CHECKING, cast

from agentic_tavern.game import prompts as P
from agentic_tavern.game.llm_schemas import OpenTerm, OpenTerms
from agentic_tavern.game.state import Chapter
from agentic_tavern.game.story import kept_terms
from agentic_tavern.llm.client import LLMError

if TYPE_CHECKING:
    from agentic_tavern.game.context import TurnContext
    from agentic_tavern.llm.trace import LLMCall


class _Planner:
    def __init__(self, answer: OpenTerms | None) -> None:
        self.answer = answer
        self.asked: list[dict] = []

    async def structured(self, **kw):
        self.asked.append(kw)
        if self.answer is None:
            msg = "open terms at the close: failed after 3 attempts"
            raise LLMError(msg)
        return self.answer


class _Ctx:
    def __init__(self, planner: _Planner) -> None:
        self.planner = planner


def _list(game, answer: OpenTerms | None) -> tuple[list[str], _Planner]:
    planner = _Planner(answer)
    trace: list[LLMCall] = []
    return asyncio.run(kept_terms(game, cast("TurnContext", _Ctx(planner)), trace)), planner


def _term(what: str, when: str = "by noon", binds: str = "Bae") -> OpenTerm:
    return OpenTerm(what=what, kind="promise", when=when, binds=binds)


def test_the_call_lists_each_open_term_with_its_time_and_who_it_binds(game):
    game.chapter_start_turn = 5
    game.turn_summaries = {3: "an older chapter's turn", 6: "Bae promised the folder by noon"}
    lines, planner = _list(game, OpenTerms(terms=[_term("the signed folder"), _term(" ")]))
    assert lines == ["the signed folder (by noon; binds Bae)"]
    asked = planner.asked[0]
    assert asked["stage"] == "terms" and asked["system"] == P.TERMS_SYSTEM
    assert "[turn 6] Bae promised the folder by noon" in asked["user"]
    assert "an older chapter's turn" not in asked["user"]  # only the chapter that ends
    assert "THE LIST KEPT AT THE LAST CLOSE:\n(none)" in asked["user"]


def test_the_list_kept_before_is_read_and_kept_if_the_call_fails(game):
    game.chapters = [Chapter(number=1, open_terms=["the nine o'clock call (binds Alex)"])]
    _, planner = _list(game, OpenTerms())
    assert "- the nine o'clock call (binds Alex)" in planner.asked[0]["user"]
    assert _list(game, None)[0] == ["the nine o'clock call (binds Alex)"]


def test_the_list_keeps_the_first_terms_within_its_cap(game):
    many = OpenTerms(terms=[_term(f"term {i} " + "x" * 200) for i in range(12)])
    lines, _ = _list(game, many)
    assert lines and lines[0].startswith("term 0 ") and len(lines) < 12
    assert sum(len(x) // 4 + 2 for x in lines) <= P.OPEN_TERMS_KEPT_TOKENS


def test_the_arc_planner_reads_the_list_in_the_open_terms_section(game):
    text = P.chapter_user(game, ["the signed folder (by noon; binds Bae)"])
    assert f"{P.OPEN_TERMS_HEAD}\n- the signed folder (by noon; binds Bae)" in text
    assert P.OPEN_TERMS_HEAD not in P.chapter_user(game)  # the store's section, empty without facts


def test_the_story_before_this_scene_shows_the_newest_chapters_list(game):
    game.chapters = [
        Chapter(number=1, summary="One.", open_terms=["old (binds Alex)"]),
        Chapter(number=2, summary="Two.", open_terms=["the signed folder (by noon; binds Bae)"]),
    ]
    items = P.turn_history_items(game)
    assert "Still open as chapter 2 ended: the signed folder (by noon; binds Bae)" in items
    assert not any("old (binds Alex)" in i for i in items)
    game.chapters[-1].open_terms = []
    assert not any(i.startswith("Still open") for i in P.history_items(game))
