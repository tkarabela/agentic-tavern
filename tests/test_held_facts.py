"""TASK-067: held facts in the actor's prompt. The actor is shown what it holds about who is here, an old version as a
current one, with where it has each from; the block keeps to its ceiling; the guard leaves out a line the viewer
cannot know; the setting lists the roles, and an empty list changes no prompt."""

import asyncio
from types import SimpleNamespace

import pytest

from agentic_tavern import nlp
from agentic_tavern.game import budget as B
from agentic_tavern.game import held as H
from agentic_tavern.game import prompts as P
from agentic_tavern.game.context import TurnContext
from agentic_tavern.game.enums import EntityKind, EventScope, EventSource
from agentic_tavern.game.llm_schemas import PlayerAction
from agentic_tavern.game.stages.actors import _act, similarity
from agentic_tavern.game.state import Entity, EventRecord
from agentic_tavern.models import PLAYER_ID
from agentic_tavern.settings import FactsSettings, MemorySettings, Paths, Settings, SettingsError
from tests.test_facts import KAEL, KEY, LUCY, MAINE, chronicle, event, fact, keyed
from tests.test_settings import _load

SIMILAR = FactsSettings(enabled=True, prompts=("actor",), asked="similarity")


def present(game, *ids: str):
    game.scene.present_character_ids = [PLAYER_ID, *ids]
    return game


def lines(block: H.Block) -> list[str]:
    return list(block.section.items)


# --- the setting -----------------------------------------------------------------------------------------------


def test_the_setting_is_a_list_of_roles_empty_by_default(tmp_path):
    assert FactsSettings().prompts == ()
    s = _load(tmp_path, '[facts]\nenabled = true\nprompts = ["actor"]\n')
    assert s.facts.prompts == ("actor",)


@pytest.mark.parametrize(
    ("text", "why"),
    [
        ('[facts]\nenabled = true\nprompts = ["writer"]\n', "unknown role"),
        ('[facts]\nenabled = true\nprompts = ["director"]\n', "unknown role"),
        ('[facts]\nprompts = ["actor"]\n', "enabled is false"),
    ],
)
def test_an_unknown_role_or_a_role_without_the_store_is_a_settings_error(tmp_path, text, why):
    with pytest.raises(SettingsError, match=why):
        _load(tmp_path, text)


def test_the_facts_asked_about_are_chosen_by_words_unless_set_to_similarity(tmp_path):
    assert FactsSettings().asked == "words"
    assert _load(tmp_path, '[facts]\nasked = "similarity"\n').facts.asked == "similarity"
    with pytest.raises(SettingsError, match="asked must be one of"):
        _load(tmp_path, '[facts]\nasked = "magic"\n')


def test_the_rules_anchor_on_one_line_of_the_system_prompt(game):
    assert P.ACTOR_SYSTEM.count(P.ACTOR_FACTS_ANCHOR) == 1
    off, on = P.actor_system(game, "lucy"), P.actor_system(game, "lucy", facts=True)
    assert on.replace(P.ACTOR_FACTS_RULES, "") == off and "WHAT YOU HOLD" in on


# --- the actor's block -----------------------------------------------------------------------------------------


def test_an_actor_holds_an_old_version_as_a_current_one_and_not_what_it_knows_has_ended(game):
    g = present(keyed(game), "lucy", "maine", "kiwi")
    chronicle(g, 1, fact("held_by", KEY, obj=LUCY))
    chronicle(g, 2, fact("held_by", KEY, obj=KAEL))
    g.turn = 3
    # Kiwi missed the hand-over: the key is still with Lucy, as Kiwi has it, and nothing says it is old
    [line] = lines(H.actor_block(g, "kiwi"))
    assert line == "- Lucy Kushinada has the brass key (you were there, turn 1)"
    # Maine saw both: only the current version
    assert lines(H.actor_block(g, "maine")) == [
        f"- {g.player.name} has the brass key (you were there, turn 2)"
    ]


def test_the_block_is_about_who_and_what_is_here(game):
    g = present(keyed(game), "lucy", "maine")
    chronicle(
        g, 1, fact("goal", MAINE, value="leave town"), fact("goal", LUCY, value="find her sister")
    )
    g.turn = 3
    # Maine's own goal is left to its record; Lucy's is here
    assert [x for x in lines(H.actor_block(g, "maine")) if "goal" in x or "leave" in x] == []
    assert any("find her sister" in x for x in lines(H.actor_block(g, "maine")))
    # Lucy away: nothing about her, unless the player's words name her this turn
    present(g, "maine")
    assert not any("sister" in x for x in lines(H.actor_block(g, "maine")))
    assert any("sister" in x for x in lines(H.actor_block(g, "maine", ["Where is Lucy tonight?"])))


