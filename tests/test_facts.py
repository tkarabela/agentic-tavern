"""TASK-056: the fact store: code maps the chronicler's numbers to ids and refuses what does not hold, supersedes and
ends in code, derives the holders from who knows the event; the chronicler reads accepted events only, at either
cadence; off calls nothing; undo, swipes and forks cut the log."""

import asyncio

from agentic_tavern import replay as R
from agentic_tavern.game import facts as F
from agentic_tavern.game import places as PL
from agentic_tavern.game import record_lane, transcript
from agentic_tavern.game.context import TurnContext
from agentic_tavern.game.enums import EntityKind, EntryKind
from agentic_tavern.game.llm_schemas import (
    AcceptedEvent,
    ActorProposal,
    Adjudication,
    BeatCandidate,
    ChronicleFact,
    ChronicleFacts,
    DirectorTurn,
    PlayerAction,
    Rejection,
    SceneUpdate,
)
from agentic_tavern.game.stages.commit import commit
from agentic_tavern.game.state import Entity, EventRecord, FactRecord, LastAction
from agentic_tavern.game.turn import run_turn
from agentic_tavern.llm.models import Models
from agentic_tavern.models import PLAYER_ID
from agentic_tavern.settings import FactsSettings, MemorySettings, Paths, Settings
from tests.fakes import sheet
from tests.test_replay import PLANNER, WRITER, Scripted, saved

# the request's entity numbers in the test card: 1 Kael (the player), 2 Lucy, 3 Maine, 4 Kiwi, 5 the bar, then
# the things in play (the card's shard, i1, is last named at turn 0)
KAEL, LUCY, MAINE, KIWI, KEY = 1, 2, 3, 4, 6
ON = FactsSettings(enabled=True)
SCENE = FactsSettings(enabled=True, cadence="scene", close="off")  # TASK-072 tests its close


def event(
    game, eid: str, text: str, knowers: list[str], *, turn: int = 1, scene: int = 0
) -> EventRecord:
    e = EventRecord(
        id=eid,
        turn=turn,
        scene=scene,
        actor_ids=[knowers[0]],
        witness_ids=knowers,
        description=text,
    )
    game.ledger.append(e)
    for cid in knowers:
        game.knowledge.setdefault(cid, []).append(eid)
    return e


def fact(
    predicate: str, subject: int, *, event: int = 1, obj: int | None = None, **kw
) -> ChronicleFact:
    return ChronicleFact(event=event, subject=subject, predicate=predicate, object=obj, **kw)


def chronicle(game, turn: int, *facts: ChronicleFact) -> tuple[list[FactRecord], list]:
    return F.apply(game, F.build(game, F.turn_unit(game, turn)), ChronicleFacts(facts=list(facts)))


def keyed(game):
    """The brass key (i9), in play since turn 1; Lucy hands it to Kael in front of Maine; Kiwi saw only turn 1."""
    game.entities.append(
        Entity(id="i9", kind=EntityKind.ITEM, name="the brass key", first_turn=1, last_turn=3)
    )
    event(
        game,
        "T1.1",
        "Lucy shows everyone the brass key on her belt",
        ["lucy", "maine", "kiwi", PLAYER_ID],
    )
    event(game, "T2.1", "Lucy hands Kael the brass key", ["lucy", "maine", PLAYER_ID], turn=2)
    game.turn = 2
    return game


# --- code decides -------------------------------------------------------------------------------------------


