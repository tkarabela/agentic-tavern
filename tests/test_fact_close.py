"""TASK-072: the fact store closes what has ended. ``[facts] close`` off makes no call more and closes as before;
``"scene"`` asks, at each scene's close, which open facts about its people, places and things its events show ended,
puts an ending of the kinds that call often gets wrong to a second call, and code closes exactly the facts named, on
the event that shows it, so a holder who missed that event keeps its version."""

from agentic_tavern.game import budget as B
from agentic_tavern.game import facts as F
from agentic_tavern.game import record_lane
from agentic_tavern.game.context import TurnContext
from agentic_tavern.game.llm_schemas import ChronicleFacts, ClosedFact, ClosedFacts
from agentic_tavern.llm.models import Models
from agentic_tavern.models import PLAYER_ID
from agentic_tavern.settings import FactsSettings, Paths, Settings
from tests.test_facts import (
    KAEL,
    KEY,
    LUCY,
    MAINE,
    PROMISED,
    _json,
    a_turn,
    chronicle,
    chronicle_steps,
    event,
    fact,
    keyed,
    play,
)
from tests.test_replay import PLANNER, WRITER, Scripted

OFF = FactsSettings(enabled=True, close="off")
SCENE_CLOSE = FactsSettings(enabled=True)  # the default: close = "scene"


def ctx_of(tmp_path, facts: FactsSettings) -> TurnContext:
    settings = Settings(paths=Paths.under(tmp_path), planner=PLANNER, writer=WRITER, facts=facts)
    return TurnContext(Models(Scripted(PLANNER, {}), Scripted(WRITER, {})), settings)


def closed(*items: tuple[int, int, str]) -> ClosedFacts:
    return ClosedFacts(
        closed=[ClosedFact.model_validate({"fact": f, "event": e, "how": h}) for f, e, h in items]
    )


# --- the switch ---------------------------------------------------------------------------------------------------


def test_the_chroniclers_request_is_the_same_on_and_off(game):
    g = keyed(game)
    g.scene.time = "Late evening"
    off, on = F.build(g, F.turn_unit(g, 2)), F.build(g, F.turn_unit(g, 2), close=True)
    assert (on.system, on.user) == (off.system, off.user) and (on.close, off.close) == (True, False)


def test_off_queues_no_closing_call(game, tmp_path):
    record_lane.queue_turn(game, ctx_of(tmp_path, OFF))
    record_lane.queue_scene(game, ctx_of(tmp_path, OFF), 0)
    assert not [k for k in game.facts_due if k.startswith("c")]


def test_off_sends_the_old_prompt_and_makes_no_call_more(game, tmp_path):
    play(game, tmp_path, [a_turn(close=True)], _json(PROMISED), facts=OFF)
    [st] = chronicle_steps(game)
    assert st.calls[0].messages[0]["content"].startswith(F.system_prompt() + "\n")


# --- the closing call ---------------------------------------------------------------------------------------------


def test_at_a_scene_close_the_closing_call_follows_the_turns_facts_and_ends_what_it_names(
    game, tmp_path
):
    play(
        game,
        tmp_path,
        [a_turn(close=False), a_turn(close=True)],
        _json(PROMISED, ChronicleFacts(), closed((1, 2, "kept"))),
        facts=SCENE_CLOSE,
    )
    steps = chronicle_steps(game)
    assert [s.name for s in steps] == ["chronicle:t1", "chronicle:t2", "chronicle:c0"]
    sent = steps[2].calls[0].messages
    assert sent[0]["content"].startswith(F.CLOSE_SYSTEM + "\n")
    assert "Facts still marked as standing:\n1. " in sent[1]["content"]
    assert "the shard by midnight (since turn 1)" in sent[1]["content"]
    assert "Events (scene 1, turns 1 to 2):\n1. [turn 1" in sent[1]["content"]
    promise, end = game.facts
    assert (end.kind, end.event_id, end.subject_id, end.predicate, end.object_id) == (
        "ends",
        "T2.1",
        "lucy",
        "promised",
        PLAYER_ID,
    )
    assert (promise.valid_to, promise.closed_by) == (2, end.id)
    assert end.text == f"no longer: {promise.text}"
    data = steps[2].data
    assert data["asked"] == [promise.id]
    assert data["ended"] == [{"fact": promise.id, "event": "T2.1", "how": "kept"}]
    assert F.open_facts(game) == [] and game.facts_due == []


