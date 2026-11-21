"""TASK-021: a silent actor NPC's line does not reach the prose through the moment's ``does`` or reported speech in an
event. The cases are the adjudicator's recorded answers in EXP-023's fz games (EXP-034.F5 named the first ones), with
the names changed to the test cast: Maine is an actor who made no proposal, Lucy one who did."""

import pytest

from agentic_tavern.game import planner_checks as PC
from agentic_tavern.game.llm_schemas import (
    AcceptedEvent,
    ActorProposal,
    Adjudication,
    BeatSheet,
    Moment,
)

PROPOSED = {"lucy": ActorProposal(intent="x")}


def _events(game, *descriptions: str) -> list[str]:
    res = Adjudication(
        accepted_events=[AcceptedEvent(description=d, actor_ids=["maine"]) for d in descriptions]
    )
    PC.fix_silent_lines(game, PROPOSED, res)
    return [e.description for e in res.accepted_events]


@pytest.mark.parametrize(
    ("event", "kept"),
    [
        (  # Orison fz T11: the line the continuity editor later had the writer give her word for word
            (
                "Maine crosses to the readout bank, finds the shutdown column, and reads off that the core room requires "
                "a physical keying sequence at Deck 1 rather than any remote command."
            ),
            "Maine crosses to the readout bank, finds the shutdown column.",
        ),
        (  # Orison fz T3: the acts stay, the order and what she tells go
            (
                "Maine closes the talk, folds her schematics away, orders the sweep to start, pairs Lucy with herself, "
                "and tells Kael the hatch or the corridor is his to choose."
            ),
            "Maine closes the talk, folds her schematics away, pairs Lucy with herself.",
        ),
        (  # Orison fz T40: what she notes goes with its content ("and is further now")
            (
                "Maine keys the trace's movement onto the open sweep record, notes that the mark was two metres from the "
                "bar when the torch lit and is further and deeper now, and leaves it to Kael whether to finish the cut."
            ),
            (
                "Maine keys the trace's movement onto the open sweep record, and leaves it to Kael whether to finish the "
                "cut."
            ),
        ),
        (  # Orison fz T20: "still kindly, that she cannot …" is the speech's content, not an act
            (
                "Maine keeps her word about the lift car but withdraws everything else: the warm plates begin to cool, "
                "the lift car's light drops to a bare emergency glow, and she says, still kindly, that she cannot in "
                "good conscience keep a deck warm."
            ),
            (
                "Maine keeps her word about the lift car but withdraws everything else: the warm plates begin to cool, "
                "the lift car's light drops to a bare emergency glow."
            ),
        ),
        (  # The Quiet House fz T30: what she reads aloud goes, after the dash too
            (
                "Maine draws the creditor's letter out, compares the two hands, and reads the demand aloud — the sum owed "
                "on the house's account."
            ),
            "Maine draws the creditor's letter out, compares the two hands.",
        ),
        (  # Orison fz T30: nothing but speech
            (
                "Maine notes on the open record that the count has stopped and the door has not opened, and asks the "
                "pilot for her word so she can write it down."
            ),
            None,
        ),
        (  # Thistle fz T5: the questions and their content after the colon go; her turning stays
            (
                "Maine turns back to Kael and repeats her questions: how much of the woods has been drawn, whether this "
                "is the only copy of the charts, and who else has seen it."
            ),
            "Maine turns back to Kael.",
        ),
        (  # The Quiet House fz T21: the first clause is speech, so nothing has a subject left
            (
                "Maine explains the knock as the works settling in the damp, or a mouse in the case, and offers to have "
                "the clock seen to."
            ),
            None,
        ),
        (  # Leo fz T31: "in a voice …" and "lets slip that …" leave only her name
            "Maine, in a voice pitched under the sergeant's hearing, lets slip that the envelope went out on Monday.",
            None,
        ),
        # silence that names speech stays
        ("Maine keys the deck number into her log rather than saying it aloud.", "same"),
        ("Maine stays silent and gives no answer to the invitation; her hum runs on.", "same"),
        ("Maine holds the lantern steady over the stone and says nothing.", "same"),
        (
            "Maine gives the order to cut; the torch lights.",
            "same",
        ),  # an order as a noun: what happens stays
    ],
)
def test_a_silent_npcs_reported_speech_is_cut_from_an_event(game, event, kept):
    assert _events(game, event) == ([] if kept is None else [event if kept == "same" else kept])


def test_an_event_of_an_npc_who_proposed_keeps_their_speech(game):
    res = Adjudication(
        accepted_events=[
            AcceptedEvent(
                description="Lucy crosses the room, and reads off that the door is sealed.",
                actor_ids=["lucy"],
            )
        ]
    )
    assert PC.fix_silent_lines(game, PROPOSED, res) == []
    assert (
        res.accepted_events[0].description
        == "Lucy crosses the room, and reads off that the door is sealed."
    )


def test_a_silent_npcs_cue_to_speak_is_cut_from_the_moment(game):
    res = Adjudication(
        beat_sheet=BeatSheet(
            moments=[
                # Orison fz T11: the act stays, "reads it off" goes
                Moment(
                    who="maine",
                    does="Crosses to the readout bank, finds the shutdown column, and reads it off, one thumb "
                    "tracking the line.",
                ),
                Moment(
                    who="maine", does="Answers at once, unhurried, the corridor speaker warm."
                ),  # only a cue
                Moment(
                    who="maine", does="Holds the lantern steady over the stone and says nothing."
                ),
                Moment(
                    who="lucy", does="Answers at once, loud, tapping the form."
                ),  # Lucy proposed
            ]
        )
    )
    assert PC.fix_silent_lines(game, PROPOSED, res) == [
        "dropped lines of NPCs who made no proposal: Maine"
    ]
    assert [(m.who, m.does) for m in res.beat_sheet.moments] == [
        ("maine", "Crosses to the readout bank, finds the shutdown column, saying nothing."),
        ("maine", "Holds the lantern steady over the stone and says nothing."),
        ("lucy", "Answers at once, loud, tapping the form."),
    ]


def test_a_silent_npcs_acts_without_speech_are_untouched(game):
    acts = "Maine kneels with the scanner, thumbing the trace onto the record, and edges forward along the bank."
    assert _events(game, acts) == [acts]
    assert PC.unspoken(acts) == acts


def test_a_silent_npcs_speech_is_cut_from_the_outcome(game):
    # Orison fz T11: the outcome carried the line the writer then gave her word for word
    res = Adjudication(
        beat_sheet=BeatSheet(
            outcome="The bulkhead is warm under your glove. Maine, reading the same board, finds the shutdown column "
            "and reads off that the core room takes a physical keying sequence. You ask Maine whether it is safe, "
            "and Lucy answers that it is not."
        )
    )
    assert PC.fix_silent_lines(game, PROPOSED, res) == [
        "dropped lines of NPCs who made no proposal: Maine"
    ]
    assert res.beat_sheet.outcome == (
        "The bulkhead is warm under your glove. You ask Maine whether it is safe, and Lucy answers that it is not."
    )