def test_a_single_valued_fact_replaces_the_open_one_and_the_holders_are_the_knowers(game):
    g = keyed(game)
    [held] = chronicle(g, 1, fact("held_by", KEY, obj=LUCY))[0]
    [moved] = chronicle(g, 2, fact("held_by", KEY, obj=KAEL))[0]
    assert (held.id, held.event_id, held.object_id, held.text) == (
        "F1.1",
        "T1.1",
        "lucy",
        "the brass key held_by Lucy Kushinada",
    )
    assert (held.valid_from, held.valid_to, held.closed_by) == (1, 2, moved.id)
    assert moved.valid_to is None and moved.object_id == PLAYER_ID
    assert F.holders(g, held) == sorted(["kiwi", "lucy", "maine", PLAYER_ID])
    assert F.holders(g, moved) == sorted(["lucy", "maine", PLAYER_ID])
    assert [v.fact.id for v in F.facts_now(g)] == [moved.id]
    # Kiwi missed the hand-over: it still holds the old version, and is the one who does
    [kiwi] = F.held_facts(g, "kiwi")
    assert (kiwi.fact.id, kiwi.status) == (held.id, "outdated")
    assert {h.fact.id: h.status for h in F.held_facts(g, "maine")} == {
        held.id: "past",
        moved.id: "current",
    }
    [stale] = F.outdated_holders(g)
    assert (stale.fact.id, stale.closed_by.id, stale.holders) == (held.id, moved.id, ["kiwi"])


def test_a_claim_is_held_as_a_claim_and_replaces_nothing(game):
    g = keyed(game)
    chronicle(g, 1, fact("name", LUCY, value="Lucy"))
    [claim], _ = chronicle(g, 2, fact("name", LUCY, value="Ilse", kind="claim", speaker=LUCY))
    assert (claim.kind, claim.speaker, claim.provenance) == ("claim", "lucy", "told_by")
    assert [f.value for f in F.open_facts(g)] == ["Lucy", "Ilse"]


def test_ends_closes_the_open_facts_it_names_and_is_refused_when_there_are_none(game):
    g = keyed(game)
    chronicle(g, 1, fact("promised", LUCY, obj=KAEL, value="the key by midnight"))
    added, refused = chronicle(
        g,
        2,
        fact("promised", LUCY, obj=KAEL, value="kept", ends=True),
        fact("owes", MAINE, obj=KAEL, value="forty eddies", ends=True),
    )
    [end] = added
    assert end.kind == "ends" and g.facts[0].closed_by == end.id and F.open_facts(g) == []
    assert [r.reason for r in refused] == [
        "ends: no fact recorded with that subject, predicate and object is open"
    ]


def test_other_and_multi_valued_facts_add_up(game):
    g = keyed(game)
    chronicle(g, 1, fact("other", LUCY, value="hums"), fact("goal", LUCY, value="leave"))
    chronicle(g, 2, fact("other", LUCY, value="limps"), fact("goal", LUCY, value="stay"))
    assert len(F.open_facts(g)) == 4


def test_unknown_numbers_and_predicates_are_refused(game):
    g = keyed(game)
    added, refused = chronicle(
        g,
        2,
        fact("claim", LUCY),
        fact("held_by", 99),
        fact("held_by", KEY, obj=99),
        fact("held_by", KEY, event=7),
        fact("name", LUCY, kind="claim"),
        ChronicleFact(event=1, predicate="name", value="x"),
        ChronicleFact(event=1, subject_new="the night porter", predicate="status", value="dead"),
    )
    assert [r.reason for r in refused] == [
        "predicate “claim” is not in the list",
        "subject 99 is not in the entity list",
        "object 99 is not in the entity list",
        "event 7 is not in the list",
        "a claim without a speaker from the entity list",
        "no subject",
    ]
    [porter] = added
    assert (porter.subject_id, porter.subject_name, porter.text) == (
        "",
        "the night porter",
        "the night porter status: dead",
    )