def test_a_holder_who_missed_the_ending_event_keeps_its_version(game):
    g = keyed(game)
    chronicle(g, 1, fact("promised", LUCY, obj=KAEL, value="the key by midnight"))
    req = F.build_close(g, F.scene_unit(g, 0))
    F.apply_close(g, req, closed((1, 2, "kept")))
    # Kiwi saw only turn 1: the promise stands for it
    assert [(h.fact.predicate, h.status) for h in F.held_facts(g, "kiwi")] == [
        ("promised", "outdated")
    ]
    assert [h.status for h in F.held_facts(g, "maine")] == ["past"]


def test_only_open_facts_that_can_end_and_touch_the_scene_are_asked_claims_as_said(game):
    g = keyed(game)
    chronicle(
        g,
        1,
        fact("promised", LUCY, obj=KAEL, value="the key by midnight"),
        fact("name", LUCY, value="Lucy"),
        fact("goal", LUCY, value="leave town", kind="claim", speaker=LUCY),
        fact("held_by", KEY, obj=LUCY),
    )
    event(g, "T1.9", "far away, the porter takes the night off", ["porter"], turn=1, scene=1)
    chronicle(
        g, 1, fact("goal", 5, value="keep the bar open")
    )  # the bar, a place not in scene 0's events
    asked = F.build_close(g, F.scene_unit(g, 0)).facts
    assert [(f.predicate, f.kind, f.subject_id) for f in asked] == [
        ("promised", "established", "lucy"),
        ("goal", "claim", "lucy"),
        ("held_by", "established", "i9"),
    ]
    user = F.build_close(g, F.scene_unit(g, 0)).user
    assert "2. Lucy Kushinada goal: leave town (said by Lucy Kushinada, since turn 1)" in user


def test_what_cannot_hold_is_refused(game):
    g = keyed(game)
    chronicle(g, 2, fact("agreed", LUCY, obj=KAEL, value="the key, for forty"))
    event(g, "T3.1", "Kael pays Lucy forty for the key", ["lucy", PLAYER_ID], turn=3)
    req = F.build_close(g, F.scene_unit(g, 0))
    assert [e.id for e in req.unit.events] == ["T1.1", "T2.1", "T3.1"]
    added, _, refused = F.apply_close(
        g,
        req,
        closed((2, 3, "done"), (1, 7, "done"), (1, 1, "done"), (1, 2, "done")),
    )
    assert added == []
    assert [r.reason for r in refused] == [
        "fact 2 is not in the list",
        "event 7 is not in the list",
        "event 1 is not after the event fact 1 was recorded from",
        "event 2 is not after the event fact 1 was recorded from",
    ]
    [end], _, refused = F.apply_close(g, req, closed((1, 3, "done"), (1, 3, "done")))
    assert end.event_id == "T3.1"
    assert [r.reason for r in refused] == ["fact 1 is given twice"]


def test_a_refusal_is_shown_to_a_retry(game, tmp_path):
    play(
        game,
        tmp_path,
        [a_turn(close=False), a_turn(close=True)],
        _json(PROMISED, ChronicleFacts(), closed((1, 9, "kept")), closed((1, 2, "kept"))),
    )
    st = chronicle_steps(game)[-1]
    assert len(st.calls) == 2
    assert "event 9 is not in the list" in st.calls[1].messages[-1]["content"]
    assert [e["event"] for e in st.data["ended"]] == ["T2.1"] and game.refused_facts == []


def test_nothing_to_ask_makes_no_call(game, tmp_path):
    play(game, tmp_path, [a_turn(close=True)], _json(ChronicleFacts()))
    assert [s.name for s in chronicle_steps(game)] == ["chronicle:t1"]


def test_at_scene_cadence_the_closing_call_follows_the_scenes_own(game, tmp_path):
    play(
        game,
        tmp_path,
        [a_turn(close=False), a_turn(close=True)],
        _json(PROMISED, closed((1, 2, "kept"))),
        facts=FactsSettings(enabled=True, cadence="scene"),
    )
    assert [s.name for s in chronicle_steps(game)] == ["chronicle:s0", "chronicle:c0"]
    assert game.facts[0].closed_by == game.facts[1].id
    assert game.record_due == [] and game.facts_due == []


