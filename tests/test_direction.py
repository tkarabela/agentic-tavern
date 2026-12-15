"""TASK-091: at each chapter's close one call writes the direction above the chapters (the story's premise, central
question and possible endings, the next chapter's job), with the card's intent; the arc planner plans under it, whole,
and the director reads an extract in its chapter-static part. TASK-096: no line a chapter, and the engine keeps the
choices made as each close wrote them, capped in code."""

import asyncio
from typing import TYPE_CHECKING, cast

from agentic_tavern.game import budget as B
from agentic_tavern.game import prompts as P
from agentic_tavern.game import story
from agentic_tavern.game.llm_schemas import (
    ChapterPlan,
    ChoiceCheck,
    NarrationPlan,
    PlayerAction,
    ReopenedChoice,
    StoryDirection,
)
from agentic_tavern.game.state import KeptChoice
from agentic_tavern.game.story import revised_direction
from agentic_tavern.llm.client import LLMError
from agentic_tavern.models import DirectorArc, Ending, Milestone, SceneSnapshot
from agentic_tavern.storage import GameStore

from .fakes import FakeLLM, models, sheet

if TYPE_CHECKING:
    from agentic_tavern.game.context import TurnContext
    from agentic_tavern.llm.trace import LLMCall


class _Planner:
    def __init__(self, answer: StoryDirection | None) -> None:
        self.answer = answer
        self.asked: list[dict] = []

    async def structured(self, **kw):
        self.asked.append(kw)
        if self.answer is None:
            msg = "the story's direction: failed after 3 attempts"
            raise LLMError(msg)
        return self.answer


class _Ctx:
    def __init__(self, planner: _Planner | _Checked) -> None:
        self.planner = planner


def _revise(
    game, answer: StoryDirection | None, terms=None
) -> tuple[StoryDirection | None, _Planner]:
    planner = _Planner(answer)
    trace: list[LLMCall] = []
    ctx = cast("TurnContext", _Ctx(planner))
    return asyncio.run(revised_direction(game, ctx, trace, terms)), planner


def _direction(**kw) -> StoryDirection:
    return StoryDirection(
        premise=kw.get("premise", "A courier in debt runs one last job."),
        central_question=kw.get("question", "Will Lucy buy her freedom or sell her friends?"),
        possible_endings=kw.get("endings", ["She pays and walks.", "She stays and fights."]),
        choices_made=kw.get("choices", []),
        next_chapter=kw.get("job", "Make the price of walking away concrete."),
    )


def _intent(game) -> None:
    assert game.base.arc is not None
    game.base.arc.pacing_notes = "Keep the six days in order; do not foreshadow Tuesday on Monday."
    game.base.arc.themes = ["debt", "loyalty"]


def test_the_first_close_reads_the_cards_arc_and_intent(game):
    _intent(game)
    assert game.base.arc is not None
    game.base.arc.possible_endings = [Ending(title="Freedom", description="Lucy pays her way out")]
    found, planner = _revise(game, _direction(), ["the folder by noon (binds Bae)"])
    assert found == _direction()
    asked = planner.asked[0]
    assert asked["stage"] == "direction" and asked["system"] == P.DIRECTION_SYSTEM
    user = asked["user"]
    assert "THE CARD'S ARC" in user and "- Freedom: Lucy pays her way out" in user
    assert f"Central question: {game.base.arc.central_question}" in user
    assert f"{P.CARD_INTENT_HEAD}\nPacing: Keep the six days in order" in user
    assert "Themes: debt; loyalty" in user
    assert "the folder by noon (binds Bae)" in user  # how the chapter ended, with the open terms
    assert "YOUR LAST VERSION" not in user
    assert f"{P.CHOICES_SO_FAR_HEAD}\n(none yet)" in user


