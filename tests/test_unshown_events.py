"""TASK-060: an accepted event the player was there for that the final prose does not show in full is cut to what it
shows, or leaves the ledger when it shows nothing of it."""

import asyncio

from agentic_tavern.game import prompts as P
from agentic_tavern.game.enums import UnshownKind
from agentic_tavern.game.llm_schemas import (
    AcceptedEvent,
    ActorProposal,
    Adjudication,
    BeatCandidate,
    ContinuityCheck,
    DirectorTurn,
    PlayerAction,
    UnshownEvent,
)
from agentic_tavern.game.turn import run_turn
from agentic_tavern.models import PLAYER_ID
from agentic_tavern.settings import GameSettings, Settings
from agentic_tavern.storage.games import GameStore
from tests.fakes import SETTINGS, FakeLLM, models, sheet

LINE = "Lucy presses a brass key stamped with a heron into the player's hand"
PRIVATE = "Lucy slips a note into her own coat, unseen"


def planner(unshown: list[UnshownEvent]) -> FakeLLM:
    return FakeLLM(
        {
            "interpreter": [PlayerAction(summary="Kael waits", physical_actions="waits")],
            "director": [DirectorTurn(candidates=[BeatCandidate(description="Lucy talks")])],
            "actor": [ActorProposal(intent="talk", speech_intent="the stairs", mood="calm")],
            "adjudicator": [
                Adjudication(
                    beat_sheet=sheet(),
                    turn_summary="Lucy steers Kael to the stairs.",
                    accepted_events=[
                        AcceptedEvent(
                            description=LINE,
                            actor_ids=["lucy"],
                            witness_ids=[PLAYER_ID, "lucy"],
                            public=True,
                        ),
                        AcceptedEvent(
                            description=PRIVATE,
                            actor_ids=["lucy"],
                            witness_ids=["lucy"],
                            public=False,
                        ),
                    ],
                )
            ],
            "continuity": [ContinuityCheck(unshown=unshown)],
        }
    )


def turn(game, unshown: list[UnshownEvent], settings: Settings = SETTINGS) -> FakeLLM:
    game.force_director = False
    p = planner(unshown)
    writer = FakeLLM({}, prose=['Lucy nods at the stairs. "Stairs."'])
    asyncio.run(run_turn(game, "I wait.", models(p, writer, settings=settings)))
    return p


def ids(game) -> dict[str, str]:
    return {e.description: e.id for e in game.ledger}


NAMED = [
    UnshownEvent(id="T1.1", kind=UnshownKind.ADDS, quote="stamped with a heron"),
    UnshownEvent(id="T1.2", kind=UnshownKind.ABSENT, quote="a note"),  # private: never struck
    UnshownEvent(id="T9.9", kind=UnshownKind.ABSENT, quote="no such event"),
]


def continuity_prompt(game) -> str:
    st = next(e.step for e in game.transcript if e.kind == "step" and e.step.name == "continuity")
    return st.calls[0].messages[0]["content"]


def test_the_check_gets_the_beats_events_by_id_with_the_private_one_marked(game):
    turn(game, [])
    prompt = continuity_prompt(game)
    assert f"[T1.1] {LINE}" in prompt
    assert f"[T1.2] {PRIVATE} {P.NOT_PERCEIVED}" in prompt


def test_a_named_event_the_player_saw_leaves_the_ledger_and_every_knowledge_list(game):
    turn(game, NAMED)
    assert LINE not in ids(game)
    assert all("T1.1" not in known for known in game.knowledge.values())
    [struck] = game.struck_events
    assert struck.event.id == "T1.1" and struck.event.description == LINE
    assert struck.kind == UnshownKind.ADDS and struck.quote == "stamped with a heron"
    assert PLAYER_ID in struck.knowers and "lucy" in struck.knowers
    validate = next(
        e.step for e in game.transcript if e.kind == "step" and e.step.name == "validate"
    )
    assert any("Struck 1 event(s)" in w and "T1.1" in w for w in validate.data["warnings"])


def test_an_event_the_player_does_not_know_is_never_struck(game):
    turn(game, NAMED)
    assert ids(game)[PRIVATE] == "T1.2"
    assert "T1.2" in game.knowledge["lucy"]
    assert [s.event.id for s in game.struck_events] == ["T1.1"]


def test_a_struck_event_reaches_no_later_prompt(game):
    turn(game, NAMED)
    p = planner([])
    p.outputs["adjudicator"][0].accepted_events = []
    asyncio.run(
        run_turn(
            game,
            "I follow her.",
            models(p, FakeLLM({}, prose=['Lucy leans in. "This way."'] * 3)),
        )
    )
    later = [
        c.messages[-1]["content"]
        for e in game.transcript
        if e.kind == "step" and e.turn == 2
        for c in e.step.calls
    ]
    assert later and not any("heron" in m for m in later)


def test_off_keeps_every_event_and_says_so(game):
    off = Settings(paths=SETTINGS.paths, game=GameSettings(strike_unshown_events=False))
    turn(game, NAMED, settings=off)
    assert ids(game)[LINE] == "T1.1" and "T1.1" in game.knowledge[PLAYER_ID]
    assert game.struck_events == []
    validate = next(
        e.step for e in game.transcript if e.kind == "step" and e.step.name == "validate"
    )
    assert any("kept" in w and "T1.1" in w for w in validate.data["warnings"])


