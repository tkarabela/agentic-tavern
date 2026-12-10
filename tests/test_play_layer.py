"""TASK-092: at each chapter's close one call marks the card's secrets now out (with who knows them) and goals now
over, as an overlay in game state; the arc planner, the director and the continuity check read it, the actor does
not, and the card layer is never written."""

import asyncio
from types import SimpleNamespace
from typing import TYPE_CHECKING, cast

import pytest

from agentic_tavern.game import play_layer as PLY
from agentic_tavern.game import prompts as P
from agentic_tavern.game import story
from agentic_tavern.game.enums import EntryKind, GoalEnd
from agentic_tavern.game.llm_schemas import (
    ChapterPlan,
    GoalOver,
    NarrationPlan,
    PlayerAction,
    PlayLayerMarks,
    SecretOut,
)
from agentic_tavern.game.state import GoalMark, NPCRuntime, PlayLayer, SecretMark
from agentic_tavern.game.story import marked_play_layer
from agentic_tavern.game.transcript import add
from agentic_tavern.llm.client import LLMError
from agentic_tavern.models import PLAYER_ID, CharacterRecord, DirectorArc, Goals, Milestone
from agentic_tavern.models import SceneSnapshot as Scene
from agentic_tavern.settings import GameSettings
from agentic_tavern.storage import GameStore

from .fakes import FakeLLM, models, sheet

if TYPE_CHECKING:
    from agentic_tavern.game.context import TurnContext
    from agentic_tavern.llm.trace import LLMCall


class _Planner:
    def __init__(self, answer: PlayLayerMarks | None) -> None:
        self.answer = answer
        self.asked: list[dict] = []

    async def structured(self, **kw):
        self.asked.append(kw)
        if self.answer is None:
            msg = "the card's goals and secrets at the close: failed after 3 attempts"
            raise LLMError(msg)
        return self.answer


class _Ctx:
    def __init__(self, planner: _Planner, level: str) -> None:
        self.planner = planner
        self.settings = SimpleNamespace(game=GameSettings(play_layer=level))


def _mark(game, answer: PlayLayerMarks | None, level: str = "full") -> tuple[PlayLayer, _Planner]:
    planner = _Planner(answer)
    trace: list[LLMCall] = []
    return asyncio.run(
        marked_play_layer(game, cast("TurnContext", _Ctx(planner, level)), trace)
    ), planner


def _chapter(game) -> None:
    """Lucy (two goals, two secrets) acted in a chapter of turns 3 to 9; Maine and Kiwi have no items."""
    lucy = game.base.characters[0]
    lucy.goals = Goals(immediate=["keep the shard"], long_term=["get off the street"])
    lucy.secrets = ["SECRET-works-for-arasaka", "SECRET-owes-maine"]
    game.chapter_start_turn, game.turn = 3, 10
    game.npc_state.setdefault("lucy", NPCRuntime()).last_spoke_turn = 8
    game.turn_summaries = {
        1: "an earlier chapter's turn",
        4: "Lucy hands the shard to Kael",
        9: "Maine leaves",
    }


def test_ids_are_given_by_place_in_the_record_immediate_goals_first(game):
    _chapter(game)
    lucy = game.base.characters[0]
    assert PLY.goal_items(lucy) == [
        ("lucy.G1", "immediate goal", "keep the shard"),
        ("lucy.G2", "long-term goal", "get off the street"),
    ]
    assert [i for i, _, _ in PLY.secret_items(lucy)] == ["lucy.S1", "lucy.S2"]


def test_the_principals_acted_in_the_chapter_or_are_named_in_its_turns(game):
    _chapter(game)
    assert [c.id for c in PLY.principals(game)] == ["lucy"]
    game.npc_state["lucy"].last_spoke_turn = 2  # acted before the chapter only
    game.turn_summaries = {1: "Lucy talks", 4: "Kael waits"}  # and named before it only
    assert PLY.principals(game) == []
    game.turn_summaries[5] = "Kael asks about Lucy"  # named in the chapter's turns
    assert [c.id for c in PLY.principals(game)] == ["lucy"]
    game.extras.append(
        CharacterRecord(id="bae", name="Bae", source_card_id="t", role="mentioned", secrets=["x"])
    )
    game.turn_summaries[6] = "Bae waves"
    assert [c.id for c in PLY.principals(game)] == ["lucy"]  # a voiced newcomer is not an actor