def test_a_later_close_reads_its_last_version_with_the_intent(game):
    _intent(game)
    game.direction = _direction(choices=["the answer's own list is not shown back"])
    game.kept_choices = [KeptChoice(chapter=1, choice="Lucy refused the syndicate's offer")]
    game.scene_summaries = ["an older chapter's scene", "Lucy met Bae at the docks"]
    game.chapter_first_scene, game.chapter = 1, 2
    _, planner = _revise(game, _direction(job="Next."))
    user = planner.asked[0]["user"]
    assert (
        f"{P.CHOICES_SO_FAR_HEAD}\n- (chapter 1) Lucy refused the syndicate's offer\n\nYOUR LAST VERSION:\n"
        "Premise: A courier in debt" in user
    )
    assert "the answer's own list" not in user
    assert "Lucy refused" not in P.chapter_user(
        game
    )  # the call's own record, not the planner's section
    assert (
        "Chapter" not in user.split("YOUR LAST VERSION")[1].split("Scene 2")[0]
    )  # no chapter lines
    assert P.CARD_INTENT_HEAD in user
    assert "Scene 2: Lucy met Bae at the docks" in user
    assert "an older chapter's scene" not in user  # only the chapter that ended
    assert "The chapter that ended is number 2." in user
    assert "THE CARD'S ARC" not in user


def test_the_last_versions_job_is_shown_as_the_ended_chapters(game):
    """TASK-112.1: shown as "The next chapter's job", the last version's job read as the coming chapter's and was
    copied (EXP-123.F6). The direction call is shown it as the job of the chapter that has ended; the arc planner's
    and the director's views are unchanged. TASK-112.2: the rule says when a new job is written."""
    game.direction = _direction(job="Bring the syndicate's price into the open.")
    game.chapter = 3
    _, planner = _revise(game, _direction(job="Next."))
    last = planner.asked[0]["user"].split("YOUR LAST VERSION:\n")[1].split("\n\n")[0]
    assert last.endswith(
        "The job it gave chapter 3, which has now ended: Bring the syndicate's price into the open."
    )
    assert "The next chapter's job" not in last
    assert "The next chapter's job: Bring the syndicate's price" in P.chapter_user(game)
    assert "This chapter's job: Bring the syndicate's price" in P.direction_extract(game)
    rule = P.DIRECTION_SYSTEM
    assert "when that\nchapter did the job" not in rule  # one line of text, not a broken literal
    assert (
        "when that chapter did the job YOUR LAST VERSION gave it, the next job is a new one" in rule
    )
    assert "It never asks to bring out what the story has already brought out" in rule


def test_the_ended_chapters_turns_are_read_up_to_the_last_scene(game):
    """TASK-097.1: a choice made mid-scene is in its turn's summary, not always in the scene's."""
    game.chapter_start_turn, game.scene_start_turn, game.turn = 5, 9, 11
    game.turn_summaries = {
        4: "an older chapter's turn",
        5: "Lucy told Bae no to the transfer, to his face.",
        6: " ",
        8: "Lucy paid the tow herself.",
        9: "the last scene's own turn",
    }
    _, planner = _revise(game, _direction())
    user = planner.asked[0]["user"]
    turns = user.split(P.DIRECTION_TURNS_HEAD + "\n")[1].split("\n\n")[0]
    assert turns == (
        "[turn 5] Lucy told Bae no to the transfer, to his face.\n[turn 8] Lucy paid the tow herself."
    )
    assert user.index(P.DIRECTION_TURNS_HEAD) < user.index("THE ENDED CHAPTER'S SCENES")
    assert "its turns and its scenes" in planner.asked[0]["system"]


def test_the_ended_chapters_turns_keep_the_oldest_within_their_cap(game):
    game.chapter_start_turn, game.scene_start_turn, game.turn = 0, 400, 401
    game.turn_summaries = {t: f"turn {t}: " + "word " * 40 for t in range(400)}
    lines = P.direction_turn_lines(game)
    assert lines[0].startswith("[turn 0] ")
    assert lines[-1].startswith("(later turns left out")
    assert B.tokens("\n".join(lines)) <= P.DIRECTION_TURNS_TOKENS + 20
    game.turn_summaries = {}
    _, planner = _revise(game, _direction())
    assert f"{P.DIRECTION_TURNS_HEAD}\n(none)" in planner.asked[0]["user"]


