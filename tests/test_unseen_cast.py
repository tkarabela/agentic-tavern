"""TASK-093: the card's characters who have not entered the story, found in code (never present, never acting, named
in the prose on fewer than three turns)."""

from agentic_tavern.game import unseen_cast as U
from agentic_tavern.game.enums import EntryKind
from agentic_tavern.game.transcript import add
from agentic_tavern.models import CharacterRecord


def test_unseen_lists_the_cards_people_never_present_or_acting(game):
    assert [c.id for c in U.unseen(game)] == ["kiwi"]  # Lucy and Maine are in the opening scene
    game.base.characters.append(
        CharacterRecord(id="ghost", name="Ghost", source_card_id="test-card", role="mentioned")
    )
    game.extras.append(
        CharacterRecord(id="newman", name="Newman", source_card_id="", role="secondary")
    )
    assert [c.id for c in U.unseen(game)] == [
        "kiwi"
    ]  # name-only and made-in-play people are not listed
    add(game, EntryKind.PROSE, text="The bar.", audience=["kiwi", "player"])  # present when written
    assert U.unseen(game) == []


def test_acting_or_being_seen_somewhere_counts_as_entered(game):
    add(game, EntryKind.PROSE, text="Kiwi calls.", speaker_ids=["kiwi"], audience=["player"])
    assert U.unseen(game) == []
    game.transcript.clear()
    game.last_seen["kiwi"] = "docks"
    assert U.unseen(game) == []
    game.last_seen.clear()
    game.npc_state["kiwi"].last_spoke_turn = 3
    assert U.unseen(game) == []


def test_named_in_the_prose_on_three_turns_is_in_the_story(game):
    for t in range(U.NAMED_TURNS - 1):
        game.turn = t
        add(game, EntryKind.PROSE, text="Kiwi's voice on the phone again.", audience=["player"])
    add(game, EntryKind.PROSE, text="The kiwifruit is ripe.", audience=["player"])  # not her name
    assert [c.id for c in U.unseen(game)] == ["kiwi"]
    game.turn = 9
    add(game, EntryKind.NARRATION, text="A text from Kiwi.", audience=["player"])
    assert U.unseen(game) == []


def test_name_words_find_a_name_by_any_of_its_words():
    assert U.name_words('Lucille "Lou" Fontaine') == ["Lucille", "Lou", "Fontaine"]
    assert U.names("Lou is hiding upstairs.", 'Lucille "Lou" Fontaine')
    assert not U.names("A lout at the bar.", 'Lucille "Lou" Fontaine')
