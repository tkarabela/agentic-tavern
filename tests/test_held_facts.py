"""TASK-067: held facts in the prompts. The actor is shown what it holds about who is here, an old version as a current
one, with where it has each from; the director and the adjudicator are shown what holds, who still holds an old
version and what was only said; each block keeps to its ceiling; the guard leaves out a line the viewer cannot know;
the setting lists the roles, and an empty list changes no prompt."""

import pytest

from agentic_tavern.game import budget as B
from agentic_tavern.game import held as H
from agentic_tavern.game import prompts as P
from agentic_tavern.game.enums import EntityKind, EventScope, EventSource
from agentic_tavern.game.state import Entity, EventRecord
from agentic_tavern.models import PLAYER_ID
from agentic_tavern.settings import FactsSettings, SettingsError
from tests.test_facts import KAEL, KEY, LUCY, MAINE, chronicle, event, fact, keyed
from tests.test_settings import _load


def present(game, *ids: str):
    game.scene.present_character_ids = [PLAYER_ID, *ids]
    return game


def lines(block: H.Block) -> list[str]:
    return list(block.section.items)


# --- the setting -----------------------------------------------------------------------------------------------


def test_the_setting_is_a_list_of_roles_empty_by_default(tmp_path):
    assert FactsSettings().prompts == ()
    s = _load(tmp_path, '[facts]\nenabled = true\nprompts = ["actor", "adjudicator"]\n')
    assert s.facts.prompts == ("actor", "adjudicator")


@pytest.mark.parametrize(
    ("text", "why"),
    [
        ('[facts]\nenabled = true\nprompts = ["writer"]\n', "unknown role"),
        ('[facts]\nprompts = ["actor"]\n', "enabled is false"),
    ],
)
def test_an_unknown_role_or_a_role_without_the_store_is_a_settings_error(tmp_path, text, why):
    with pytest.raises(SettingsError, match=why):
        _load(tmp_path, text)


def test_the_rules_anchor_on_one_line_of_each_system_prompt(game):
    assert P.ACTOR_SYSTEM.count(P.ACTOR_FACTS_ANCHOR) == 1
    assert P.DIRECTOR_SYSTEM.count(H.DIRECTOR_ANCHOR) == 1
    assert P.ADJUDICATOR_SYSTEM.count(H.ADJUDICATOR_ANCHOR) == 1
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
    assert H.outdated(g, H.here(g)) == []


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


# --- the director's and the adjudicator's block -----------------------------------------------------------------


def test_the_omniscient_block_lists_who_still_holds_an_old_version(game):
    g = present(keyed(game), "lucy", "maine", "kiwi")
    chronicle(g, 1, fact("held_by", KEY, obj=LUCY), fact("state", KEY, value="polished"))
    chronicle(g, 2, fact("held_by", KEY, obj=KAEL), fact("state", KEY, value="rusty"))
    g.turn = 3
    block = H.planner_block(g)
    text = block.section.render()
    assert text.startswith(
        "FACTS (the record, up to turn 2, about who and what is here):\nWho still holds an old version:\n"
    )
    assert (
        "Who still holds an old version:\n- Kiwi still believes [F1.1] Lucy Kushinada has the brass key [i9] "
        "(turn 1); since turn 2: [F2.1]" in text
    )
    assert "Kiwi was not there." in text
    assert "polished" not in text.split("What holds:")[0]  # a state's old version is not listed
    assert block.data.outdated == ["F1.1:kiwi"]


def test_a_claim_stands_beside_the_record(game):
    g = present(keyed(game), "lucy", "maine")
    chronicle(g, 1, fact("name", LUCY, value="Lucy"))
    chronicle(g, 2, fact("name", LUCY, value="Ilse", kind="claim", speaker=LUCY))
    g.turn = 3
    text = H.planner_block(g).section.render()
    assert (
        "What was only said:\n- [F2.1] Lucy Kushinada says: Lucy Kushinada is called Ilse (turn 2; heard by "
        in text
    )
    assert "— the record: [F1.1] Lucy Kushinada is called Lucy" in text


def test_the_omniscient_block_keeps_to_its_ceiling(game):
    g = present(keyed(game), "lucy", "maine")
    chronicle(
        g, 1, *(fact("looks", LUCY, value=f"detail number {i} of her coat") for i in range(80))
    )
    g.turn = 3
    block = H.planner_block(g, ceiling=200)
    assert B.tokens(block.section.render()) <= 200 and block.data.over_ceiling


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