def test_a_promise_the_actor_is_party_to_shows_when_the_other_party_is_here(game):
    g = present(keyed(game), "lucy", "maine")
    chronicle(g, 1, fact("promised", LUCY, obj=MAINE, value="the key by midnight"))
    g.turn = 3
    assert lines(H.actor_block(g, "lucy")) == [
        "- you promised Maine: the key by midnight (you were there, turn 1)"
    ]
    present(g)
    assert lines(H.actor_block(g, "lucy")) == []
    assert H.actor_block(g, "lucy").section.render() == ""  # an empty block vanishes


def test_where_each_fact_came_from(game):
    g = present(keyed(game), "lucy", "maine")
    g.ledger.append(
        EventRecord(id="S1", turn=0, actor_ids=["lucy"], witness_ids=["maine"], public=False,
                    source=EventSource.SEED, description="Lucy and Maine grew up together")
    )  # fmt: skip
    g.ledger.append(
        EventRecord(id="T2.2", turn=2, actor_ids=["lucy"], witness_ids=["maine"], public=False,
                    source=EventSource.REVEAL, scope=EventScope.CONFIDENTIAL,
                    description="Lucy revealed to Maine: Kiwi is her brother")
    )  # fmt: skip
    for eid in ("S1", "T2.2"):
        for cid in ("lucy", "maine"):
            g.knowledge.setdefault(cid, []).append(eid)
    chronicle(g, 1, fact("name", LUCY, value="Ilse", kind="claim", speaker=LUCY))
    chronicle(g, 2, fact("related_to", LUCY, obj=4, event=2, value="sister"))
    from agentic_tavern.game import facts as F

    seed = F.Unit("o0", [next(e for e in g.ledger if e.id == "S1")])
    F.apply(
        g,
        F.build(g, seed),
        F.ChronicleFacts(facts=[fact("history", LUCY, value="grew up with Maine")]),
    )
    g.turn = 3
    got = lines(H.actor_block(g, "maine", ["Kiwi"]))
    assert "- Lucy Kushinada says: Lucy Kushinada is called Ilse (turn 1)" in got
    assert (
        "- Lucy Kushinada and Kiwi: sister (Lucy Kushinada told you in confidence, turn 2) — not common knowledge"
        in got
    )
    assert (
        "- Lucy Kushinada: grew up with Maine (from before the story) — not common knowledge" in got
    )
    assert "- you said: you are called Ilse (turn 1)" in lines(
        H.actor_block(present(g, "maine"), "lucy")
    )


def test_a_holder_brought_up_to_date_by_a_later_fact_is_not_shown_the_old_version(game):
    g = present(keyed(game), "lucy", "maine", "kiwi")
    chronicle(g, 1, fact("held_by", KEY, obj=LUCY))
    chronicle(g, 2, fact("held_by", KEY, obj=KAEL))
    event(g, "T3.1", "Maine tells Kiwi that Kael has the key now", ["maine", "kiwi"], turn=3)
    chronicle(g, 3, fact("held_by", KEY, obj=KAEL, kind="claim", speaker=MAINE))
    g.turn = 4
    got = lines(H.actor_block(g, "kiwi"))
    assert got == [f"- Maine says: {g.player.name} has the brass key (turn 3)"]


def test_the_ceiling_keeps_names_private_facts_and_deals_first(game):
    g = present(keyed(game), "lucy", "maine")
    chronicle(
        g, 1, *(fact("looks", LUCY, value=f"detail number {i} of her coat") for i in range(30))
    )
    chronicle(
        g,
        2,
        fact("promised", LUCY, obj=MAINE, value="a ride"),
        fact("alias", LUCY, value="the Fox"),
    )
    g.turn = 3
    block = H.actor_block(g, "maine", ceiling=100)
    got = lines(block)
    assert got[0].startswith("- Lucy Kushinada also goes by the Fox")  # names first
    assert any("a ride" in x for x in got)
    assert block.data.over_ceiling and B.tokens(block.section.render()) <= 100
    # among the rest the newest stay
    assert "detail number 29" in "".join(got) and "detail number 0 " not in "".join(got)