def test_the_request_numbers_the_entities_and_lists_the_held_facts(game):
    g = keyed(game)
    chronicle(g, 1, fact("held_by", KEY, obj=LUCY))
    req = F.build(g, F.turn_unit(g, 2))
    assert [r.id for r in req.refs] == [PLAYER_ID, "lucy", "maine", "kiwi", "p1", "i9"]
    assert "6. [thing] the brass key" in req.user
    assert "Facts already recorded about them:\n- 6 held_by -> 2: " in req.user
    assert (
        "Events (turn 2, turns 2 to 2):\n1. [turn 2, gm, by Lucy Kushinada] Lucy hands Kael the brass key"
        in req.user
    )
    assert "- held_by (single; thing -> person): who has the thing on them or in hand" in req.system
    # a thing out of play in the span is not numbered; a held fact names it
    next(e for e in g.entities if e.id == "i9").last_turn = 1
    user = F.build(g, F.turn_unit(g, 2)).user
    assert (
        "the brass key (" not in user
        and "6. [thing]" not in user
        and '- "the brass key" held_by -> 2: ' in user
    )


def test_the_prompt_holds_the_players_own_and_undertakings_and_makes_a_guess_a_claim():
    """TASK-073: the player's own sphere is established even in passing; their word about others, the people of their
    past included, is their claim; an undertaking is a promise with its condition."""
    s = F.system_prompt()
    assert "What the player's character says of their own is never a passing remark" in s
    assert "themselves, their past, their family, their home and their belongings" in s
    assert "who the people of their past were" not in s
    assert 'is a "claim" with the player\'s character as speaker' in s
    assert "the people of their own past included" in s
    assert "about what someone is doing or wants" in s
    assert 'whatever an event says the player\'s character "claims"' in s
    assert "says they will do or see to themselves is promised, even in passing" in s
    assert "with its condition in value" in s
    assert "Terms the other side accepts are agreed." in s


# --- the lane -----------------------------------------------------------------------------------------------


def _json(*xs) -> list[str]:
    return [x.model_dump_json() for x in xs]


REJECTED = "Lucy pockets the ledger of debts"
STRUCK = "Lucy adds that the vault code is 4471"


def a_turn(*, close: bool) -> dict[str, list]:
    """One turn: Lucy's promise (accepted), the player's grab at the ledger (rejected)."""
    return {
        "interpreter": _json(
            PlayerAction(
                summary="Kael asks Lucy for a deal",
                speech="Deal?",
                observable_by_npcs="Kael: Deal?",
                addressed_character_ids=["lucy"],
                materiality="material",
            )
        ),
        "director": _json(DirectorTurn(candidates=[BeatCandidate(description="Lucy deals")])),
        "actor": _json(
            ActorProposal(intent="deal", speech_intent="a promise", mood="sly"),
            ActorProposal(intent="watch", mood="bored"),
        ),
        "adjudicator": _json(
            Adjudication(
                beat_sheet=sheet(),
                turn_summary="Lucy promises.",
                scene_closed=close,
                scene_summary="Lucy promised Kael the shard." if close else "",
                accepted_events=[
                    AcceptedEvent(
                        description="Lucy promises Kael the shard by midnight",
                        actor_ids=["lucy"],
                        witness_ids=[PLAYER_ID, "lucy", "maine"],
                    )
                ],
                rejected=[Rejection(source="lucy", proposal=REJECTED, reason="not now")],
            )
        ),
    }


def play(
    game,
    tmp_path,
    turns: list[dict],
    chronicler: list[str],
    facts: FactsSettings = ON,
    *,
    seed: bool = True,
) -> Settings:
    settings = Settings(paths=Paths.under(tmp_path), planner=PLANNER, writer=WRITER, facts=facts)
    script: dict[str, list] = {"chronicler": list(chronicler)}
    for t in turns:
        for stage, answers in t.items():
            script.setdefault(stage, []).extend(answers)
    planner = Scripted(PLANNER, script)
    writer = Scripted(WRITER, {"writer": ['Lucy smiles. "By midnight."'] * len(turns)})
    ctx = TurnContext(Models(planner, writer), settings)
    transcript.add(game, EntryKind.NARRATION, text="the opening")
    game.seed_facts_queued = seed  # False: the seed events' facts are read first (TASK-062)
    for _ in turns:
        game.force_director = True
        game.last_action = LastAction(text="Deal?")
        asyncio.run(run_turn(game, "Deal?", ctx))
        asyncio.run(record_lane.run_pending(game, ctx))  # as sessions run it after the turn
    return settings