def test_a_failed_call_or_an_empty_answer_keeps_the_version_before(game):
    assert _revise(game, None)[0] is None  # the first close: no direction yet
    game.direction = _direction()
    assert _revise(game, None)[0] == _direction()
    assert _revise(game, StoryDirection())[0] == _direction()  # a replay of an older recording


def test_the_direction_has_no_chapter_lines_and_is_capped():
    assert "chapters" not in StoryDirection.model_fields
    assert not any("Chapter" in x for x in P.direction_lines(_direction()))
    long = _direction(premise="word " * 900)
    capped = P.capped_direction(long)
    assert B.tokens("\n".join(P.direction_lines(capped))) <= P.DIRECTION_TOKENS
    assert capped.premise.endswith("…")
    short = _direction()
    assert P.capped_direction(short) == short
    many = P.capped_direction(_direction(choices=[f"choice {i}" for i in range(9)] + [" "]))
    assert many.choices_made == [
        f"choice {i}" for i in range(P.DIRECTION_CHOICES)
    ]  # the first listed


def test_the_ended_chapters_line_is_written_and_kept_nowhere(game):
    assert list(StoryDirection.model_fields)[:3] == ["choices_made", "chapter_line", "premise"]
    assert "- chapter_line:" in P.DIRECTION_SYSTEM
    line = "The debt came due and Lucy said no to Bae."
    answer = _direction(choices=["Lucy said no to Bae"]).model_copy(update={"chapter_line": line})
    found, _ = _revise(game, answer)
    assert found is not None and found.chapter_line == ""
    game.direction = found
    _, planner = _revise(game, _direction())
    assert "debt came due" not in planner.asked[0]["user"]  # not in the next close's input
    assert "debt came due" not in P.chapter_user(game)
    assert "debt came due" not in P.director_user(game, PlayerAction(summary="x"), "r")


def test_the_engine_keeps_the_choices_as_written_chapter_by_chapter(game):
    game.chapter = 1
    _revise(game, _direction(choices=["Lucy said no to Bae", "Lucy took the night train"]))
    first = [c.model_copy() for c in game.kept_choices]
    assert [(c.chapter, c.choice) for c in first] == [
        (1, "Lucy said no to Bae"),
        (1, "Lucy took the night train"),
    ]
    game.chapter = 2
    _, planner = _revise(game, _direction(choices=["Lucy gave her word to Dabin"]))
    assert "- (chapter 1) Lucy said no to Bae" in planner.asked[0]["user"]
    assert game.kept_choices[:2] == first  # the same strings at every later close
    assert game.kept_choices[2] == KeptChoice(chapter=2, choice="Lucy gave her word to Dabin")
    game.chapter = 3
    _revise(game, None)  # a failed call adds nothing
    _revise(game, StoryDirection(choices_made=["x"]))  # nor an empty answer
    assert len(game.kept_choices) == 3


def test_the_kept_choices_are_capped_oldest_chapters_last_listed_first():
    words = "word " * 18
    kept = [
        KeptChoice(chapter=ch, choice=f"c{ch}.{i} {words}") for ch in range(1, 9) for i in range(6)
    ]
    capped = P.capped_choices(kept)
    assert B.tokens("\n".join(P.kept_choice_lines(capped))) <= P.KEPT_CHOICES_TOKENS
    assert all(c in kept for c in capped)  # nothing reworded
    assert [c for c in kept if c in capped] == capped  # nor reordered
    by = {ch: [c.choice.split()[0] for c in capped if c.chapter == ch] for ch in range(1, 9)}
    assert all(len(v) >= 1 for v in by.values())
    assert by[1] == ["c1.0", "c1.1"]  # an old chapter keeps its first two
    assert len(by[8]) >= len(by[1])  # the oldest go first
    small = kept[:4]
    assert P.capped_choices(small) == small
    # every chapter at its first two and still over: the oldest chapter's last-listed go
    tight = [KeptChoice(chapter=ch, choice=f"c{ch} {'word ' * 60}") for ch in range(1, 30)]
    left = P.capped_choices(tight)
    assert B.tokens("\n".join(P.kept_choice_lines(left))) <= P.KEPT_CHOICES_TOKENS
    assert left == tight[len(tight) - len(left) :]