def test_a_fact_whose_event_the_prompt_lists_is_left_out_but_a_name_stays(game):
    g = present(keyed(game), "lucy", "maine")
    chronicle(g, 1, fact("held_by", KEY, obj=LUCY), fact("alias", LUCY, value="the Fox"))
    chronicle(g, 2, fact("promised", LUCY, obj=MAINE, value="a ride"))
    g.turn = 3
    by = {f.id: f.event_id for f in g.facts}
    block = H.actor_block(g, "maine", listed={by["F1.1"], by["F2.1"]})
    assert lines(block) == ["- Lucy Kushinada also goes by the Fox (you were there, turn 1)"]
    assert block.data.listed == ["F1.1", "F2.1"]
    # the builder's list: every event of a short game is listed raw
    assert set(by.values()) <= P.listed_raw(g, "maine")


def test_a_claim_with_no_sentence_of_its_own_names_its_subject_once(game):
    g = present(keyed(game), "lucy", "maine")
    chronicle(
        g,
        1,
        fact("history", LUCY, value="sailed with the Fox", kind="claim", speaker=LUCY),
        fact("history", MAINE, value="never left town", kind="claim", speaker=LUCY),
    )
    g.turn = 3
    assert lines(H.actor_block(g, "maine")) == [
        "- Lucy Kushinada says: sailed with the Fox (turn 1)",
        "- Lucy Kushinada says of you: never left town (turn 1)",
    ]
    assert lines(H.actor_block(g, "lucy"))[0] == "- you said: sailed with the Fox (turn 1)"


def test_a_thing_is_named_by_the_head_of_its_name_and_a_whereabouts_goes_first_under_the_ceiling(
    game,
):
    g = present(keyed(game), "lucy", "maine")
    key = next(e for e in g.entities if e.id == "i9")
    key.name = "the brass key, held out in Lucy's hand"
    chronicle(g, 1, fact("located_at", KEY, obj=5, value="under the floor"))
    chronicle(g, 2, fact("owned_by", KEY, obj=MAINE), fact("looks", KEY, value="worn smooth"))
    g.turn = 3
    got = lines(H.actor_block(g, "lucy"))
    assert "- the brass key belongs to Maine (you were there, turn 2)" in got
    cut = H.actor_block(g, "lucy", ceiling=60)
    assert cut.data.over_ceiling == ["F1.1"]  # the whereabouts, though a single-valued predicate


def test_a_fact_the_turn_asks_about_is_in_though_its_subject_is_away_and_first_under_the_ceiling(
    game,
):
    g = present(keyed(game), "maine")
    chronicle(
        g,
        1,
        fact(
            "history", LUCY, value="wedged her glove into the jammed cellar hatch to hold it open"
        ),
        *(fact("looks", MAINE, value=f"detail number {i} of his coat") for i in range(30)),
    )
    g.turn = 3
    # Lucy is away and nobody names her: nothing of hers
    assert not any("glove" in x for x in lines(H.actor_block(g, "kiwi")))
    # the player's words ask about the hatch: the fact is in, and it is kept when the ceiling cuts the rest
    block = H.actor_block(g, "kiwi", ["What was holding the cellar hatch open?"], ceiling=100)
    assert any("glove" in x for x in lines(block)) and block.data.over_ceiling
    # one shared word is not asking
    assert not any("glove" in x for x in lines(H.actor_block(g, "kiwi", ["Is the hatch new?"])))


def test_by_similarity_a_fact_asked_for_in_other_words_is_in_and_one_below_the_floor_is_not(game):
    g = present(keyed(game), "maine")
    chronicle(
        g,
        1,
        fact(
            "history", LUCY, value="wedged her glove into the jammed cellar hatch to hold it open"
        ),
        fact("history", LUCY, value="sold her grandmother's ring in town"),
        fact("looks", MAINE, value="a grey coat"),
    )
    g.turn = 3
    asked = ["Why wouldn't that trapdoor downstairs fall shut?"]  # no word shared with the fact
    assert not any("glove" in x for x in lines(H.actor_block(g, "kiwi", asked)))
    glove, ring, coat = "F1.1", "F1.2", "F1.3"
    sims = {glove: 0.6, ring: H.ASKED_FLOOR - 0.01, coat: 0.9}
    block = H.actor_block(g, "kiwi", asked, sims=sims)
    got = lines(block)
    assert any("glove" in x for x in got) and not any("ring" in x for x in got)
    # Maine is here: his coat is in by who is here, and is not one of the facts the turn asks about
    assert any("grey coat" in x for x in got)
    # the coat is the most similar of all: it goes first under the ceiling, as one the turn asks about
    assert block.data.asked_by == "similarity" and block.data.similarity == {coat: 0.9, glove: 0.6}
    # scored, but nothing similar enough: only who is here
    none = H.actor_block(g, "kiwi", asked, sims={glove: 0.1, ring: 0.1, coat: 0.1})
    assert not any("glove" in x for x in lines(none)) and none.data.similarity == {}
    assert H.actor_block(g, "kiwi", asked).data.asked_by == "words"


