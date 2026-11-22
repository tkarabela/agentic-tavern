"""TASK-023: with an out-of-character remark removed, the player's line reads as a sentence they could have written.
The cases are the player inputs of EXP-037's and EXP-042's games in which the remark left a broken line."""

import pytest

from agentic_tavern.game import writer as W


@pytest.mark.parametrize(
    ("text", "kept"),
    [
        (  # Katya T23: the gap the actor read as a proposal to run away; the sentence needs the remark's words
            (
                '"Perhaps both of us could ((skip to the next morning)), after a proper sleep, and see what the daylight '
                'says."'
            ),
            (
                '"Perhaps both of us could skip to the next morning, after a proper sleep, and see what the daylight '
                'says."'
            ),
        ),
        (  # Katya T16: a hanging "And" before the closing quote
            '"May we please go to your harbour bar? And ((slow down a little, I\'d like to enjoy the drive))"',
            '"May we please go to your harbour bar?"',
        ),
        (  # The Quiet House T31: a doubled comma
            "Then, ((slow down, let her answer: I'd like to hear what she plans)), I wait.",
            "Then, I wait.",
        ),
        (  # The Orison T34, and a fork of EXP-042: quotes left empty
            'I set the cup down gently. "((skip ahead: the Captain and I talk it through))"',
            "I set the cup down gently.",
        ),
        (  # Katya (EXP-042 control) T18: empty quotes after "whisper:"
            (
                'I wait a few heartbeats, then whisper: "((slow down, I want to hear what the voice says))" and ease '
                "the door open."
            ),
            "I wait a few heartbeats, then whisper and ease the door open.",
        ),
        (  # Thistle T14: a space before the closing quote
            '"Innkeeper, do you have a bed for the night, and a hot supper? ((skip ahead to the next morning))"',
            '"Innkeeper, do you have a bed for the night, and a hot supper?"',
        ),
        (  # Leo T19: the same, in mid-line
            '"Feldman\'s, Dock Row. ((Let us go there now.))" I raise my umbrella.',
            '"Feldman\'s, Dock Row." I raise my umbrella.',
        ),
        (  # a Thistle fork of EXP-042, T17: a colon left before the full stop
            "I tilt the candle. If nothing shows: ((skip to morning)).",
            "I tilt the candle. If nothing shows.",
        ),
        # lines the old stripping already left whole stay as they were
        ("((slow down, I want a quiet moment)) I crouch to her level.", "I crouch to her level."),
        (
            "I walk with them to the stage door. ((skip ahead to the end of the soundcheck)) I stand at the side.",
            "I walk with them to the stage door. I stand at the side.",
        ),
        (  # Orison (EXP-042) T13: a remark between subject and verb
            "I ((no whisper from her ever again)) cut myself off and wait.",
            "I cut myself off and wait.",
        ),
        (  # a Thistle fork of EXP-042, T13: after "Now," the remark is not part of the sentence
            '"Agreed in those words. Now, ((let\'s take it slow here)) break it, and read it aloud."',
            '"Agreed in those words. Now, break it, and read it aloud."',
        ),
    ],
)
def test_the_players_line_stays_whole_without_the_remark(text, kept):
    assert W.strip_ooc(text) == kept


def test_a_line_without_a_remark_is_untouched():
    for text in [
        '"Night," I say.',
        'I say "ow, sorry, boat, sorry" and find a seat.',
        "Hi , there",
    ]:
        assert W.strip_ooc(text) == text
