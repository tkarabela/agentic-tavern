"""TASK-030: the adjudicator's moments show what is new and keep out the prose's recent phrases, the close hands the
turn to the player, and the idle clock reads what code can see in place of story_moved (EXP-052, EXP-035.F2)."""

from agentic_tavern.game import prompts as P
from agentic_tavern.game import writer as W
from agentic_tavern.game.llm_schemas import (
    ActorProposal,
    Adjudication,
    BeatSheet,
    CarriedItem,
    NPCUpdate,
    Reveal,
    SceneUpdate,
)
from agentic_tavern.game.stages.commit import commit


def test_the_adjudicator_sees_the_recent_phrases(game):
    game.avoid_phrases = ["the tally-board face-out"]
    text = P.adjudicator_user(game, P_action(), {}, [])
    assert "RECENT PHRASES the prose has repeated" in text and '"the tally-board face-out"' in text


def test_no_recent_phrases_no_section(game):
    assert "RECENT PHRASES" not in P.adjudicator_user(game, P_action(), {}, [])


def test_the_moments_show_what_is_new():
    assert "only what is new this beat" in P.ADJUDICATOR_SYSTEM
    assert "never restage the business of the last beats" in P.ADJUDICATOR_SYSTEM


def test_the_close_hands_the_turn_to_the_player(game):
    assert "hands the turn to the player" in P.ADJUDICATOR_SYSTEM
    assert "never a still picture of the room" in P.ADJUDICATOR_SYSTEM
    note = W._note(BeatSheet(outcome="x", closing_hook="Lucy slides the key across to you."), game)
    assert "End on this, said once, then stop" in note and "add no still image after it" in note
    bare = W._note(BeatSheet(outcome="x"), game)
    assert "add no closing image, scenery or still moment" in bare


def test_story_moved_is_gone():
    assert "story_moved" not in Adjudication.model_fields
    assert "story_moved" not in P.ADJUDICATOR_SYSTEM


def test_each_kind_of_progress_moves_the_idle_clock(game):
    cases = {
        "a reveal": (
            {
                "lucy": ActorProposal(
                    intent="x", reveals=[Reveal(fact="f", recipient_ids=["player"])]
                )
            },
            Adjudication(),
        ),
        "a new time": ({}, Adjudication(scene_update=SceneUpdate(elapsed="a_while"))),
        "someone leaves": (
            {},
            Adjudication(scene_update=SceneUpdate(remove_present_ids=["maine"])),
        ),
        "an item gained": (
            {},
            Adjudication(scene_update=SceneUpdate(player_gains=[CarriedItem(name="a key")])),
        ),
        "a stance changed": (
            {},
            Adjudication(npc_updates=[NPCUpdate(character_id="lucy", stance_toward_player="wary")]),
        ),
    }
    for turn, (name, (props, res)) in enumerate(cases.items(), start=10):
        game.turn = turn
        commit(game, props, res)
        assert game.last_advance_turn == turn, name


def P_action():  # noqa: N802 - a fixture-like helper
    from agentic_tavern.game.llm_schemas import PlayerAction

    return PlayerAction(summary="waits")