def chronicle_steps(game):
    return [e.step for e in game.transcript if e.step and e.step.name.startswith("chronicle:")]


PROMISED = ChronicleFacts(facts=[fact("promised", LUCY, obj=KAEL, value="the shard by midnight")])


def test_per_turn_one_call_a_turn_over_its_accepted_events_only(game, tmp_path):
    play(
        game,
        tmp_path,
        [a_turn(close=False), a_turn(close=False)],
        _json(PROMISED, ChronicleFacts()),
    )
    steps = chronicle_steps(game)
    assert [s.name for s in steps] == ["chronicle:t1", "chronicle:t2"]
    assert [len(s.calls) for s in steps] == [1, 1]
    sent = steps[0].calls[0].messages[1]["content"]
    assert "Lucy promises Kael the shard by midnight" in sent and REJECTED not in sent
    assert steps[0].calls[0].stage == "chronicler"
    [f] = game.facts
    assert (f.event_id, f.subject_id, f.object_id) == ("T1.1", "lucy", PLAYER_ID)
    assert F.holders(game, f) == sorted([PLAYER_ID, "lucy", "maine"])
    assert game.facts_due == [] and game.record_due == []


def test_per_scene_one_call_at_each_close_over_the_scene(game, tmp_path):
    play(
        game,
        tmp_path,
        [a_turn(close=False), a_turn(close=True), a_turn(close=True)],
        _json(PROMISED, ChronicleFacts()),
        facts=SCENE,
    )
    steps = chronicle_steps(game)
    assert [s.name for s in steps] == ["chronicle:s0", "chronicle:s1"]
    assert [s.data["events"] for s in steps] == [["T1.1", "T2.1"], ["T3.1"]]
    assert game.facts_due == []


def test_a_refusal_is_shown_to_one_retry_and_logged_if_it_stays(game, tmp_path):
    bad = ChronicleFacts(facts=[fact("promise", LUCY, obj=KAEL, value="the shard")])
    play(game, tmp_path, [a_turn(close=False)], _json(bad, bad))
    [st] = chronicle_steps(game)
    assert len(st.calls) == 2
    assert "predicate “promise” is not in the list" in st.calls[1].messages[-1]["content"]
    [r] = game.refused_facts
    assert (r.unit, r.reason) == ("t1", "predicate “promise” is not in the list")
    assert game.facts == []


def test_a_struck_event_never_reaches_the_chronicler(game, tmp_path):
    turn = a_turn(close=False)
    adj = Adjudication.model_validate_json(turn["adjudicator"][0])
    adj.accepted_events.append(
        AcceptedEvent(description=STRUCK, actor_ids=["lucy"], witness_ids=[PLAYER_ID, "lucy"])
    )
    turn["adjudicator"] = [adj.model_dump_json()]
    unshown = '{"unshown": [{"id": "T1.2", "kind": "adds", "quote": "the vault code is 4471", "shown": ""}]}'
    turn["continuity"] = [unshown]
    play(game, tmp_path, [turn], _json(PROMISED))
    assert [s.event.id for s in game.struck_events] == ["T1.2"]
    sent = chronicle_steps(game)[0].calls[0].messages[1]["content"]
    assert "4471" not in sent and chronicle_steps(game)[0].data["events"] == ["T1.1"]


def test_a_failed_call_adds_nothing_and_the_game_goes_on(game, tmp_path):
    play(game, tmp_path, [a_turn(close=False)], ["not json", "no", "nope"])
    assert game.facts == [] and game.facts_due == []
    assert {s.status for s in chronicle_steps(game)} == {"error"}


def test_off_queues_nothing_and_calls_nothing(game, tmp_path):
    play(game, tmp_path, [a_turn(close=True)], [], facts=FactsSettings())
    assert game.facts_due == [] and game.record_due == [] and chronicle_steps(game) == []