def test_the_arc_planner_plans_under_the_whole_direction(game):
    _intent(game)
    assert P.DIRECTION_HEAD not in P.chapter_user(game)  # before the first close's call
    game.direction = _direction()
    text = P.chapter_user(game)
    assert f"{P.DIRECTION_HEAD}\nPremise: A courier in debt" in text
    assert "- She stays and fights." in text and "The next chapter's job: Make the price" in text
    assert P.CARD_INTENT_HEAD in text  # carried with each revision
    assert text.index(P.DIRECTION_HEAD) < text.index("UNFINISHED MILESTONES")
    rule = P.ARC_PLANNER_SYSTEM
    assert "THE STORY'S DIRECTION" in rule and "none requiring a specific player decision" in rule
    # TASK-112.4: the chapter's question is its own, and nothing already done is asked for again
    assert (
        "never the story's question as it stands nor the ended chapter's reworded; its climax is not a choice the "
        "player has already made, and no milestone, carried over or new, asks for what the story has already done"
    ) in rule


def test_the_director_reads_an_extract_in_its_chapter_static_part(game):
    _intent(game)
    action = PlayerAction(summary="x")
    assert P.DIRECTION_EXTRACT_HEAD not in P.director_user(game, action, "scene start")
    game.direction = _direction(premise="word " * 400, job="job " * 400)
    text = P.director_user(game, action, "scene start")
    extract = P.direction_extract(game)
    assert extract in text and B.tokens(extract) <= P.DIRECTION_EXTRACT_TOKENS
    assert text.index(extract) < text.index("POSSIBLE ENDINGS:")  # beside the chapter's arc
    assert "Question: Will Lucy buy her freedom" in extract
    assert "She stays and fights." not in text  # not the endings, the choices or the intent
    assert P.CARD_INTENT_HEAD not in text


def test_the_directors_extract_is_rendered_as_on_task_091(game):
    """TASK-096 changes no per-turn prompt: the extract is built from the same three parts, as before."""
    game.direction = _direction(choices=["Lucy said no to Bae"])
    game.kept_choices = [KeptChoice(chapter=1, choice="Lucy said no to Bae")]
    assert P.direction_extract(game) == (
        "THE STORY ABOVE THIS CHAPTER (its direction; a guide, never a schedule):\n"
        "Premise: A courier in debt runs one last job.\n"
        "Question: Will Lucy buy her freedom or sell her friends?\n"
        "This chapter's job: Make the price of walking away concrete.\n\n"
    )
    text = P.director_user(game, PlayerAction(summary="x"), "scene start")
    assert "said no to Bae" not in text


def test_the_card_intent_is_empty_without_notes_or_themes(game):
    assert game.base.arc is not None
    game.base.arc.pacing_notes, game.base.arc.themes = "", []
    assert P.card_intent(game) == ""
    game.base.arc.pacing_notes = "Turns 1-5: " + "slow " * 500
    assert B.tokens(P.card_intent(game)) <= P.CARD_INTENT_TOKENS + B.tokens(P.CARD_INTENT_HEAD) + 2


def test_continue_story_writes_the_direction_before_the_plan(game):
    game.arc_state, game.finale_ending, game.turn = "awaiting_choice", "Lucy leaves", 5
    plan = ChapterPlan(
        title="Moonfall",
        previous_summary="Lucy left.",
        scene=SceneSnapshot(location="Moon"),
        arc=DirectorArc(premise="p2", milestones=[Milestone(id="m1", title="Land")]),
    )
    planner = FakeLLM(
        {
            "direction": [_direction()],
            "arc_planner": [plan],
            "chapter_opening": [NarrationPlan(beat_sheet=sheet())],
        }
    )
    writer = FakeLLM({}, prose=['The moon. Lucy turns. "You came."'])
    asyncio.run(story.continue_story(game, models(planner, writer)))
    assert game.direction == _direction()
    assert planner.calls.index("the story's direction") < planner.calls.index("plan next chapter")
    assert "Premise: A courier in debt" in P.director_user(game, PlayerAction(summary="x"), "r")


