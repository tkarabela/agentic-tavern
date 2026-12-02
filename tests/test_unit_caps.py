"""TASK-076: the chronicler lists the open facts within a token cap, the unit's own first, and the writer carries
only the sheets of the people of the scene (a speaker from outside it gets theirs in the narrator note), so neither
prompt grows with a long game (EXP-104.F3, F4)."""

from agentic_tavern.game import budget as B
from agentic_tavern.game import facts as F
from agentic_tavern.game import writer as W
from agentic_tavern.game.enums import EntityKind
from agentic_tavern.game.llm_schemas import BeatSheet, Moment
from agentic_tavern.game.state import Entity, FactRecord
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


def test_under_the_cap_the_chronicler_lists_what_it_did_and_a_thing_the_turn_names_loosely(game):
    """Under the cap: every open fact about the entity list and about a subject the registry lacks, as before; and a
    fact about a thing out of play that shares a rare word with the turn's events (the events say "the brass")."""
    lucy, kiwi = held(game, 1, "lucy"), held(game, 1, "kiwi")
    stranger = FactRecord(
        id="F1.90", subject_name="the Ferryman", predicate="other", value="rows", event_id="T1.1"
    )
    key = FactRecord(
        id="F1.91", subject_id="i9", predicate="state", value="tarnished", event_id="T1.1"
    )
    key.text = "the brass key state: tarnished"
    game.facts += [stranger, key]
    game.entities.append(
        Entity(id="i9", kind=EntityKind.ITEM, name="the brass key", first_turn=1, last_turn=1)
    )
    event(game, "T3.1", "Lucy polishes the brass until it shines", ["lucy", PLAYER_ID], turn=3)
    req = F.build(game, F.turn_unit(game, 3))
    text = section(req.user)
    assert lucy[0].value in text and kiwi[0].value in text and '"the Ferryman" other: rows' in text
    assert '- "the brass key" state: tarnished' in text  # out of play: named, not numbered
    assert "not listed" not in text
    key.text = (
        "the iron key state: tarnished"  # no word shared with the events: out of play, left out
    )
    assert "tarnished" not in section(F.build(game, F.turn_unit(game, 3)).user)


def test_over_the_cap_the_chronicler_keeps_the_actors_facts_then_the_units_newest(game):
    event(game, "T200.1", "Lucy pours a drink", ["lucy", PLAYER_ID], turn=200)
    lucy = held(game, 20, "lucy", turn=5)
    kiwi = held(game, 5, "kiwi", turn=199)  # not in the turn, however new
    sizes = []
    for turn in range(10, 200, 10):  # the player's facts pile up, a whole long game of them
        held(game, 20, PLAYER_ID, turn=turn)
        sizes.append(B.tokens(section(F.build(game, F.turn_unit(game, 200)).user)))
    text = section(F.build(game, F.turn_unit(game, 200)).user)
    assert max(sizes) <= F.CHRONICLER_FACTS_TOKENS + 20  # the count line beside the cap
    assert all(f.value in text for f in lucy)  # the actor's first, however old
    assert not any(f.value in text for f in kiwi)
    players = [f for f in game.facts if f.subject_id == PLAYER_ID]
    assert players[-1].value in text and players[0].value not in text
    assert text.endswith("more, older or about others, not listed)")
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


def test_a_fact_that_only_says_an_open_one_again_is_not_added(game):
    """TASK-076.3: the capped list may not show an old fact; written again, code keeps one copy."""
    from tests.test_facts import KAEL, chronicle, fact

    event(game, "T1.1", "Kael says he was hurt on the Talbry road", [PLAYER_ID], turn=1)
    event(game, "T2.1", "Kael mentions the injury again", [PLAYER_ID], turn=2)
    event(game, "T3.1", "Kael starts to run a fever", [PLAYER_ID], turn=3)
    [first] = chronicle(game, 1, fact("status", KAEL, value="injured on the Talbry road"))[0]
    assert chronicle(game, 2, fact("status", KAEL, value="Injured."))[0] == []
    assert first.valid_to is None and len(game.facts) == 1
    # a word the open fact lacks is news, and a single-valued predicate replaces it as before
    [news] = chronicle(game, 3, fact("status", KAEL, value="injured, now feverish"))[0]
    assert first.valid_to == 3 and news.valid_to is None
