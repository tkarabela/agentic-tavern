"""TASK-062: the fact store reads the card's seed events after the opening and a promoted character's backstory after
its turn, one call each, on the record lane; an older save gets them once; with facts off nothing is queued."""

import asyncio
from pathlib import Path

from agentic_tavern.game import facts as F
from agentic_tavern.game import knowledge as K
from agentic_tavern.game import migrations, record_lane, story
from agentic_tavern.game.enums import EntityKind
from agentic_tavern.game.llm_schemas import ChronicleFacts, NarrationPlan, PastEvent, Promotion
from agentic_tavern.game.stages import promote
from agentic_tavern.game.state import Entity
from agentic_tavern.settings import FactsSettings, Paths, Settings
from tests.fakes import FakeLLM, models, sheet
from tests.test_facts import LUCY, chronicle_steps, fact
from tests.test_newcomers import _patrick

ON = Settings(paths=Paths.under(Path("unused")), facts=FactsSettings(enabled=True))
OFF = Settings(paths=Paths.under(Path("unused")))
STOLE = ChronicleFacts(facts=[fact("history", LUCY, value="stole the shard")])


def opened(game, chronicler: list, settings: Settings = ON):
    planner = FakeLLM(
        {"opening": [NarrationPlan(beat_sheet=sheet(outcome=""))], "chronicler": list(chronicler)}
    )
    ctx = models(planner, FakeLLM({}, prose=['Lucy looks up. "Hey."']), settings=settings)
    asyncio.run(story.start_game(game, ctx))
    return planner, ctx


def test_the_opening_queues_its_seed_events_and_the_lane_reads_them_once(game):
    planner, ctx = opened(game, [STOLE, STOLE])
    assert game.facts_due == [F.OPENING] and game.seed_facts_queued
    assert (
        chronicle_steps(game) == []
    )  # not before the opening's prose: the lane reads them after it
    asyncio.run(record_lane.run_pending(game, ctx))
    [st] = chronicle_steps(game)
    seeds = [e.id for e in game.ledger if e.source == "seed"]
    assert st.name == "chronicle:o0" and st.title == "Facts · the card's backstory"
    assert st.data["events"] == seeds and planner.calls.count("facts: the card's backstory") == 1
    sent = st.calls[0].messages[0]["content"]
    assert (
        "Events (the story's background, before play):" in sent and "Lucy stole the shard" in sent
    )
    [f] = game.facts
    assert f.event_id == "e1"
    assert F.holders(game, f) == K.knowers(next(e for e in game.ledger if e.id == "e1"))
    # nothing again: the lane run again, the next turn's queue, the unit read again
    asyncio.run(record_lane.run_pending(game, ctx))
    game.turn = 1
    record_lane.queue_turn(game, ctx)
    assert game.facts_due == ["t1"]
    asyncio.run(F.chronicle(game, ctx, F.seed_unit(game)))
    assert len(chronicle_steps(game)) == 1 and len(game.facts) == 1


def test_with_facts_off_the_opening_queues_nothing(game):
    planner, ctx = opened(game, [], settings=OFF)
    asyncio.run(record_lane.run_pending(game, ctx))
    assert game.facts_due == [] and not game.seed_facts_queued and chronicle_steps(game) == []
    assert "facts: the card's backstory" not in planner.calls


def test_a_promotion_queues_its_backstory_after_the_turn_its_seed_events_follow(game):
    cid = _patrick(game)
    game.seed_facts_queued = True  # the opening's were read
    planner = FakeLLM(
        {
            "promote": [
                Promotion(
                    name="Patrick Moore",
                    summary="Lucy's former lab partner.",
                    backstory_events=[
                        PastEvent(
                            description="Patrick and Lucy were lab partners and fell out over a project",
                            actor_ids=["Patrick", "Lucy"],
                        )
                    ],
                )
            ],
            "chronicler": [
                ChronicleFacts(facts=[fact("history", LUCY, value="lab partner, fell out")])
            ],
        }
    )
    ctx = models(planner, settings=ON)
    asyncio.run(promote.promote_character(game, ctx, cid, "Lucy's lab partner"))
    assert game.facts_due == [f"b:{cid}"]
    record_lane.queue_turn(game, ctx)  # the turn's commit, after the promotion
    assert game.facts_due == [f"t{game.turn}", f"b:{cid}"]
    game.facts_due = [f"b:{cid}"]  # this test's turn has no accepted events of its own to read
    asyncio.run(record_lane.run_pending(game, ctx))
    [st] = chronicle_steps(game)
    assert st.name == f"chronicle:b:{cid}" and st.title == "Facts · Patrick Moore's backstory"
    assert st.data["events"] == [f"{cid}.b1"]
    [f] = game.facts
    assert f.event_id == f"{cid}.b1" and F.holders(game, f) == sorted([cid, "lucy"])


def test_a_seed_unit_lists_the_things_the_registry_has_now_not_by_turn(game):
    game.entities += [
        Entity(id="i8", kind=EntityKind.ITEM, name="a lab notebook", first_turn=30, last_turn=30),
        Entity(id="i9", kind=EntityKind.ITEM, name="a burnt letter", first_turn=2, gone="burned"),
    ]
    sent = F.build(game, F.seed_unit(game)).user
    assert "a lab notebook" in sent and "a burnt letter" not in sent
    # a play unit keeps its turn window (here, turn 0)
    assert "a lab notebook" not in F.build(game, F.Unit("t0", game.ledger[:1])).user


def test_an_older_save_gets_its_seed_units_once_before_the_next_turn(game):
    data = game.model_dump()
    data["facts_due"] = [3]  # TASK-056 queued turn numbers
    data.pop("seed_facts_queued")
    loaded = migrations.load_game(data)
    assert loaded.facts_due == ["t3"] and not loaded.seed_facts_queued
    loaded.turn = 4
    ctx = models(FakeLLM({}), settings=ON)
    record_lane.queue_turn(loaded, ctx)
    assert loaded.facts_due == [F.OPENING, "t3", "t4"] and loaded.seed_facts_queued
    loaded.turn = 5
    record_lane.queue_turn(loaded, ctx)
    assert loaded.facts_due == [F.OPENING, "t3", "t4", "t5"]


def test_the_backstory_units_keys_and_labels(game):
    cid = _patrick(game)
    assert F.unit_for(game, f"b:{cid}").events == [] and F.promoted(game) == []
    assert F.span(game, F.unit_for(game, "t3")) == "turn 3"
    assert F.span(game, F.Unit("s2", [])) == "scene 3"