def test_struck_events_are_saved_and_undo_takes_them_back(game, tmp_path):
    store = GameStore(tmp_path / "games")
    store.snapshot(game)  # before turn 1
    turn(game, NAMED)
    store.save(game)
    loaded = store.load(game.game_id)
    assert [s.event.id for s in loaded.struck_events] == ["T1.1"]
    before = store.pop_snapshot(loaded)
    assert before is not None and before.struck_events == []
    assert all(e.turn == 0 for e in before.ledger)  # the turn and its strike are both gone


def test_old_saves_load_with_no_struck_events(game):
    data = game.model_dump(mode="json")
    data.pop("struck_events")
    assert type(game).model_validate(data).struck_events == []


def test_a_quote_from_another_event_strikes_nothing(game):
    turn(
        game,
        [
            UnshownEvent(
                id="T1.1", kind=UnshownKind.ABSENT, quote="counts the seconds under her breath"
            )
        ],
    )
    assert ids(game)[LINE] == "T1.1" and game.struck_events == []


def test_the_players_own_event_is_never_struck(game):
    from agentic_tavern.game import knowledge as K
    from agentic_tavern.game.enums import EventSource
    from agentic_tavern.game.state import EventRecord

    turn(game, [])
    own = EventRecord(
        id="T1.9",
        turn=1,
        actor_ids=[PLAYER_ID],
        witness_ids=[PLAYER_ID, "lucy"],
        description="Kael pockets the brass key",
        source=EventSource.PLAYER,
    )
    game.ledger.append(own)
    assert K.strike(game, [UnshownEvent(id="T1.9", quote="pockets the brass key")]) == ([], [])
    assert own in game.ledger


def test_quote_in_event_needs_half_of_the_quotes_words():
    from agentic_tavern.game.knowledge import quote_in_event

    event = (
        "Gennady says the lift has not been theirs since the fourth floor, and carries the oysters"
    )
    assert quote_in_event("since the fourth floor", event)
    assert not quote_in_event("rather than Directorate money", event)
    assert not quote_in_event("", event)


CUT = "Lucy presses a brass key into the player's hand"


def test_a_named_event_partly_shown_keeps_its_id_and_knowers_with_the_shown_text(game):
    turn(
        game,
        [UnshownEvent(id="T1.1", kind=UnshownKind.ADDS, quote="stamped with a heron", shown=CUT)],
    )
    e = next(e for e in game.ledger if e.id == "T1.1")
    assert e.description == CUT
    assert "T1.1" in game.knowledge[PLAYER_ID] and "T1.1" in game.knowledge["lucy"]
    [rec] = game.struck_events
    assert rec.shown == CUT and rec.event.description == LINE
    validate = next(
        e.step for e in game.transcript if e.kind == "step" and e.step.name == "validate"
    )
    assert any("Corrected 1 event(s)" in w and "T1.1" in w for w in validate.data["warnings"])


def test_a_corrected_event_reaches_later_prompts_without_the_cut_part(game):
    turn(
        game,
        [UnshownEvent(id="T1.1", kind=UnshownKind.ADDS, quote="stamped with a heron", shown=CUT)],
    )
    p = planner([])
    p.outputs["adjudicator"][0].accepted_events = []
    asyncio.run(
        run_turn(
            game,
            "I follow her.",
            models(p, FakeLLM({}, prose=['Lucy leans in. "This way."'] * 3)),
        )
    )
    later = [
        c.messages[-1]["content"]
        for e in game.transcript
        if e.kind == "step" and e.turn == 2
        for c in e.step.calls
    ]
    assert any("brass key" in m for m in later)
    assert not any("heron" in m for m in later)


def test_a_correction_that_is_not_the_event_cut_down_keeps_the_event(game):
    bad = [
        # new words: not the event's own
        UnshownEvent(
            id="T1.1",
            quote="stamped with a heron",
            shown="Lucy hands over a silver locket and a map",
        ),
    ]
    turn(game, bad)
    assert ids(game)[LINE] == "T1.1" and game.struck_events == []
    validate = next(
        e.step for e in game.transcript if e.kind == "step" and e.step.name == "validate"
    )
    assert any("kept" in w and "T1.1" in w for w in validate.data["warnings"])


def test_correction_ok_needs_the_event_cut_down_without_the_quote():
    from agentic_tavern.game.knowledge import correction_ok

    def u(shown: str) -> UnshownEvent:
        return UnshownEvent(id="T1.1", quote="stamped with a heron", shown=shown)

    assert correction_ok(u(CUT), LINE)
    assert not correction_ok(u(LINE), LINE)  # not shorter, the quote still in it
    assert not correction_ok(u("Lucy presses a key stamped with a heron"), LINE)  # the quote kept
    assert not correction_ok(
        u("Lucy gives the player a gold watch and a pistol"), LINE
    )  # new words
    assert not correction_ok(u(""), LINE)


def test_a_correction_may_take_the_proses_words():
    from agentic_tavern.game.knowledge import correction_ok

    u = UnshownEvent(
        id="T1.1", quote="stamped with a heron", shown="Lucy hands the player a brass key"
    )
    assert not correction_ok(u, LINE)  # "hands" is not the event's word
    assert correction_ok(u, LINE, context='Lucy hands Kael a brass key. "Keep it."')
