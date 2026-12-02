"""TASK-076: the chronicler sees only the open facts about the unit's own entities, under a token cap, and the writer
only the sheets of the people of the scene (a speaker from outside it gets theirs in the narrator note), so neither
prompt grows with a long game (EXP-104.F3, F4)."""

from agentic_tavern.game import budget as B
from agentic_tavern.game import facts as F
from agentic_tavern.game import writer as W
from agentic_tavern.game.llm_schemas import BeatSheet, Moment
from agentic_tavern.game.state import FactRecord
from agentic_tavern.models import PLAYER_ID
from tests.test_facts import event
from tests.test_growing_sections import person


def held(game, n: int, subject: str, *, turn: int = 1, value: str = "") -> list[FactRecord]:
    out = [
        FactRecord(
            id=f"F{turn}.{len(game.facts) + 1}",
            subject_id=subject,
            predicate="other",
            value=value or f"{subject} fact {len(game.facts) + 1} " + "word " * 8,
            valid_from=turn,
            event_id=f"T{turn}.1",
        )
        for _ in range(n)
    ]
    game.facts += out
    return out


def section(user: str) -> str:
    return user.split("Facts already recorded about them:\n", 1)[1].split("\n\nEvents (", 1)[0]


def test_the_chronicler_lists_the_facts_about_the_units_people_only(game):
    """Lucy acts, the turn names Maine; Kiwi is out of it: her facts are not listed, nor a stranger's not named."""
    lucy, maine, kiwi = held(game, 1, "lucy"), held(game, 1, "maine"), held(game, 1, "kiwi")
    named, unnamed = (
        FactRecord(id=f"F1.{n}", subject_name=who, predicate="other", value=who, event_id="T1.1")
        for n, who in ((90, "Old Garlis"), (91, "the Ferryman"))
    )
    game.facts += [named, unnamed]
    event(game, "T3.1", "Lucy tells Maine about Old Garlis", ["lucy", PLAYER_ID], turn=3)
    text = section(F.build(game, F.turn_unit(game, 3)).user)
    assert lucy[0].value in text and maine[0].value in text and "Old Garlis" in text
    assert kiwi[0].value not in text and "the Ferryman" not in text


def test_the_chronicler_keeps_the_actors_facts_and_the_newest_under_the_cap(game):
    event(game, "T200.1", "Lucy pours a drink", ["lucy", PLAYER_ID], turn=200)
    lucy = held(game, 20, "lucy", turn=5)
    sizes = []
    for turn in range(10, 200, 10):  # the player's facts pile up, a whole long game of them
        held(game, 20, PLAYER_ID, turn=turn)
        sizes.append(B.tokens(section(F.build(game, F.turn_unit(game, 200)).user)))
    text = section(F.build(game, F.turn_unit(game, 200)).user)
    assert max(sizes) <= F.CHRONICLER_FACTS_TOKENS + 20  # the count line beside the cap
    assert all(f.value in text for f in lucy)  # the actor's first, however old
    newest, oldest = game.facts[-1], game.facts[len(lucy)]
    assert newest.value in text and oldest.value not in text
    assert text.endswith("more facts about them, not listed)")
    listed = [line for line in text.splitlines() if line.startswith("- ")]
    order = [next(i for i, f in enumerate(game.facts) if line.endswith(f.value)) for line in listed]
    assert order == sorted(order)  # in recording order


SPEAKS = BeatSheet(
    outcome="ok", closing_hook="He waits.", moments=[Moment(who="Old Garlis", says="evening")]
)


def test_the_writer_carries_the_sheets_of_the_scene_and_a_speaker_from_outside_it_in_the_note(game):
    game.turn = 60
    game.scene_start_turn = 50
    game.chapter_start_turn = 0
    here = person(game, "Here Now", promoted=True, spoke=10)
    game.scene.present_character_ids.append(here)
    for n in range(12):
        person(game, f"Gone {n}", promoted=True, spoke=10 + n)
    garlis = person(game, "Old Garlis", promoted=True, spoke=21)
    next(c for c in game.extras if c.id == garlis).appearance = "a long grey coat"
    system = W.writer_system(game)
    assert "## Here Now" in system and "## Lucy" in system
    assert not any(f"## Gone {n}" in system for n in range(12)) and "## Old Garlis" not in system
    note = W.writer_messages(game, "hello", SPEAKS)[-1]["content"]
    assert "How they look and sound — Old Garlis; Looks: a long grey coat" in note
    assert "Gone 1" not in note
    # someone who acts in the scene joins the system prompt, and the note no longer carries them
    game.npc_state[garlis].last_spoke_turn = 55
    assert "## Old Garlis" in W.writer_system(game)
    assert "How they look and sound" not in W.writer_messages(game, "hello", SPEAKS)[-1]["content"]
