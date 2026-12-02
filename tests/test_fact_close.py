"""TASK-072: the fact store closes what has ended. ``[facts] close`` off sends the chronicler's requests as before;
``"prompt"`` asks the chronicler for the ends of plans and times and gives the story's time; ``"scene"`` also asks, at
each scene's close, which open facts about its people, places and things its events show ended, and code closes
exactly the facts named, on the event that shows it, so a holder who missed that event keeps its version."""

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
PROMPT = FactsSettings(enabled=True, close="prompt")
SCENE_CLOSE = FactsSettings(enabled=True)  # the default: close = "scene"


def ctx_of(tmp_path, facts: FactsSettings) -> TurnContext:
    settings = Settings(paths=Paths.under(tmp_path), planner=PLANNER, writer=WRITER, facts=facts)
    return TurnContext(Models(Scripted(PLANNER, {}), Scripted(WRITER, {})), settings)


def closed(*items: tuple[int, int, str]) -> ClosedFacts:
    return ClosedFacts(
        closed=[ClosedFact.model_validate({"fact": f, "event": e, "how": h}) for f, e, h in items]
    )


# --- the switch ---------------------------------------------------------------------------------------------------


def test_off_builds_the_request_as_before_and_on_adds_the_ends_and_the_time(game):
    g = keyed(game)
    g.scene.time = "Late evening"
    off = F.build(g, F.turn_unit(g, 2))
    assert F.MORE_ENDS not in off.system and "The time now" not in off.user
    assert off.system == F.system_prompt()
    on = F.build(g, F.turn_unit(g, 2), close=True)
    assert (
        F.MORE_ENDS in on.system and "\n\nThe time now: Late evening\n\nEvents (turn 2" in on.user
    )
    assert on.user.replace("\n\nThe time now: Late evening", "") == off.user


def test_off_and_prompt_queue_no_closing_call(game, tmp_path):
    for facts in (OFF, PROMPT):
        game.facts_due.clear()
        record_lane.queue_turn(game, ctx_of(tmp_path, facts))
        record_lane.queue_scene(game, ctx_of(tmp_path, facts), 0)
        assert not [k for k in game.facts_due if k.startswith("c")]


def test_off_sends_the_old_prompt_in_play(game, tmp_path):
    play(game, tmp_path, [a_turn(close=True)], _json(PROMISED), facts=OFF)
    [st] = chronicle_steps(game)
    assert st.calls[0].messages[0]["content"].startswith(F.system_prompt() + "\n")


def test_prompt_asks_for_the_ends_and_makes_no_call_more(game, tmp_path):
    play(game, tmp_path, [a_turn(close=True)], _json(PROMISED), facts=PROMPT)
    [st] = chronicle_steps(game)
    assert F.MORE_ENDS in st.calls[0].messages[0]["content"]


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
        FactsSettings(enabled=True, close="turn")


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