def test_undo_takes_the_direction_back_with_the_snapshot(game, tmp_path):
    store = GameStore(tmp_path)
    store.save(game)
    store.snapshot(game)  # before turn 1
    game.turn = 1
    game.direction = _direction()
    store.save(game)
    loaded = store.load(game.game_id)
    assert loaded is not None and loaded.direction == _direction()
    previous = store.pop_snapshot(game)
    assert previous is not None and previous.direction is None


class _Checked:
    """The direction call runs its ``check`` on the answer, as ``LLMClient.structured`` does, and the check's own
    call is answered with ``found``."""

    def __init__(self, answer: StoryDirection, found: ChoiceCheck | None) -> None:
        self.answer, self.found = answer, found
        self.asked: list[dict] = []
        self.problems: list[str] | None = None

    async def structured(self, **kw):
        self.asked.append(kw)
        if kw["stage"] == "choice_check":
            if self.found is None:
                msg = "choices kept by the direction: failed after 3 attempts"
                raise LLMError(msg)
            return self.found
        self.problems = list(await kw["check"](self.answer))
        return self.answer


def _checked(game, answer: StoryDirection, found: ChoiceCheck | None) -> _Checked:
    planner = _Checked(answer, found)
    trace: list[LLMCall] = []
    asyncio.run(revised_direction(game, cast("TurnContext", _Ctx(planner)), trace, ["a term"]))
    return planner


def test_an_ending_that_reopens_a_choice_is_shown_back_to_fix(game):
    d = _direction(endings=["She pays and walks.", "She takes the syndicate's offer after all."])
    d.choices_made = ["Lucy refused the syndicate's offer"]
    game.kept_choices = [KeptChoice(chapter=1, choice="Lucy owes the syndicate")]
    game.chapter = 2
    found = ChoiceCheck(
        choices_made=["Lucy refused the syndicate's offer"],
        reopened=[
            ReopenedChoice(
                where="ending 2", choice="Lucy refused the offer", how="takes it after all"
            )
        ],
    )
    planner = _checked(game, d, found)
    assert planner.problems == [
        (
            "ending 2 puts back as still open a choice already made (Lucy refused the offer). Drop that ending, or "
            "write it to follow from the choice; the central question is not one a choice has answered."
        )
    ]
    check = planner.asked[1]
    assert check["stage"] == "choice_check" and check["system"] == P.DIRECTION_CHECK_SYSTEM
    user = check["user"]
    assert (  # the engine's kept list, then the ended chapter's as this answer lists them
        "THE CHOICES MADE SO FAR:\n- (chapter 1) Lucy owes the syndicate\n"
        "- (chapter 2) Lucy refused the syndicate's offer" in user
    )
    assert game.kept_choices[-1] == KeptChoice(
        chapter=2, choice="Lucy refused the syndicate's offer"
    )
    assert (
        P.chapter_ending(game, ["a term"]).strip() in user
    )  # the ended chapter's evidence, with the open terms
    assert "CENTRAL QUESTION: Will Lucy buy her freedom" in user
    assert "- ending 2: She takes the syndicate's offer after all." in user


def test_no_reopening_a_failed_check_or_an_empty_answer_leaves_the_direction(game):
    assert _checked(game, _direction(), ChoiceCheck(choices_made=["x"])).problems == []
    assert _checked(game, _direction(), None).problems == []
    empty = _checked(game, StoryDirection(), ChoiceCheck(choices_made=["x"]))
    assert (
        empty.problems == [] and len(empty.asked) == 1
    )  # nothing to check in a replay's empty answer


def test_the_cap_cuts_only_the_longest_parts_and_little_more_than_the_overflow():
    long = "The truth costs her the house. " * 80
    d = _direction(endings=["She pays and walks.", long, "She stays and fights."])
    capped = P.capped_direction(d)
    size = B.tokens("\n".join(P.direction_lines(capped)))
    assert P.DIRECTION_TOKENS - 20 <= size <= P.DIRECTION_TOKENS
    assert capped.possible_endings[0] == "She pays and walks." and capped.premise == d.premise
    assert capped.possible_endings[1].endswith("house.")  # at a sentence's end