def test_by_similarity_at_most_six_the_most_similar_first_under_the_ceiling(game):
    g = present(keyed(game), "maine")
    chronicle(
        g,
        1,
        *(fact("history", LUCY, value=f"kept secret number {i} of the house") for i in range(10)),
    )
    g.turn = 3
    sims = {f"F1.{i + 1}": 0.4 + i / 100 for i in range(10)}
    chosen = H.similar(sims, sims)
    assert chosen == {f"F1.{i + 1}" for i in range(4, 10)} and len(chosen) == H.ASKED_LINES
    # of those who is here leaves out, the six most similar; of all, the two most similar besides
    assert H.similar(sims, ["F1.1", "F1.2"]) == {"F1.1", "F1.2", "F1.9", "F1.10"}
    block = H.actor_block(g, "kiwi", ["anything"], sims=sims, ceiling=80)
    assert block.data.shown and set(block.data.shown) <= chosen
    assert list(block.data.similarity) == sorted(chosen, key=lambda i: -sims[i])


def test_by_similarity_the_most_similar_fact_already_in_goes_first_under_the_ceiling(game):
    g = present(keyed(game), "maine")
    chronicle(
        g,
        1,
        fact("looks", MAINE, value="wedged his glove into the jammed cellar hatch"),
        *(fact("looks", MAINE, value=f"detail number {i} of his coat") for i in range(30)),
    )
    g.turn = 3
    glove = "F1.1"
    sims = {f.id: 0.1 for f in g.facts} | {glove: 0.6}
    assert glove not in H.actor_block(g, "kiwi", ["?"], sims={}, ceiling=100).data.shown
    block = H.actor_block(g, "kiwi", ["?"], sims=sims, ceiling=100)
    assert glove in block.data.shown and block.data.over_ceiling
    assert block.data.similarity == {glove: 0.6}


def test_the_candidates_are_every_fact_the_block_could_show_less_those_listed_raw(game):
    g = present(keyed(game), "maine")
    chronicle(
        g,
        1,
        fact("history", LUCY, value="wedged her glove into the jammed cellar hatch"),
        fact("alias", MAINE, value="the Owl"),
    )
    g.turn = 3
    ids = [f.id for f, _ in H.candidates(g, "kiwi")]
    assert ids == ["F1.1", "F1.2"]  # Lucy is away: a candidate all the same
    ev = next(f.event_id for f in g.facts if f.id == "F1.1")
    assert [f.id for f, _ in H.candidates(g, "kiwi", {ev})] == ["F1.2"]  # a name stays
    [(_, body), _] = H.candidates(g, "kiwi")
    assert "glove" in body and "turn" not in body  # the fact's own words, without its source


def test_the_actor_stage_scores_the_candidates_and_the_words_stand_in_without_a_model(
    game, monkeypatch, tmp_path
):
    g = present(keyed(game), "maine")
    chronicle(g, 1, fact("history", LUCY, value="wedged her glove into the jammed cellar hatch"))
    g.turn = 3
    ctx = TurnContext(None, Settings(paths=Paths.under(tmp_path), facts=SIMILAR))  # type: ignore[arg-type]
    action = PlayerAction(summary="x", observable_by_npcs="Why won't the trapdoor shut?")
    seen = []

    def rank(s, cache, q, docs):
        seen.append((q, list(docs)))
        return [0.5 for _ in docs]

    monkeypatch.setattr(nlp, "rank", rank)
    assert asyncio.run(similarity(g, ctx, "kiwi", action, set())) == {"F1.1": 0.5}
    [(q, docs)] = seen
    assert q == P.memory_query(g, "kiwi", action) and "glove" in docs[0]
    monkeypatch.setattr(nlp, "rank", lambda s, cache, q, docs: None)
    assert asyncio.run(similarity(g, ctx, "kiwi", action, set())) is None


class _Captured(Exception):  # noqa: N818 - the stand-in planner's way out
    pass