def test_scene_cadence_and_consolidation_share_the_scene_queue(game, tmp_path):
    settings = Settings(
        paths=Paths.under(tmp_path),
        planner=PLANNER,
        writer=WRITER,
        facts=SCENE,
        memory=MemorySettings(consolidation=True),
    )
    ctx = TurnContext(Models(Scripted(PLANNER, {}), Scripted(WRITER, {})), settings)
    game.seed_facts_queued = True  # the opening's seed events were queued (TASK-062)
    record_lane.queue_scene(game, ctx, 0)
    record_lane.queue_scene(game, ctx, 0)
    record_lane.queue_turn(game, ctx)
    assert game.record_due == [0] and game.facts_due == []


def test_a_game_with_its_facts_replays_identically(game, tmp_path):
    from tests.test_consolidation import story_start

    settings = play(game, tmp_path, [a_turn(close=False)], _json(PROMISED))
    recorded, calls = saved(game, tmp_path)
    start = story_start(recorded)
    start.seed_facts_queued = (
        True  # as recorded: play() starts with the seed events read (TASK-062)
    )
    result = asyncio.run(R.replay(recorded, calls, settings, start=start))
    assert result.divergences == []
    assert [f.text for f in result.game.facts] == [f.text for f in recorded.facts]


def test_old_saves_load_with_no_facts(game):
    data = game.model_dump()
    for k in ("facts", "facts_due", "refused_facts"):
        data.pop(k)
    loaded = type(game).model_validate(data)
    assert loaded.facts == [] and loaded.facts_due == [] and loaded.refused_facts == []


def test_a_subject_given_by_name_is_the_registry_entity_it_names(game):
    g = keyed(game)
    next(e for e in g.entities if e.id == "i9").last_turn = 1  # out of play at turn 2: not numbered
    chronicle(g, 1, fact("held_by", KEY, obj=LUCY))
    [moved], _ = chronicle(
        g, 2, ChronicleFact(event=1, subject_new="The brass key", predicate="held_by", object=KAEL)
    )
    assert (moved.subject_id, moved.subject_name) == ("i9", "")
    assert g.facts[0].closed_by == moved.id  # so it replaces the version held before
    [lucy], _ = chronicle(
        g, 2, ChronicleFact(event=1, subject_new="Lucy", predicate="goal", value="x")
    )
    assert lucy.subject_id == "lucy"


def test_a_thing_listed_again_reworded_is_one_subject_so_its_facts_supersede(game):
    """TASK-061: the writ left out of a list and listed again reworded keeps its id (``places.far_alike``), so the
    fact about its later state replaces the one before (EXP-091.F7: split ids defeated supersession)."""

    def listed(*lines: str) -> None:
        game.turn += 1
        commit(game, {}, Adjudication(scene_update=SceneUpdate(objects=list(lines))))

    listed("the Hollow Court's writ, wax broken, in Lucy's hand", "a stub of candle")
    writ, candle = (t.id for t in PL.things(game, game.scene.place_id))
    event(game, "T1.1", "Lucy lifts the Hollow Court's writ", ["lucy", PLAYER_ID], turn=1)
    chronicle(
        game,
        1,
        ChronicleFact(
            event=1,
            subject_new="the Hollow Court's writ, wax broken, in Lucy's hand",
            predicate="held_by",
            object=LUCY,
        ),
    )
    listed(f"[{candle}] a stub of candle")  # the writ left out
    listed(f"[{candle}] a stub of candle", "the Hollow Court writ, lying flat on the counter")
    event(game, "T3.1", "Lucy hands Kael the Hollow Court writ", ["lucy", PLAYER_ID], turn=3)
    [moved], _ = chronicle(
        game,
        3,
        ChronicleFact(
            event=1,
            subject_new="the Hollow Court writ, lying flat on the counter",
            predicate="held_by",
            object=KAEL,
        ),
    )
    assert moved.subject_id == writ == game.facts[0].subject_id
    assert game.facts[0].closed_by == moved.id
