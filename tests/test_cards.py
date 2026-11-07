from pathlib import Path

import pytest

from agentic_tavern.cards import (
    CardParseError,
    NormalizedCard,
    load_card,
    load_cards,
    normalize_card,
    render_macros,
)
from agentic_tavern.models import CardAnalysis, PlayerIntegration

DATA = Path(__file__).resolve().parents[1] / "default" / "cards"  # the cards that ship


def test_all_cards_parse():
    cards, errors = load_cards(DATA)
    assert errors == {}
    assert len(cards) == len([p for p in DATA.iterdir() if p.suffix.lower() == ".png"])
    for card in cards:
        assert card.name
        assert card.description
        assert card.first_mes


def test_ids_are_stable_and_unique():
    first, _ = load_cards(DATA)
    second, _ = load_cards(DATA)
    assert [c.card_id for c in first] == [c.card_id for c in second]
    assert len({c.card_id for c in first}) == len(first)


def test_v1_and_v2_cards():
    v1 = load_card(DATA / "Adelaide Thorne.card.png")
    assert v1.spec == "chara_card_v1"
    assert v1.name == "Adelaide Thorne"
    assert "<USER>" in v1.scenario  # the legacy macros, rendered by render_macros
    v2 = load_card(DATA / "SOLSTICE.card.png")
    assert v2.spec.startswith("chara_card_v2")
    assert len(v2.alternate_greetings) == 3


def test_normalize_rejects_nameless_card():
    with pytest.raises(CardParseError):
        normalize_card('{"spec": "chara_card_v2", "data": {"description": "x"}}', "x.json")


def test_render_macros():
    assert (
        render_macros("{{char}} greets {{ USER }} and <USER>", "Gwen", "Kael")
        == "Gwen greets Kael and Kael"
    )


def test_lenient_models_coerce_llm_shape_slips():
    integ = PlayerIntegration.model_validate(
        {"in_world_role": ["a", "b"], "undecided_player_intent": "one thing"}
    )
    assert integ.in_world_role == "a\nb"
    assert integ.undecided_player_intent == ["one thing"]
    analysis = CardAnalysis.model_validate({"canon_facts": None, "style_directives": [1, "x"]})
    assert analysis.style_directives == ["1", "x"]


def test_greetings_list_the_first_message_then_the_alternates():
    card = NormalizedCard(
        card_id="c",
        source_file="c.json",
        spec="v2",
        name="C",
        first_mes="one",
        alternate_greetings=["two", "three"],
    )
    assert card.greetings == ["one", "two", "three"] and card.greeting(2) == "three"
    for bad in (3, -1):
        with pytest.raises(IndexError):
            card.greeting(bad)