def test_the_calls_input_lists_the_items_by_id_and_the_chapters_turns(game):
    _chapter(game)
    game.play_layer = PlayLayer(
        goals={"lucy.G1": GoalMark(how=GoalEnd.MET, turn=4)},
        secrets={"lucy.S2": SecretMark(known_by={"maine": 4})},
    )
    for turn, kind, text in [
        (1, EntryKind.PROSE, "An earlier chapter's prose."),
        (4, EntryKind.PLAYER, "I take the shard."),
        (4, EntryKind.PROSE, '"It was never mine," Lucy says.'),
    ]:
        game.turn = turn
        add(game, kind, text=text)
    game.turn = 10
    _, planner = _mark(game, PlayLayerMarks())
    asked = planner.asked[0]
    assert asked["stage"] == "play_layer" and asked["system"] == P.PLAY_LAYER_SYSTEM
    user = asked["user"]
    assert "THE PLAYER CHARACTER: Kael" in user
    assert "lucy.G1" not in user  # over already
    assert "- lucy.G2 (long-term goal): get off the street" in user
    assert "- lucy.S1 (secret): SECRET-works-for-arasaka\n" in user
    assert "- lucy.S2 (secret): SECRET-owes-maine [known to Maine from turn 4]" in user
    assert (  # the chapter as played, not its turn summaries
        "THE CHAPTER AS PLAYED (the player's lines and the story's prose, by turn):\n"
        "[turn 4] Kael: I take the shard.\n"
        '[turn 4] Narrator: "It was never mine," Lucy says.\n\n'
    ) in user
    assert "An earlier chapter's prose" not in user and "Lucy hands the shard" not in user


def test_a_long_chapter_keeps_its_newest_turns_in_full_and_the_older_by_summary(game, monkeypatch):
    _chapter(game)
    for turn in (4, 6, 9):
        game.turn = turn
        add(game, EntryKind.PROSE, text=f"prose of turn {turn} " + "word " * 40)
    game.turn = 10
    monkeypatch.setattr(P, "PLAY_LAYER_CHAPTER_TOKENS", 120)  # two turns' prose
    chapter = P.play_layer_user(game).split("THE CHAPTER AS PLAYED")[1]
    assert (
        "[turn 4, summary] Lucy hands the shard to Kael" in chapter
        and "prose of turn 4" not in chapter
    )
    assert "prose of turn 6" in chapter and "prose of turn 9" in chapter
    assert chapter.index("turn 4, summary") < chapter.index(
        "prose of turn 6"
    )  # in the order played
    monkeypatch.setattr(
        P, "PLAY_LAYER_CHAPTER_TOKENS", 50
    )  # not even the last turn: summaries only
    chapter = P.play_layer_user(game).split("THE CHAPTER AS PLAYED")[1]
    assert "prose of turn" not in chapter and "[turn 9, summary] Maine leaves" in chapter


def test_marks_are_kept_ids_not_shown_dropped_and_nothing_taken_back(game):
    _chapter(game)
    found, _ = _mark(
        game,
        PlayLayerMarks(
            goals_over=[
                GoalOver(id="lucy.G1", turn=4, how=GoalEnd.MET),
                GoalOver(id="lucy.G9", turn=4),  # not in the record
                GoalOver(id="maine.G1", turn=4),  # not in the record either
            ],
            secrets_out=[
                SecretOut(id="lucy.S1", turn=40, known_by=["Kael", "Lucy", "the crew"]),
                SecretOut(id="lucy.S2", turn=5, known_by=["Lucy Kushinada"]),  # only its keeper
            ],
        ),
    )
    assert found.goals == {"lucy.G1": GoalMark(how=GoalEnd.MET, turn=4)}
    # the player by first name, the keeper left out, a group kept as written, the turn held within the game's
    assert found.secrets == {"lucy.S1": SecretMark(known_by={PLAYER_ID: 10, "the crew": 10})}
    assert game.play_layer == PlayLayer()  # the layer before is not changed in place
    game.play_layer = found
    again, _ = _mark(
        game,
        PlayLayerMarks(
            goals_over=[GoalOver(id="lucy.G1", turn=9, how=GoalEnd.IMPOSSIBLE)],
            secrets_out=[SecretOut(id="lucy.S1", turn=9, known_by=["Maine", "Kael"])],
        ),
    )
    assert again.goals["lucy.G1"] == GoalMark(how=GoalEnd.MET, turn=4)  # its first mark
    assert again.secrets["lucy.S1"].known_by == {PLAYER_ID: 10, "the crew": 10, "maine": 9}


