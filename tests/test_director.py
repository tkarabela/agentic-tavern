"""The director: when it runs, what it records, and the pacing clocks it reads."""

from agentic_tavern.game import prompts as P
from agentic_tavern.game.enums import BeatKind, FinaleMove
from agentic_tavern.game.llm_schemas import (
    Adjudication,
    BeatCandidate,
    DirectorTurn,
    MilestoneUpdate,
    PlayerAction,
    SceneUpdate,
)
from agentic_tavern.game.planner_checks import (
    adjudication_problems,
    director_problems,
    fix_director,
    fix_finale,
)
from agentic_tavern.game.stages.commit import commit
from agentic_tavern.game.stages.director import apply_director, director_reason
from agentic_tavern.game.state import Entry
from agentic_tavern.game.world import (
    arc_progress,
    behind_budget,
    chapter_end_offered,
    stale_milestones,
)
from agentic_tavern.models import (
    Milestone,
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


def test_what_code_can_see_drives_the_idle_clock(game):
    # TASK-030: story_moved is gone; a turn moves the story when something changes that code can see
    game.turn = 5
    commit(game, {}, Adjudication(turn_summary="They talk."))
    assert game.last_advance_turn == 0
    commit(game, {}, Adjudication(scene_update=SceneUpdate(location="the cellar")))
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


# --- chapter pacing (0.4.2; devel/docs/experiments/0.4.x-chapter-pacing.md) ---


def _four_milestones(game):
    game.arc.milestones = [Milestone(id=f"m{i}", title=f"Step {i}") for i in range(1, 5)]
    game.milestone_status = {f"m{i}": "pending" for i in range(1, 5)}


def test_the_finale_comes_when_only_the_climax_is_left(game):
    _four_milestones(game)
    game.turn = 5
    commit(
        game,
        {},
        Adjudication(milestone_updates=[MilestoneUpdate(milestone_id="m1", status="reached")]),
    )
    assert game.arc_state == "active" and arc_progress(game) == (1, 3)
    updates = [
        MilestoneUpdate(milestone_id="m2", status="reached"),
        MilestoneUpdate(milestone_id="m3", status="abandoned"),
    ]
    changes = commit(game, {}, Adjudication(milestone_updates=updates))
    assert game.arc_state == "finale" and game.milestone_status["m4"] == "pending"
    assert "before the climax" in changes.arc


def test_a_spent_budget_sends_the_chapter_to_its_finale(game):
    _four_milestones(game)
    game.turn = 39
    commit(game, {}, Adjudication(), chapter_turns=20)
    assert game.arc_state == "active"
    game.turn = 40
    changes = commit(game, {}, Adjudication(), chapter_turns=20)
    assert game.arc_state == "finale" and "budget spent" in changes.arc
    game.arc_state = "active"
    game.turn = 100
    commit(game, {}, Adjudication())  # no budget: no finale on time alone
    assert game.arc_state == "active"


def test_behind_budget_calls_the_director_and_shows_in_pacing(game):
    _four_milestones(game)
    game.force_director = False
    game.turn = game.last_advance_turn = game.last_arc_turn = 4
    game.last_director_turn = 1
    assert not behind_budget(game, 20)  # inside the first quarter of the budget
    game.turn = game.last_advance_turn = game.last_arc_turn = 6
    assert behind_budget(game, 20) and not behind_budget(game, 0)
    reason = director_reason(game, PlayerAction(summary="x"), 20)
    assert reason.startswith("the arc is behind its budget") and "0 of 3" in reason
    assert director_reason(game, PlayerAction(summary="x")) == ""  # no budget: no call
    text = P.pacing(game, 20)
    assert "Turns in this chapter: 6 of about 20" in text and "BEHIND ITS BUDGET" in text
    assert "the climax, m4" in text
    game.milestone_status["m1"] = "reached"
    assert not behind_budget(game, 20)


def test_a_milestone_in_view_too_long_is_flagged(game):
    _four_milestones(game)
    game.force_director = False
    game.turn = 2
    commit(
        game,
        {},
        Adjudication(milestone_updates=[MilestoneUpdate(milestone_id="m2", status="active")]),
    )
    assert game.milestone_active_since == {"m2": 2}
    game.turn = game.last_advance_turn = game.last_arc_turn = 8
    game.last_director_turn = 5
    assert stale_milestones(game)[0][0].id == "m2"
    assert director_reason(game, PlayerAction(summary="x")).startswith(
        "milestone m2 has been in view"
    )
    assert "MILESTONE m2 ('Step 2') HAS BEEN IN VIEW FOR 6 TURNS" in P.pacing(game)


def test_director_checks_milestone_ids_when_behind(game):
    _four_milestones(game)
    game.turn = 10
    off_arc = DirectorTurn(candidates=[BeatCandidate(description="a stroll")])
    assert director_problems(game, off_arc) == []  # no budget
    assert any("behind its chapter budget" in p for p in director_problems(game, off_arc, 20))
    on_arc = DirectorTurn(
        candidates=[BeatCandidate(description="the deal: step one", milestone_id="m1")]
    )
    assert director_problems(game, on_arc, 20) == []
    # a tag the beat does nothing for (0.4.x-phase0-final-run.md, Leo g31c t12)
    tagged = DirectorTurn(
        candidates=[BeatCandidate(description="she goes home", milestone_id="m1")]
    )
    assert any("nothing in it moves" in p for p in director_problems(game, tagged, 20))
    slow = PlayerAction(
        summary="x", ooc_note="slow down, let the scene breathe", ooc_request="steer"
    )
    assert director_problems(game, off_arc, 20, slow) == []  # the player asked to slow down
    dropping = DirectorTurn(
        candidates=[BeatCandidate(description="a stroll")],
        milestone_updates=[MilestoneUpdate(milestone_id="m3", status="abandoned")],
    )
    assert director_problems(game, dropping, 20) == []
    bad = DirectorTurn(candidates=[BeatCandidate(description="x", milestone_id="m9")])
    assert fix_director(game, bad) == ["dropped milestone ids that are not open milestones: m9"]
    assert bad.candidates[0].milestone_id == ""


def _tell(game, text):
    """A passage of prose the player has read."""
    n = len(game.transcript)
    game.transcript.append(
        Entry(id=n, seq=n, turn=game.turn, kind="prose", text=text, audience=["player"])
    )


def _in_finale(game, turn=10):
    """A four-milestone arc with only its climax (m4) left, the finale staged by the director."""
    _four_milestones(game)
    game.turn = turn
    updates = [MilestoneUpdate(milestone_id=f"m{i}", status="reached") for i in (1, 2, 3)]
    commit(game, {}, Adjudication(milestone_updates=updates))
    assert game.arc_state == "finale" and not game.finale_staged
    game.turn += 1
    apply_director(game, DirectorTurn(candidates=[BeatCandidate(description="it comes to a head")]))
    assert game.finale_staged


def test_the_chapter_ends_on_its_climax_not_on_a_scene_close(game):
    _in_finale(game)
    changes = commit(game, {}, Adjudication(scene_closed=True, scene_summary="They moved on."))
    assert game.arc_state == "finale" and "the finale goes on" in changes.arc
    game.turn += 3  # no cap on the finale's length
    reached = [MilestoneUpdate(milestone_id="m4", status="reached")]
    commit(game, {}, Adjudication(milestone_updates=reached, finale_outcome="She signs."))
    assert game.arc_state == "finale" and game.finale_ending == "She signs."
    game.turn += 1
    changes = commit(game, {}, Adjudication(scene_closed=True, scene_summary="Done."))
    assert game.arc_state == "awaiting_choice" and "finale scene closed" in changes.arc


def test_an_abandoned_climax_ends_the_chapter_too(game):
    _in_finale(game)
    abandoned = [MilestoneUpdate(milestone_id="m4", status="abandoned")]
    commit(
        game,
        {},
        Adjudication(milestone_updates=abandoned, scene_closed=True, scene_summary="She left."),
    )
    assert game.arc_state == "awaiting_choice" and game.finale_ending == "Step 4 (abandoned)"


def test_a_finale_beat_stays_in_the_present(game):
    _in_finale(game)
    stay = PlayerAction(summary="waits")
    skip = DirectorTurn(
        candidates=[
            BeatCandidate(description="three weeks on", skips_time=True, finale_move="stakes")
        ]
    )
    assert "skips_time" in director_problems(game, skip, 20, stay)[0]
    assert director_problems(game, skip, 20, PlayerAction(summary="goes", leaves_scene=True)) == []
    here = DirectorTurn(
        candidates=[BeatCandidate(description="the colonel comes out", finale_move="opposition")]
    )
    assert director_problems(game, here, 20, stay) == []
    game.arc_state = "active"  # outside the finale too, the cut is the player's to make
    assert any("skips_time" in p for p in director_problems(game, skip, 0, stay))
    rests = PlayerAction(summary="sleeps", lets_time_pass=True)
    assert not any("skips_time" in p for p in director_problems(game, skip, 0, rests))


def test_every_beat_of_an_open_finale_changes_something(game):
    _in_finale(game)
    stay = PlayerAction(summary="waits")
    again = DirectorTurn(candidates=[BeatCandidate(description="she asks again")])
    assert "changes nothing" in director_problems(game, again, 20, stay)[0]
    again.candidates[0].finale_move = FinaleMove.QUESTION  # already put in this scene
    assert "already been put" in director_problems(game, again, 20, stay)[0]
    again.candidates[0].finale_move = FinaleMove.CONSEQUENCE
    assert director_problems(game, again, 20, stay) == []
    # a beat that settles the question, or one after it is settled, need not escalate
    quiet = DirectorTurn(
        candidates=[BeatCandidate(description="it is over")],
        milestone_updates=[MilestoneUpdate(milestone_id="m4", status="abandoned")],
    )
    assert director_problems(game, quiet, 20, stay) == []
    # the director does not sit out an open finale
    game.force_director, game.beat_status = False, "in_progress"
    game.last_director_turn = game.last_advance_turn = game.turn
    game.turn += 2
    assert "still open" in director_reason(game, stay)
    game.milestone_status["m4"] = "reached"
    assert director_reason(game, stay) == ""


def test_the_off_arc_trigger_rests_in_the_finale(game):
    _in_finale(game)
    game.force_director, game.beat_status = False, "in_progress"
    game.last_arc_turn = game.turn - 20
    game.last_director_turn = game.last_advance_turn = game.turn - 1
    assert director_reason(game, PlayerAction(summary="x")) == ""
    assert "OWN PATH" not in P.pacing(game, 20)


def test_the_player_gets_a_turn_after_the_climax(game):
    _in_finale(game)
    stay = PlayerAction(summary="signs")
    game.turn += 1
    settled = Adjudication(
        milestone_updates=[MilestoneUpdate(milestone_id="m4", status="reached")],
        finale_outcome="She signs.",
        scene_closed=True,
        scene_summary="Done.",
    )
    assert "act on the outcome" in adjudication_problems(game, {}, settled, stay)[0]
    assert fix_finale(game, settled, stay) and not settled.scene_closed
    commit(game, {}, settled)
    assert game.arc_state == "finale" and game.climax_resolved_turn == game.turn
    game.turn += 1
    closing = Adjudication(scene_closed=True, scene_summary="Done.")
    leaves = PlayerAction(summary="walks out", leaves_scene=True)
    assert adjudication_problems(game, {}, closing, leaves) == []
    assert not fix_finale(game, closing, leaves)
    commit(game, {}, closing)
    assert game.arc_state == "awaiting_choice" and game.finale_ending == "She signs."


def test_a_player_who_leaves_may_close_the_chapter_at_once(game):
    _in_finale(game)
    settled = Adjudication(
        milestone_updates=[MilestoneUpdate(milestone_id="m4", status="abandoned")],
        scene_closed=True,
    )
    leaves = PlayerAction(summary="walks out", leaves_scene=True)
    assert adjudication_problems(game, {}, settled, leaves) == []
    assert not fix_finale(game, settled, leaves) and settled.scene_closed


def test_only_a_plain_answer_settles_the_question(game):
    _in_finale(game)
    stay = PlayerAction(summary="asks for time")
    game.turn += 1
    later = Adjudication(finale_answer="deferred")  # recorded, never counted: no hidden clock
    assert adjudication_problems(game, {}, later, stay) == []
    commit(game, {}, later)
    game.turn += 1
    assert adjudication_problems(game, {}, later, stay) == []
    decided = Adjudication(finale_answer="decided")
    assert "left open" in adjudication_problems(game, {}, decided, stay)[0]
    decided.milestone_updates = [MilestoneUpdate(milestone_id="m4", status="reached")]
    assert adjudication_problems(game, {}, decided, stay) == []


def test_the_chapters_end_is_the_players_to_take(game):
    _in_finale(game)
    assert not chapter_end_offered(game)
    stay = PlayerAction(summary="pours the tea")
    game.turn += 1
    commit(
        game,
        {},
        Adjudication(milestone_updates=[MilestoneUpdate(milestone_id="m4", status="reached")]),
    )
    assert chapter_end_offered(game)
    assert "theirs to take" in P.finale_note(game, stay)
    for _ in range(
        3
    ):  # the scene plays on for as long as the player likes: the engine never closes it
        game.turn += 1
        closing = Adjudication(scene_closed=True, scene_summary="Done.")
        assert "player's to take" in adjudication_problems(game, {}, closing, stay)[0]
        assert fix_finale(game, closing, stay) and not closing.scene_closed
        commit(game, {}, closing)
        assert game.arc_state == "finale" and chapter_end_offered(game)
    closing = Adjudication(scene_closed=True, scene_summary="Done.")
    for theirs in (
        PlayerAction(summary="walks out", leaves_scene=True),
        PlayerAction(summary="sleeps", lets_time_pass=True),
    ):
        assert adjudication_problems(game, {}, closing, theirs) == []
        assert not fix_finale(game, closing, theirs)
    commit(game, {}, closing)
    assert game.arc_state == "awaiting_choice" and not chapter_end_offered(game)


def test_a_demand_is_not_restated_in_the_finale(game):
    # TASK-022: the rule is shown on every turn (it was shown only between director beats of an open finale)
    _in_finale(game)
    cid = game.base.characters[0].id
    game.actor_directions = {cid: "make them sign now"}
    action = PlayerAction(summary="asks what the clause means")
    game.last_director_turn = game.turn
    assert "ALREADY BEEN SAID" in P.actor_user(game, cid, action)
    game.turn += 1
    assert "ALREADY BEEN SAID" in P.actor_user(game, cid, action)
    game.milestone_status["m4"] = "reached"
    assert "ALREADY BEEN SAID" in P.actor_user(game, cid, action)


def test_facts_alone_do_not_press_the_question(game):
    _in_finale(game)
    stay = PlayerAction(summary="asks")
    fact = DirectorTurn(
        candidates=[BeatCandidate(description="a new clause", finale_move="stakes")]
    )
    assert director_problems(game, fact, 20, stay) == []
    game.turn += 2
    apply_director(game, fact)
    assert "so did the last one" in director_problems(game, fact, 20, stay)[0]
    fact.candidates[0].finale_move = FinaleMove.OPPOSITION
    assert director_problems(game, fact, 20, stay) == []


def test_time_passes_when_the_player_waits(game):
    _in_finale(game)
    game.force_director, game.beat_status = False, "in_progress"
    game.last_director_turn = game.last_advance_turn = game.turn
    waits = PlayerAction(summary="waits for dawn", lets_time_pass=True)
    assert "time passes" in director_reason(game, waits)
    assert "CHOSEN TO WAIT" in P.finale_note(game, waits)
    dawn = DirectorTurn(
        candidates=[
            BeatCandidate(description="first light", skips_time=True, finale_move="consequence")
        ]
    )
    assert director_problems(game, dawn, 20, waits) == []
    assert "skips_time" in director_problems(game, dawn, 20, PlayerAction(summary="asks"))[0]
    closing = Adjudication(scene_closed=True, scene_summary="The night passed.")
    assert adjudication_problems(game, {}, closing, waits) == []


def test_the_finale_scene_closes_only_for_the_player_or_the_climax(game):
    _in_finale(game)
    stay = PlayerAction(summary="waits")
    closing = Adjudication(scene_closed=True, scene_summary="Dawn.")
    assert "scene_closed" in adjudication_problems(game, {}, closing, stay)[0]
    assert (
        adjudication_problems(game, {}, closing, PlayerAction(summary="x", leaves_scene=True)) == []
    )
    asked = PlayerAction(summary="x", ooc_request="skip_time")
    assert adjudication_problems(game, {}, closing, asked) == []
    closing.milestone_updates = [MilestoneUpdate(milestone_id="m4", status="reached")]
    closing.scene_closed = (
        False  # the climax is settled: no complaint (the scene closes a turn later)
    )
    assert adjudication_problems(game, {}, closing, stay) == []
    early = Adjudication(finale_outcome="It is over.")
    assert "finale_outcome" in adjudication_problems(game, {}, early, stay)[0]


def test_the_director_restages_a_climax_once_per_scene(game):
    _four_milestones(game)
    game.turn = 10
    updates = [MilestoneUpdate(milestone_id=f"m{i}", status="reached") for i in (1, 2, 3)]
    commit(game, {}, Adjudication(milestone_updates=updates))
    top = game.arc.milestones[-1]
    top.completion_condition = "The group plays the opening stage in three weeks."
    game.turn = 11
    restaged = DirectorTurn(
        candidates=[BeatCandidate(description="the promoter calls")],
        finale_climax="The group answers the promoter's offer on the phone, tonight.",
    )
    apply_director(game, restaged)
    assert top.completion_condition.endswith("tonight.")
    # the player answers on a later turn: the turn that brings the climax to them cannot also reach it
    reached = Adjudication(milestone_updates=[MilestoneUpdate(milestone_id="m4", status="reached")])
    assert "not answered it yet" in adjudication_problems(game, {}, reached)[0]
    game.turn = 12
    assert adjudication_problems(game, {}, reached) == []
    restaged.finale_climax = (
        "The promoter gives up and leaves."  # no moving the goalposts in the same scene
    )
    apply_director(game, restaged)
    assert top.completion_condition.endswith("tonight.")
    # the player carries the question into a new scene: it may be re-framed there, once
    commit(
        game,
        {},
        Adjudication(scene_closed=True, scene_summary="They drove home."),
        PlayerAction(summary="drives home", leaves_scene=True),
    )
    game.turn = 13
    assert "ELSEWHERE" in P.finale_note(game)
    restaged.finale_climax = "The group answers the promoter at their door."
    apply_director(game, restaged)
    assert top.completion_condition.endswith("door.") and game.climax_restaged_turn == 13
    assert "ELSEWHERE" not in P.finale_note(game)
    restaged.finale_climax = "Something else."
    game.turn = 14
    apply_director(game, restaged)
    assert top.completion_condition.endswith("door.")


def test_the_finale_lifts_the_pacing_limits(game):
    _in_finale(game)
    game.pressure_history.append("high")
    game.scene_start_turn = game.turn - 12
    pacing = P.pacing(game, 20)
    assert "THE CHAPTER IS IN ITS FINALE" in pacing
    assert (
        "soft limit" not in pacing
        and "RUN LONG" not in pacing
        and "let this one breathe" not in pacing
    )
    note = P.finale_note(game)
    assert "m4 'Step 4'" in note and "STILL OPEN" in note
    game.milestone_status["m4"] = "reached"
    assert "CLIMAX IS RESOLVED" in P.finale_note(game)


def test_the_climax_is_re_framed_when_the_player_walks_on_within_the_scene(game):
    _in_finale(game)
    game.scene.location = "the corner stone"
    commit(game, {}, Adjudication())
    assert game.climax_location == "the corner stone" and not P.finale_note(game).count("ELSEWHERE")
    game.turn += 1
    commit(game, {}, Adjudication(scene_update=SceneUpdate(location="the grove's edge")))
    assert "ELSEWHERE" in P.finale_note(
        game
    )  # same scene, another place: the condition may be re-framed
    game.turn += 1
    reframed = DirectorTurn(
        candidates=[
            BeatCandidate(description="the herald crosses the cord", finale_move="question")
        ],
        finale_climax="Does Mira close the ring with her own hand, or carry Venn's roll out to the Court?",
        finale_answers=["close the ring", "carry the roll out"],
        finale_asker_id="lucy",
    )
    assert any("never been shown" in p for p in director_problems(game, reframed))
    _tell(game, "Mira holds Venn's roll; the Court's herald waits.")
    assert director_problems(game, reframed) == []
    apply_director(game, reframed)
    assert game.climax_answers == ["close the ring", "carry the roll out"]
    commit(game, {}, Adjudication())
    assert game.climax_location == "the grove's edge" and "ELSEWHERE" not in P.finale_note(game)
    assert "the answers put: close the ring; carry the roll out" in P.finale_note(game)


def test_a_restaged_climax_is_a_decision_between_acts(game):
    _four_milestones(game)
    game.turn = 10
    updates = [MilestoneUpdate(milestone_id=f"m{i}", status="reached") for i in (1, 2, 3)]
    commit(game, {}, Adjudication(milestone_updates=updates))
    game.turn = 11
    _tell(game, "Mira kneels at the corner. Tobias waits by suite 512; the boat sounds below.")
    stage = DirectorTurn(
        candidates=[BeatCandidate(description="the stroke waits", finale_move="question")],
        finale_climax="Does Mira close the corner with her own hand, or leave the line open?",
        finale_asker_id="lucy",
    )
    problems = director_problems(game, stage)
    assert any("no act" in p for p in problems) and any("finale_answers" in p for p in problems)
    stage.finale_climax = "Does Mira close the corner with her own hand, or carry the survey out?"
    stage.finale_answers = ["close the corner", "do nothing"]
    assert ["no act" in p for p in director_problems(game, stage)] == [True]
    stage.finale_answers = ["close the corner", "carry the survey out"]
    assert director_problems(game, stage) == []
    walking = PlayerAction(summary="Tobias walks into suite 512", physical_actions=["goes in"])
    stage.finale_climax = "Will Tobias go into suite 512 or turn back to the boat?"
    stage.finale_answers = ["go into suite 512", "turn back to the boat"]
    # the word check for an answer already being given was dropped (it never fired in the fifth finale run); going
    # in is a step towards the decision, not an answer (TASK-002.2)
    assert [
        "a step towards the decision" in p for p in director_problems(game, stage, action=walking)
    ] == [True]
    stage.finale_answers = ["take the colonel's offer", "turn back to the boat"]
    assert director_problems(game, stage, action=walking) == []
    stage.finale_climax = ""  # left as it stands: nothing to check
    assert director_problems(game, stage, action=walking) == []


def test_the_staged_question_is_the_players_own_and_spoken(game):
    """TASK-002: answers are the player's own acts on what they know, someone present says them, and the director is
    told which milestones are settled."""
    _four_milestones(game)
    game.turn = 10
    updates = [MilestoneUpdate(milestone_id=f"m{i}", status="reached") for i in (1, 2, 3)]
    commit(game, {}, Adjudication(milestone_updates=updates))
    assert "ALREADY SETTLED" in P.finale_note(game) and "- m2 'Step 2'" in P.finale_note(game)
    assert "m4 'Step 4'" not in P.finale_note(game).split("ALREADY SETTLED")[1]
    game.turn = 11
    _tell(game, "Lucy Kushinada holds out the shard. Maine watches the door.")
    stage = DirectorTurn(
        candidates=[BeatCandidate(description="Lucy asks", finale_move="question")],
        finale_climax="Does Kael take the shard from Lucy, or refuse it?",
        finale_answers=["take the shard", "refuse it and Maine burns the bar"],
    )
    problems = director_problems(game, stage)
    assert any("another character's decision" in p for p in problems)
    assert any("finale_asker_id" in p for p in problems)
    stage.finale_answers = ["take the shard", "let Lucy decide it"]
    assert any("another character's decision" in p for p in director_problems(game, stage))
    stage.finale_answers = ["take the shard", "refuse it aloud"]
    stage.finale_climax = "Does Kael take the shard and its 212 sleepers from Lucy, or refuse it?"
    stage.finale_asker_id = "kiwi"  # not present
    problems = director_problems(game, stage)
    assert any("never been shown" in p and "212" in p for p in problems)
    assert any("finale_asker_id" in p for p in problems)
    stage.finale_climax = "Does Kael take the shard from Lucy, or refuse it?"
    stage.finale_asker_id = "lucy"
    assert director_problems(game, stage) == []
    apply_director(game, stage)
    assert "put the choice to Kael" in game.actor_directions["lucy"]
    assert "take the shard; refuse it aloud" in game.actor_directions["lucy"]
    assert "puts the choice to Kael aloud" in game.current_beat.description


def test_after_the_question_is_put_a_beat_raises_its_price_not_a_discovery(game):
    _in_finale(game)
    game.turn += 2
    surprise = DirectorTurn(
        candidates=[
            BeatCandidate(description="a roll in the cairn", kind="surprise", finale_move="stakes")
        ]
    )
    assert "is a surprise" in director_problems(game, surprise)[0]
    surprise.candidates[0].kind = BeatKind.COMPLICATE
    assert director_problems(game, surprise) == []


def test_the_answer_and_outcome_are_given_once(game):
    _in_finale(game)
    game.turn += 1
    reached = [MilestoneUpdate(milestone_id="m4", status="reached")]
    settle = Adjudication(
        milestone_updates=reached, finale_answer="decided", finale_outcome="She signs."
    )
    assert fix_finale(game, settle) == []
    commit(game, {}, settle)
    game.turn += 1
    again = Adjudication(finale_answer="decided", finale_outcome="She signs it twice.")
    assert "cleared" in fix_finale(game, again)[0]
    assert again.finale_answer == "none" and not again.finale_outcome
    commit(game, {}, Adjudication(finale_outcome="She signs it twice."))
    assert game.finale_ending == "She signs."


def test_a_step_answer_left_after_the_retry_is_dropped(game):
    """EXP-032: on Gemma a step answer got through and the answer read matched the player's words to it."""
    _in_finale(game)
    d = DirectorTurn(
        candidates=[BeatCandidate(description="the colonel waits", finale_move="question")],
        finale_climax="Will Kael hand over the secrets now?",
        finale_answers=[
            "Hand over the secrets",
            "Refuse the deal",
            "Try to negotiate a different price",
        ],
    )
    assert fix_director(game, d) == [
        "dropped staged answers that are steps: Try to negotiate a different price"
    ]
    assert d.finale_answers == ["Hand over the secrets", "Refuse the deal"]
    d.finale_answers = ["Guide them to the hidden space", "Push them away from the wall"]
    assert fix_director(game, d) == []  # one act would be left: the check, not the repair
    assert d.finale_answers == ["Guide them to the hidden space", "Push them away from the wall"]


def test_an_outcome_does_not_leave_a_settled_question_open(game):
    from agentic_tavern.game.llm_schemas import ChapterOutcome
    from agentic_tavern.game.planner_checks import outcome_problems

    _in_finale(game)
    left = ChapterOutcome(outcome="The question was left open.")
    assert outcome_problems(game, left) == []  # not settled: it may well be open
    game.climax_resolved_turn = game.turn
    assert "settled on turn" in outcome_problems(game, left)[0]
    assert outcome_problems(game, ChapterOutcome(outcome="Kael refused the colonel's deal.")) == []