def test_the_setting_is_checked():
    import pytest

    with pytest.raises(ValueError, match="close must be one of"):
        FactsSettings(enabled=True, close="prompt")


# --- an end closes the fact it names -----------------------------------------------------------------------------


def two_goals(game):
    g = keyed(game)
    chronicle(
        g, 1, fact("goal", LUCY, value="find the brass key"), fact("goal", LUCY, value="leave town")
    )
    return g


def ends_goal(g, value: str, *, close: bool):
    req = F.build(g, F.turn_unit(g, 2), close=close)
    end = fact("goal", LUCY, value=value, ends=True)
    return F.apply(g, req, ChronicleFacts(facts=[end]))


def test_on_an_end_on_a_multi_valued_predicate_closes_only_the_fact_its_value_names(game):
    g = two_goals(game)
    [end], refused = ends_goal(g, "has found the brass key", close=True)
    assert refused == []
    assert [(f.value, f.closed_by) for f in g.facts[:2]] == [
        ("find the brass key", end.id),
        ("leave town", ""),
    ]


def test_on_an_end_that_names_none_of_several_is_refused(game):
    g = two_goals(game)
    added, refused = ends_goal(g, "done", close=True)
    assert added == [] and refused[0].reason.startswith("ends: more than one fact")
    assert all(f.valid_to is None for f in g.facts)


def test_off_an_end_closes_every_open_fact_it_matches_as_before(game):
    g = two_goals(game)
    [end], _ = ends_goal(g, "done", close=False)
    assert [f.closed_by for f in g.facts[:2]] == [end.id, end.id]


# --- the check of the endings the closing call often gets wrong ---------------------------------------------------


def checks(*items: tuple[int, bool]):
    from agentic_tavern.game.llm_schemas import FactCheck, FactChecks

    return FactChecks(checks=[FactCheck(fact=f, stands=s) for f, s in items])


TWO_TURNS = [a_turn(close=False), a_turn(close=True)]


def test_a_checked_ending_is_closed_only_when_the_check_confirms_it(game, tmp_path):
    play(
        game,
        tmp_path,
        TWO_TURNS,
        _json(PROMISED, ChronicleFacts(), closed((1, 2, "moved")), checks((1, False))),
    )
    [st] = [s for s in chronicle_steps(game) if s.name == "chronicle:c0"]
    assert [c.label for c in st.calls] == ["facts ended: scene 1", "facts ended, checked: scene 1"]
    sent = st.calls[1].messages
    assert sent[0]["content"].startswith(F.CHECK_SYSTEM + "\n")
    assert sent[1]["content"].startswith("Facts:\n1. ") and "moved" not in sent[1]["content"]
    assert st.data["ended"][0]["how"] == "moved" and st.data["unconfirmed"] == []
    assert F.open_facts(game) == []


def test_a_checked_ending_the_check_says_still_stands_is_not_closed(game, tmp_path):
    play(
        game,
        tmp_path,
        TWO_TURNS,
        _json(PROMISED, ChronicleFacts(), closed((1, 2, "over")), checks((1, True))),
    )
    [st] = [s for s in chronicle_steps(game) if s.name == "chronicle:c0"]
    assert st.data["ended"] == []
    assert st.data["unconfirmed"] == [{"fact": game.facts[0].id, "event": "T2.1", "how": "over"}]
    assert [f.id for f in F.open_facts(game)] == [game.facts[0].id]


def test_a_fact_the_check_leaves_out_stands(game, tmp_path):
    play(
        game,
        tmp_path,
        TWO_TURNS,
        _json(PROMISED, ChronicleFacts(), closed((1, 2, "passed")), checks()),
    )
    assert len(F.open_facts(game)) == 1


def test_a_sure_ending_is_not_checked(game, tmp_path):
    play(game, tmp_path, TWO_TURNS, _json(PROMISED, ChronicleFacts(), closed((1, 2, "kept"))))
    [st] = [s for s in chronicle_steps(game) if s.name == "chronicle:c0"]
    assert len(st.calls) == 1 and F.open_facts(game) == []


