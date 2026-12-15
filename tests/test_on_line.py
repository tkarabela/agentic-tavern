"""TASK-122: a voice on the line is not in the room. A person heard through a call, a hail or the comm is present and
marked as on the line: set by the director or the adjudicator, turned into an arrival by an entry, ended when they
leave or the chapter's scene replaces this one, and shown apart to every role (their own actor is told they are not
here)."""

import asyncio

from agentic_tavern import replay as R
from agentic_tavern.game import handoff as H
from agentic_tavern.game import on_line as OL
from agentic_tavern.game import prompts as P
from agentic_tavern.game import story
from agentic_tavern.game import writer as W
from agentic_tavern.game.context import TurnContext
from agentic_tavern.game.entities import place_of, set_place
from agentic_tavern.game.enums import ArcState, FinaleMove
from agentic_tavern.game.llm_schemas import (
    ActorDirection,
    ActorProposal,
    Adjudication,
    BeatCandidate,
    DirectorTurn,
    Moment,
    OnLine,
    PlayerAction,
    SceneUpdate,
)
from agentic_tavern.game.planner_checks import (
    adjudication_problems,
    director_problems,
    place_problems,
)
from agentic_tavern.game.stages.commit import commit
from agentic_tavern.game.stages.director import apply_director
from agentic_tavern.game.state import LastAction
from agentic_tavern.game.turn import run_turn
from agentic_tavern.llm.models import Models
from tests.fakes import sheet
from tests.test_handoff import chapter_two
from tests.test_replay import PLANNER, WRITER, Scripted, _json, play, saved

ACTION = PlayerAction(summary="Kael waits", observable_by_npcs="Kael waits.")
DOCKS = "on the phone from the docks"


def _director(**kw) -> DirectorTurn:
    return DirectorTurn(candidates=[BeatCandidate(description="Kiwi calls from the docks")], **kw)


def _kiwi_calls(game) -> set[str]:
    urgent, *_ = apply_director(
        game, _director(on_line=[OnLine(character_id="Kiwi", how=f"  {DOCKS} ")]), ACTION
    )
    return urgent


# --- the mark: set, kept, turned into an arrival, ended (TASK-122.1, .3) ---------------------------------------------


def test_the_director_brings_a_person_in_on_the_line_and_an_entry_makes_them_arrive(game):
    urgent = _kiwi_calls(game)
    assert "kiwi" in game.scene.present_character_ids and game.on_line == {"kiwi": DOCKS}
    assert "kiwi" in urgent  # brought in, they act this beat
    assert OL.ids(game) == ["kiwi"] and "kiwi" not in OL.in_body(game)
    apply_director(game, _director(), ACTION)  # a later call that does not touch them: kept
    assert game.on_line == {"kiwi": DOCKS}
    apply_director(game, _director(enter_character_ids=["kiwi"]), ACTION)  # an entry: here in body
    assert game.on_line == {} and "kiwi" in OL.in_body(game)


def test_a_person_both_entered_and_on_the_line_is_on_the_line(game):
    apply_director(
        game,
        _director(enter_character_ids=["kiwi"], on_line=[OnLine(character_id="kiwi", how="")]),
        ACTION,
    )
    assert game.on_line == {"kiwi": OL.ON_THE_LINE}
    assert game.scene.present_character_ids.count("kiwi") == 1


