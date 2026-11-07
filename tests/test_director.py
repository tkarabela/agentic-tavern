"""The director: when it runs, what it records, and the pacing clocks it reads."""

from agentic_tavern.game import prompts as P
from agentic_tavern.game.llm_schemas import (
    Adjudication,
    BeatCandidate,
    DirectorTurn,
    MilestoneUpdate,
    PlayerAction,
    SceneUpdate,
)
from agentic_tavern.game.stages.commit import commit
from agentic_tavern.game.stages.director import apply_director, director_reason
from agentic_tavern.models import (
    Thread,
)


def test_scene_close_forces_director_and_resets_scene_clock(game):
    game.force_director = False
    game.turn = 4
    commit(game, {}, Adjudication(scene_closed=True, scene_summary="They left."))
    assert game.scene_index == 1 and game.scene_summaries == ["They left."] and game.force_director
    assert game.scene_start_turn == 4 and game.scene_turns == 0
    assert director_reason(game, PlayerAction(summary="x")) == "scene start"


def test_director_reason_triggers(game):
    game.force_director = False
    game.turn, game.last_director_turn, game.last_advance_turn = 2, 1, 1
    # 0.2.0: a merely "material" action no longer calls the director; beat status and stalls do
    assert director_reason(game, PlayerAction(summary="x", materiality="material")) == ""
    game.beat_status = "landed"
    assert director_reason(game, PlayerAction(summary="x")) == "previous beat landed"
    game.beat_status = "in_progress"
    game.turn = 4
    assert director_reason(game, PlayerAction(summary="x")).startswith("story idling")
    game.last_advance_turn = 4
    assert (
        director_reason(game, PlayerAction(summary="x", leaves_scene=True))
        == "player changes the scene"
    )


def test_director_records_beat_history_and_surprises(game):
    apply_director(
        game,
        DirectorTurn(
            candidates=[BeatCandidate(description="ambush", kind="surprise", surprise_id="s1")]
        ),
    )
    assert (
        game.beat_history == ["surprise"]
        and game.used_surprise_ids == ["s1"]
        and game.beat_status == "in_progress"
    )
    assert game.pressure_history == ["medium"]
    assert "Recent beats, kind/pressure (oldest first): surprise/medium" in P.pacing(game)


def test_pacing_flags_long_scenes_and_stalls(game):
    game.turn, game.last_advance_turn = P.SCENE_SOFT_TURNS, 0
    text = P.pacing(game)
    assert "SCENE HAS RUN LONG" in text and "IDLING" in text


def test_idle_and_drift_clocks(game):
    game.force_director = False
    game.turn, game.last_director_turn = 7, 6
    game.last_advance_turn = 7  # the story moves (the player's own business) ...
    game.last_arc_turn = 1  # ... but the arc has not for 6 turns
    assert director_reason(game, PlayerAction(summary="x")) == ""  # director just ran
    game.last_director_turn = 4
    reason = director_reason(game, PlayerAction(summary="x"))
    assert reason.startswith("the player is following their own path")
    assert "OWN PATH" in P.pacing(game) and "IDLING" not in P.pacing(game)
    # new threads from the player's initiative count as the arc adapting
    apply_director(
        game,
        DirectorTurn(
            candidates=[BeatCandidate(description="d", pressure="low")],
            new_threads=[Thread(title="Kael's band", involved_character_ids=["Kael"])],
        ),
    )
    assert (
        game.threads[-1].id == "p7a"
        and game.thread_status["p7a"] == "open"
        and game.last_arc_turn == 7
    )
    assert game.threads[-1].involved_character_ids == ["player"] and game.pressure_history == [
        "low"
    ]


def test_story_moved_drives_the_idle_clock(game):
    game.turn = 5
    commit(game, {}, Adjudication(story_moved=False))
    assert game.last_advance_turn == 0
    commit(game, {}, Adjudication(story_moved=True))
    assert (
        game.last_advance_turn == 5 and game.last_arc_turn == 0
    )  # off-arc movement does not touch the arc clock
    commit(
        game,
        {},
        Adjudication(milestone_updates=[MilestoneUpdate(milestone_id="m1", status="active")]),
    )
    assert game.last_arc_turn == 5


def test_pressure_curve_in_pacing_and_prompts(game):
    apply_director(
        game,
        DirectorTurn(
            candidates=[BeatCandidate(description="ultimatum", kind="complicate", pressure="high")]
        ),
    )
    assert "complicate/high" in P.pacing(game) and "LET THIS ONE BREATHE" in P.pacing(game).upper()
    action = PlayerAction(summary="x")
    assert "high pressure" in P.actor_user(game, "lucy", action)
    assert '"pressure": "high"' in P.adjudicator_user(game, action, {})
    assert "player_fit" in BeatCandidate.model_json_schema()["$defs"]["BeatScores"]["properties"]


def test_a_landed_beat_gets_a_second_turn_before_the_director(game):
    game.force_director = False
    game.turn = game.last_director_turn = game.last_advance_turn = game.last_arc_turn = 3
    apply_director(game, DirectorTurn(candidates=[BeatCandidate(description="b")]))
    game.beat_status = "landed"
    assert game.beat_turn == 3
    game.turn = 4
    assert director_reason(game, PlayerAction(summary="x")) == ""
    game.turn = 5
    assert director_reason(game, PlayerAction(summary="x")) == "previous beat landed"
    game.turn, game.beat_status = 4, "blocked"
    assert director_reason(game, PlayerAction(summary="x")) == "previous beat blocked"


def test_pacing_shows_the_chapter_pressure_and_flags_a_flat_curve(game):
    game.pressure_history = ["high", "low", *["medium"] * 5]
    game.chapter_first_beat = 1
    text = P.pacing(game)
    assert "Pressure of the beats this chapter: 1 low, 5 medium, 0 high" in text
    assert "THE PRESSURE HAS BEEN FLAT (5 medium beats in a row)" in text
    game.pressure_history.append("low")
    assert "FLAT" not in P.pacing(game)


def test_director_exits_take_effect_only_through_the_adjudicator(game):
    assert "PLANNED EXITS (director): Maine (maine)" in P.adjudicator_user(
        game, PlayerAction(summary="x"), {}, ["maine"]
    )
    commit(game, {}, Adjudication(), PlayerAction(summary="x"))
    assert "maine" in game.scene.present_character_ids  # the beat kept her on stage
    leave = Adjudication(scene_update=SceneUpdate(remove_present_ids=["maine"]))
    commit(game, {}, leave, PlayerAction(summary="x"))
    assert "maine" not in game.scene.present_character_ids