def test_a_failed_check_closes_none_of_the_checked(game, tmp_path):
    play(
        game,
        tmp_path,
        TWO_TURNS,
        [*_json(PROMISED, ChronicleFacts(), closed((1, 2, "moved"))), "no", "no", "no"],
    )
    [st] = [s for s in chronicle_steps(game) if s.name == "chronicle:c0"]
    assert st.data["error"].startswith("check: ") and len(F.open_facts(game)) == 1


def test_the_closing_and_check_calls_name_a_thing_without_its_state(game):
    g = keyed(game)
    next(e for e in g.entities if e.id == "i9").name = "the brass key, face up on the bar"
    chronicle(g, 1, fact("held_by", KEY, obj=LUCY))
    req = F.build_close(g, F.scene_unit(g, 0))
    assert "1. the brass key held_by Lucy Kushinada (since turn 1)" in req.user
    assert F.bare("the writ, wax broken") == "the writ" and F.bare("a lamp") == "a lamp"


# --- TASK-080: the close call's list under a ceiling -----------------------------------------------------------------


def test_the_close_call_lists_its_facts_within_a_ceiling_those_about_who_acts_first(
    game, monkeypatch
):
    g = keyed(game)
    chronicle(g, 1, fact("goal", MAINE, value="get the last train home before the storm"))
    chronicle(
        g,
        2,
        *(fact("promised", LUCY, obj=KAEL, value=f"the {w} errand by noon") for w in "abcdefgh"),
    )
    event(g, "T3.1", "Lucy runs her errands", ["lucy", "maine", PLAYER_ID], turn=3)
    whole = F.build_close(g, F.scene_unit(g, 0))
    assert len(whole.facts) == 9 and "not listed" not in whole.user  # under the ceiling: every fact
    lucy = next(line for line in whole.user.splitlines() if "the a errand" in line).split(". ", 1)[
        1
    ]
    # Lucy acts in the scene's events and Maine only saw them: within six of Lucy's lines, his goal is left out
    # first, then the oldest of hers
    monkeypatch.setattr(F, "CLOSE_FACTS_TOKENS", 6 * (B.tokens(lucy) + 1))
    req = F.build_close(g, F.scene_unit(g, 0))
    assert [f.value for f in req.facts] == [f"the {w} errand by noon" for w in "cdefgh"]
    assert "(and 3 more, older or about others, not listed)" in req.user
    listed = req.user.split("\n\n")[0].splitlines()[1:]  # the facts' part, numbered anew
    assert [line[:3] for line in listed[:-1]] == [f"{i}. " for i in range(1, 7)]
    F.apply_close(g, req, closed((1, 3, "kept")))  # the answer numbers the list it was shown
    assert req.facts[0].valid_to == 3
    assert [f.value for f in F.open_facts(g) if f.subject_id != "lucy"] == [
        "get the last train home before the storm"
    ]  # left out, it stands, for a later close


def test_the_facts_recorded_in_the_closing_scene_rank_before_older_ones(game):
    """TASK-080: most of what a close ends was recorded in the scene itself or just before it, so the facts of the
    scene, or of its last CLOSE_RECENT_TURNS turns when it was shorter, go first, whoever they are about; an older
    fact about who acts in the scene comes after them."""
    g = keyed(game)
    chronicle(g, 1, fact("promised", LUCY, obj=KAEL, value="the key by midnight"))
    late = 2 + F.CLOSE_RECENT_TURNS
    event(g, "T9.1", "Maine says he is tired of the bar", ["maine", PLAYER_ID], turn=late - 1)
    g.turn = late - 1
    chronicle(g, late - 1, fact("goal", MAINE, value="get the last train home"))
    event(
        g,
        "T30.1",
        "Lucy pours Maine a drink at the bar",
        ["lucy", "maine", PLAYER_ID],
        turn=late,
        scene=1,
    )
    g.turn = late
    chronicle(g, late, fact("agreed", MAINE, obj=LUCY, value="one more drink"))
    unit = F.scene_unit(g, 1)
    ranks = {f.value: r for f, r in F.close_ranked(g, unit, F.can_end(g, unit))}
    # the scene's own fact and the one of the turn before it (a one-turn scene) rank before Lucy's older promise
    assert ranks["one more drink"] < ranks["the key by midnight"]
    assert ranks["get the last train home"] < ranks["the key by midnight"]