def test_a_failed_call_keeps_the_layer_and_no_one_to_mark_makes_no_call(game):
    _chapter(game)
    game.play_layer = PlayLayer(goals={"lucy.G2": GoalMark(how=GoalEnd.MET, turn=2)})
    assert _mark(game, None)[0] == game.play_layer
    game.npc_state["lucy"].last_spoke_turn = 1
    game.turn_summaries = {}
    found, planner = _mark(game, PlayLayerMarks())
    assert found == game.play_layer and planner.asked == []


def test_the_level_secrets_drops_goal_marks_and_off_makes_no_call(game):
    _chapter(game)
    answer = PlayLayerMarks(
        goals_over=[GoalOver(id="lucy.G1", turn=4)],
        secrets_out=[SecretOut(id="lucy.S1", turn=5, known_by=["Kael"])],
    )
    found, planner = _mark(game, answer, "secrets")
    assert found.goals == {} and found.secrets == {"lucy.S1": SecretMark(known_by={PLAYER_ID: 5})}
    full, full_planner = _mark(game, answer)
    # the input is the one checked with goals in: the level drops the call's goal marks, not its items
    assert planner.asked[0]["user"] == full_planner.asked[0]["user"] and "lucy.G1" in full.goals
    found, planner = _mark(game, answer, "off")
    assert found == game.play_layer and planner.asked == []
    game.base.characters[0].secrets = []  # goals alone left: nothing a "secrets" call could mark
    found, planner = _mark(game, answer, "secrets")
    assert found == game.play_layer and planner.asked == []
    assert PLY.is_secret("lucy.S2") and not PLY.is_secret("lucy.G2")
    with pytest.raises(ValueError, match="play_layer"):
        GameSettings(play_layer="goals")


def _marked(game) -> None:
    _chapter(game)
    game.play_layer = PlayLayer(
        goals={"lucy.G1": GoalMark(how=GoalEnd.MET, turn=4)},
        secrets={
            "lucy.S1": SecretMark(known_by={PLAYER_ID: 4, "maine": 6}),
            "lucy.S2": SecretMark(known_by={"maine": 5}),
        },
    )


def test_the_arc_planner_and_the_director_see_the_overlay(game):
    _marked(game)
    for text in (
        P.chapter_user(game),
        P.director_user(game, PlayerAction(summary="x"), "scene start"),
    ):
        goals = text.split('"goals"')[1].split('"secrets"')[
            0
        ]  # the record's, not NPC state's intent
        assert "keep the shard" not in goals  # a goal over is left out
        assert "get off the street" in goals
        assert (
            "SECRET-works-for-arasaka [known to Kael (the player) from turn 4; Maine from turn 6]"
            in text
        )
        assert "SECRET-owes-maine [known to Maine from turn 5]" in text


def test_with_nothing_marked_the_planners_see_the_record_as_before(game):
    _chapter(game)
    for c in game.base.characters:
        assert PLY.view(game, c) == c.model_dump(
            include={"id", "name", "goals", "secrets", "fears"}
        )


def test_the_check_leaves_out_only_the_secrets_the_player_knows(game):
    _marked(game)
    text = P.continuity_user(game, "prose", sheet(), "hi", [], "")
    secrets = text.split("SCENE (after this beat)")[0]
    assert "SECRET-works-for-arasaka" not in secrets  # the player knows it
    assert "SECRET-owes-maine" in secrets  # Maine knows it, the player does not
    game.play_layer = PlayLayer()
    assert "SECRET-works-for-arasaka" in P.continuity_user(game, "prose", sheet(), "hi", [], "")