def _actor_prompt(g, tmp_path, facts: FactsSettings, recalled, action) -> tuple[str, str]:
    """The actor stage for Kiwi with ``recalled`` as its recalled events, under ``facts``: the system and user
    messages it sends."""
    sent = {}

    class Planner:
        async def structured(self, **kw):
            sent.update(kw)
            raise _Captured

    ctx = TurnContext(
        SimpleNamespace(planner=Planner(), writer=None),  # type: ignore[arg-type]
        Settings(paths=Paths.under(tmp_path), facts=facts, memory=MemorySettings(recall="recent")),
    )
    turn = SimpleNamespace(picked=["kiwi"], action=action, proposals={})
    memory = {"recalled": [e.id for e in recalled]}
    # pyrefly: ignore[bad-argument-type] - a stand-in turn with the fields the stage reads
    acting = _act(g, ctx, turn, "kiwi", list(recalled), memory)
    with pytest.raises(_Captured):
        asyncio.run(acting)
    return sent["system"], sent["user"]


def test_with_the_block_in_place_of_recalled_events_a_fact_whose_event_gave_way_is_shown(
    game, tmp_path
):
    """TASK-086 (EXP-107): the recalled events give way to the block before its facts are chosen, so the asked fact
    of the oldest recalled event is in the block, not left out as listed raw while its event gives way; and the prompt
    is no larger than with no block at all."""
    g = present(keyed(game), "maine", "kiwi")
    chronicle(g, 1, fact("history", LUCY, value="wedged her glove into the jammed cellar hatch"))
    g.turn = 3
    [plant] = [e for e in g.ledger if e.id == next(f.event_id for f in g.facts if f.id == "F1.1")]
    for i in range(2, 202):  # a long game: the plant's event is long out of the listed window
        event(
            g,
            f"T2.{i}",
            f"Maine counts the crates again, crate {i} of two hundred",
            ["maine", "kiwi"],
            turn=2,
        )
    window = P.listed_raw(g, "kiwi")
    assert plant.id not in window
    recalled = [e for e in g.ledger if e.id not in window and "kiwi" in e.witness_ids][:60]
    assert recalled[0] == plant  # the plant's event is the oldest recalled
    line = "Kiwi, what did Lucy wedge into the cellar hatch?"
    action = PlayerAction(
        summary="x", speech=line, observable_by_npcs=line, addressed_character_ids=["kiwi"]
    )
    words = FactsSettings(enabled=True, prompts=("actor",), in_place_of_recalled=True)
    system, user = _actor_prompt(g, tmp_path, words, recalled, action)
    assert (
        "glove" in user.split("WHAT YOU HOLD")[1]
    )  # the fact is in the block (the turn does not say "glove")
    assert P.event_line(plant) not in user  # and its event gave way
    off_system, off_user = _actor_prompt(g, tmp_path, FactsSettings(), recalled, action)
    assert len(system) + len(user) <= len(off_system) + len(
        off_user
    )  # no larger than with no block
    # beside the recalled events (the option off), the event stays and the block leaves its fact to it
    _, beside = _actor_prompt(
        g, tmp_path, FactsSettings(enabled=True, prompts=("actor",)), recalled, action
    )
    assert P.event_line(plant) in beside and "glove" not in beside


def test_the_guard_leaves_out_a_line_the_actor_cannot_know(game):
    g = present(keyed(game), "lucy", "maine")
    g.entities.append(
        Entity(id="i7", kind=EntityKind.ITEM, name="the Varga ledger", first_turn=1, last_turn=2)
    )
    event(g, "T2.2", "Lucy hides the Varga ledger under the floor", ["lucy"], turn=2)
    event(
        g, "T2.3", "Lucy tells Maine she hid something under the floor", ["lucy", "maine"], turn=2
    )
    # a fact given to the wrong event: Maine knows the event, not the name
    chronicle(g, 2, fact("located_at", 7, obj=5, event=3, value="under the floor"))
    g.turn = 3
    block = H.actor_block(g, "maine", ["the Varga ledger"])
    assert lines(block) == []
    [left] = block.data.guarded
    assert left.span.lower() == "the varga ledger" or "varga" in left.span.lower()


# --- the builder -------------------------------------------------------------------------------------------------


def test_the_builders_take_the_sections_only_when_given(game):
    g = present(keyed(game), "lucy", "maine")
    chronicle(g, 1, fact("held_by", KEY, obj=LUCY))
    g.turn = 3
    from tests.test_facts import PlayerAction

    action = PlayerAction(summary="Kael waits", observable_by_npcs="Kael waits")
    off = P.actor_user(g, "maine", action)
    block = H.actor_block(g, "maine")
    on = P.actor_user(g, "maine", action, held=block.section)
    assert on.replace(block.section.render(), "") == off
    assert on.index("WHAT YOU HOLD") < on.index("JUST NOW")