def test_the_adjudicator_puts_a_present_person_on_the_line_and_an_arrival_ends_it(game):
    set_place(game, place_of(game, "Bar"))
    bar = game.scene.place_id
    commit(game, {}, Adjudication())
    assert game.last_seen["maine"] == bar
    # Maine goes off to the roof and keeps talking on the comm: gone from here, as one who leaves
    on_comm = SceneUpdate(on_line=[OnLine(character_id="maine", how="on the comm from the roof")])
    step = commit(game, {}, Adjudication(scene_update=on_comm))
    assert game.on_line == {"maine": "on the comm from the roof"}
    assert "maine" not in game.last_seen  # gone to somewhere unknown
    assert any("Maine on the line" in c for c in step.scene)
    commit(
        game, {}, Adjudication()
    )  # a beat that does not touch the line keeps it, and places nobody
    assert game.on_line == {"maine": "on the comm from the roof"} and "maine" not in game.last_seen
    # back down: an arrival in body
    step = commit(game, {}, Adjudication(scene_update=SceneUpdate(add_present_ids=["maine"])))
    assert game.on_line == {} and game.last_seen["maine"] == bar
    assert any("arrives; was on the line" in c for c in step.scene)
    # an update that both adds Maine and has her on the line keeps her on it: no arrival
    both = SceneUpdate(
        add_present_ids=["maine"], on_line=[OnLine(character_id="maine", how="on the comm")]
    )
    commit(
        game,
        {},
        Adjudication(scene_update=SceneUpdate(on_line=[OnLine(character_id="maine", how="x")])),
    )
    step = commit(game, {}, Adjudication(scene_update=both))
    assert game.on_line == {"maine": "on the comm"} and not any("arrives" in c for c in step.scene)


def test_a_call_ends_when_they_leave_and_the_line_moves_nobody(game):
    set_place(game, place_of(game, "Bar"))
    game.last_seen["kiwi"] = "docks-id"  # where the story last had Kiwi
    _kiwi_calls(game)
    # the player walks out to the street with Kiwi still on the phone: the call goes along, Kiwi stays where she was
    commit(game, {}, Adjudication(scene_update=SceneUpdate(location="Street")))
    assert game.on_line == {"kiwi": DOCKS} and game.last_seen["kiwi"] == "docks-id"
    assert game.last_seen["lucy"] == game.scene.place_id  # one here in body is where the scene is
    commit(game, {}, Adjudication(scene_update=SceneUpdate(remove_present_ids=["kiwi"])))
    assert game.on_line == {} and "kiwi" not in game.scene.present_character_ids
    assert game.last_seen["kiwi"] == "docks-id"  # ringing off moves nobody


def test_the_chapters_scene_ends_every_call(game, base_state):
    _kiwi_calls(game)
    chapter_two(game)
    assert game.on_line == {}
    _kiwi_calls(game)
    story.apply_base(game, base_state)  # the ingestion's scene, set again
    assert game.on_line == {}


# --- what each role is shown (TASK-122.2) ---------------------------------------------------------------------------


def test_every_role_is_shown_who_is_on_the_line_and_their_own_actor_is_told_it_is_not_here(game):
    _kiwi_calls(game)
    line = f"On the line, not here in body: Kiwi (kiwi), {DOCKS}"
    planner = P.public_scene(game)
    assert "Present: Lucy Kushinada (lucy), Maine (maine), Kael (player)\n" in planner
    assert line in planner
    assert line in P.director_user(game, ACTION, "test")
    assert line in P.adjudicator_user(game, ACTION, {})
    assert line in P.actor_user(game, "lucy", ACTION)  # the others in the room hear a voice
    own = P.actor_user(game, "kiwi", ACTION)
    assert f"YOU ARE NOT HERE in body: you are {DOCKS}" in own and line not in own
    note = W._note(sheet(), game)
    assert line in note and "Present: Lucy Kushinada (lucy), Maine (maine), Kael (player);" in note
    game.on_line = {}
    assert "On the line" not in P.public_scene(game) and "Kiwi (kiwi)" in P.public_scene(game)


def test_the_planners_rules_tell_how_the_line_is_used(game):
    assert "on_line: a person heard in this beat through a call" in P.DIRECTOR_SYSTEM
    assert "Those SCENE lists as on the line are not here in body" in P.ADJUDICATOR_SYSTEM


# --- the checks -----------------------------------------------------------------------------------------------------


def test_the_director_check_counts_a_person_on_the_line_as_present(game):
    directed = _director(
        on_line=[OnLine(character_id="kiwi", how=DOCKS)],
        actor_directions=[ActorDirection(character_id="kiwi", note="press Kael")],
        urgent_character_ids=["kiwi"],
    )
    assert not [p for p in director_problems(game, directed) if "is not present" in p]
    unknown = _director(on_line=[OnLine(character_id="nobody_here", how=DOCKS)])
    assert any("on_line[0].character_id" in p for p in director_problems(game, unknown))