def test_the_card_layer_and_the_actors_prompt_are_unchanged(game):
    _chapter(game)
    action = PlayerAction(summary="Kael asks about the shard")
    before = [c.model_copy(deep=True) for c in game.base.characters]
    prompts = (P.actor_system(game, "lucy"), P.actor_user(game, "lucy", action))
    found, _ = _mark(
        game,
        PlayLayerMarks(
            goals_over=[GoalOver(id="lucy.G1", turn=4)],
            secrets_out=[SecretOut(id="lucy.S1", turn=4, known_by=["Kael"])],
        ),
    )
    game.play_layer = found
    assert found.goals and found.secrets
    assert game.base.characters == before
    assert (P.actor_system(game, "lucy"), P.actor_user(game, "lucy", action)) == prompts


def test_continue_story_marks_the_layer_before_the_plan(game):
    _chapter(game)
    game.arc_state, game.finale_ending = "awaiting_choice", "Lucy leaves"
    plan = ChapterPlan(
        title="Moonfall",
        previous_summary="Lucy left.",
        scene=Scene(location="Moon"),
        arc=DirectorArc(premise="p2", milestones=[Milestone(id="m1", title="Land")]),
    )
    planner = FakeLLM(
        {
            "play_layer": [PlayLayerMarks(goals_over=[GoalOver(id="lucy.G1", turn=4)])],
            "arc_planner": [plan],
            "chapter_opening": [NarrationPlan(beat_sheet=sheet())],
        }
    )
    writer = FakeLLM({}, prose=['The moon. Lucy turns. "You came."'])
    asyncio.run(story.continue_story(game, models(planner, writer)))
    assert game.play_layer.goals == {"lucy.G1": GoalMark(how=GoalEnd.MET, turn=4)}
    label = "the card's goals and secrets at the close: lucy"
    assert planner.calls.index(label) < planner.calls.index("plan next chapter")
    assert game.base.characters[0].goals.immediate == [
        "keep the shard"
    ]  # the card layer is not written


def test_undo_takes_the_layer_back_with_the_snapshot(game, tmp_path):
    store = GameStore(tmp_path)
    store.save(game)
    store.snapshot(game)  # before turn 1
    game.turn = 1
    game.play_layer = PlayLayer(goals={"lucy.G1": GoalMark(how=GoalEnd.MET, turn=1)})
    store.save(game)
    loaded = store.load(game.game_id)
    assert loaded is not None and loaded.play_layer == game.play_layer
    previous = store.pop_snapshot(game)
    assert previous is not None and previous.play_layer == PlayLayer()


def test_each_principal_is_read_in_a_call_of_its_own(game):
    # TASK-102: one call for each principal with an item left, listing its items alone; the answers are merged
    _chapter(game)
    maine = game.base.characters[1]
    maine.goals = Goals(immediate=["collect the debt"])
    game.npc_state.setdefault("maine", NPCRuntime()).last_spoke_turn = 7
    answers = {
        "lucy": PlayLayerMarks(goals_over=[GoalOver(id="lucy.G1", turn=4)]),
        "maine": PlayLayerMarks(
            goals_over=[GoalOver(id="maine.G1", turn=6, how=GoalEnd.IMPOSSIBLE)]
        ),
    }

    class _Each(_Planner):
        async def structured(self, **kw):
            self.asked.append(kw)
            return answers[kw["label"].rsplit(": ", 1)[1]]

    planner = _Each(None)
    layer = asyncio.run(marked_play_layer(game, cast("TurnContext", _Ctx(planner, "full")), []))
    assert sorted(a["label"].rsplit(": ", 1)[1] for a in planner.asked) == ["lucy", "maine"]
    lucy_user = next(a["user"] for a in planner.asked if a["label"].endswith(": lucy"))
    assert "lucy.G1" in lucy_user and "maine.G1" not in lucy_user
    assert layer.goals == {
        "lucy.G1": GoalMark(how=GoalEnd.MET, turn=4),
        "maine.G1": GoalMark(how=GoalEnd.IMPOSSIBLE, turn=6),
    }