def test_one_on_the_line_may_put_the_question_and_have_a_moment(game):
    game.arc_state = ArcState.FINALE
    asks = DirectorTurn(
        candidates=[BeatCandidate(description="Kiwi asks", finale_move=FinaleMove.QUESTION)],
        on_line=[OnLine(character_id="kiwi", how=DOCKS)],
        finale_asker_id="kiwi",
    )
    assert not [p for p in director_problems(game, asks) if "finale_asker_id" in p]
    heard = Adjudication(
        beat_sheet=sheet(moments=[Moment(who="kiwi", says="the docks are watched")]),
        scene_update=SceneUpdate(on_line=[OnLine(character_id="kiwi", how=DOCKS)]),
    )
    assert not [p for p in adjudication_problems(game, {}, heard) if "not present" in p]
    unheard = Adjudication(beat_sheet=sheet(moments=[Moment(who="kiwi", says="hello")]))
    assert [p for p in adjudication_problems(game, {}, unheard) if "not present" in p]


def test_an_arrival_from_the_line_needs_an_entrance_when_they_were_last_seen_elsewhere(game):
    set_place(game, place_of(game, "Bar"))
    roof = place_of(game, "Roof")
    _kiwi_calls(game)
    game.last_seen["kiwi"] = roof
    comes = Adjudication(scene_update=SceneUpdate(add_present_ids=["kiwi"]))
    assert any("brings in Kiwi (kiwi)" in p for p in place_problems(game, comes))
    shown = Adjudication(
        scene_update=SceneUpdate(add_present_ids=["kiwi"]),
        beat_sheet=sheet(moments=[Moment(who="kiwi", does="comes down the roof stairs")]),
    )
    assert not [p for p in place_problems(game, shown) if "brings in Kiwi" in p]


def test_a_way_in_on_the_line_plays_a_due_entry(game):
    assert H.plays_entry(game, _director(on_line=[OnLine(character_id="kiwi", how=DOCKS)]), "kiwi")
    assert not H.plays_entry(game, _director(), "maine")


# --- the replay -----------------------------------------------------------------------------------------------------


def test_a_game_with_a_call_replays_identically(game, tmp_path):
    settings = play(game, tmp_path)  # the opening and one turn, against scripted endpoints
    planner = Scripted(
        PLANNER,
        {
            "interpreter": _json(
                PlayerAction(summary="Kael waits", observable_by_npcs="Kael waits."),
                PlayerAction(summary="Kael answers the comm", observable_by_npcs="Kael answers."),
            ),
            # the blocked beat brings the director in on the next turn
            "director": _json(
                _director(on_line=[OnLine(character_id="maine", how="on the comm from the roof")])
            ),
            "actor": _json(
                ActorProposal(intent="wait", mood="bored"),
                ActorProposal(intent="report", speech_intent="says the roof is clear"),
            ),
            "adjudicator": _json(
                Adjudication(beat_sheet=sheet(), turn_summary="Kael waits.", beat_status="blocked"),
                Adjudication(
                    beat_sheet=sheet(), turn_summary="Maine reports from the roof on the comm."
                ),
            ),
        },
    )
    writer = Scripted(WRITER, {"writer": ["Lucy polishes a glass.", 'Maine on the comm: "Clear."']})
    ctx = TurnContext(Models(planner, writer), settings)
    for text in ("I wait.", "I answer."):
        game.last_action = LastAction(text=text)
        asyncio.run(run_turn(game, text, ctx))
    assert game.on_line == {"maine": "on the comm from the roof"}

    recorded, calls = saved(game, tmp_path)
    result = asyncio.run(R.replay(recorded, calls, settings))
    assert result.divergences == []
    assert R.differences(R.normalized(recorded, calls), R.normalized(result.game)) == []
    assert result.game.on_line == game.on_line
