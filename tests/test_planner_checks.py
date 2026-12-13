"""Deterministic checks of the planner's answers (``game.planner_checks``) and the stages that use them."""

import asyncio

from agentic_tavern.game import planner_checks as PC
from agentic_tavern.game.enums import EntryKind
from agentic_tavern.game.llm_schemas import (
    AcceptedEvent,
    ActorDirection,
    ActorProposal,
    Adjudication,
    BeatSheet,
    DirectorTurn,
    Moment,
    SceneUpdate,
)
from agentic_tavern.game.stages import Turn
from agentic_tavern.game.stages import adjudicator as adjudicator_stage
from agentic_tavern.game.state import Entry, StepInfo
from tests.fakes import FakeLLM, models

# the conftest game: player Kael; Lucy and Maine present, Kiwi not


def test_the_beat_sheet_must_call_the_player_you(game):
    res = Adjudication(
        beat_sheet=BeatSheet(
            outcome="Kael's knife misses.",  # a possessive is still the name
            moments=[Moment(who="lucy", does="hands Kael the shard", says='calls out "Kael!"')],
            may_state=["The shard is warm."],
            closing_hook="She watches you.",
        )
    )
    problems = PC.adjudication_problems(game, {"lucy": ActorProposal(intent="x")}, res)
    assert [p.split(" calls")[0] for p in problems] == [
        "beat_sheet.outcome",
        "beat_sheet.moments[0].does",
    ]  # 'says' is speech: an NPC may use the name
    assert 'write "you"' in problems[0]


def test_moments_only_for_who_is_here_and_lines_only_for_who_acted(game):
    res = Adjudication(
        beat_sheet=BeatSheet(
            moments=[
                Moment(who="kiwi", does="waves from the door"),
                Moment(who="maine", says="tells you to leave"),
                Moment(who="player", does="you nod"),
                Moment(who="lucy", does="smiles"),
                Moment(who="the barman", says="last orders"),
            ]
        )
    )
    problems = PC.adjudication_problems(game, {}, res)
    assert len(problems) == 2
    assert "Kiwi (kiwi), who is not present" in problems[0]
    assert "scripts the player" in problems[1]
    # arriving in this beat makes Kiwi present
    res.scene_update = SceneUpdate(add_present_ids=["kiwi"])
    assert not any("Kiwi" in p for p in PC.adjudication_problems(game, {}, res))
    # lines for an actor who made no proposal are dropped in code, not retried; the barman is no actor
    assert PC.fix_silent_lines(game, {}, res) == [
        "dropped lines of NPCs who made no proposal: Maine"
    ]
    assert [m.who for m in res.beat_sheet.moments] == ["kiwi", "player", "lucy", "the barman"]
    assert res.beat_sheet.moments[-1].says == "last orders"


def test_witnesses_include_the_actor(game):
    res = Adjudication(
        accepted_events=[
            AcceptedEvent(
                description="Lucy pockets the shard", actor_ids=["lucy"], witness_ids=["player"]
            ),
            AcceptedEvent(description="Maine nods", actor_ids=["Maine"], witness_ids=["maine"]),
        ]
    )
    assert PC.fix_witnesses(game, res) == ["added actors to their events' witnesses: lucy"]
    assert res.accepted_events[0].witness_ids == ["player", "lucy"]
    assert res.accepted_events[1].witness_ids == ["maine"]  # a name and an id of the same person


def test_director_directions_only_for_present_or_entering(game):
    d = DirectorTurn(
        actor_directions=[
            ActorDirection(character_id="kiwi", note="x"),
            ActorDirection(character_id="lucy", note="y"),
        ],
        urgent_character_ids=["kiwi", "maine"],
    )
    problems = PC.director_problems(game, d)
    assert len(problems) == 2 and all("Kiwi (kiwi) is not present" in p for p in problems)
    assert PC.fix_director(game, d) == ["dropped directions for absent characters: Kiwi"]
    assert [a.character_id for a in d.actor_directions] == ["lucy"]
    assert d.urgent_character_ids == ["maine"]
    entering = DirectorTurn(
        enter_character_ids=["kiwi"],
        actor_directions=[ActorDirection(character_id="kiwi", note="x")],
        urgent_character_ids=["kiwi"],
    )
    assert PC.director_problems(game, entering) == []
    assert PC.fix_director(game, entering) == []


def test_actors_do_not_decide_what_the_player_does(game):
    def problems(**kw):
        return PC.actor_problems(game, "lucy", ActorProposal(intent="x", **kw))

    assert problems(action="Kael hands over the shard.")
    assert problems(proposed_events=["Lucy smiles. You agree to the deal."])
    assert problems(action="*the player sits down*")
    assert not problems(action="I slide the shard toward Kael.")
    assert not problems(action="Kael's glass gets a refill.")  # about the glass
    assert not problems(action='says "Kael, sit down."')  # speech is not narration
    assert not problems(proposed_events=["Lucy blocks the door"])


def test_an_actor_saying_again_its_own_earlier_line_is_sent_back(game):
    """TASK-115.3: the speech against the character's own earlier speech (its actor steps' summaries), on earlier
    turns only; another character's line, a short line, a pointer back and something new pass."""
    said = "The price is forty crowns, paid tonight, and not a copper less, Kael."

    def spoke(turn: int, cid: str, text: str) -> None:
        summary = f"[calm] name the price says: {text} *taps the table*"
        step = StepInfo(name=f"actor:{cid}", summary=summary)
        n = len(game.transcript)
        game.transcript.append(Entry(id=n, seq=n, turn=turn, kind=EntryKind.STEP, step=step))

    def problems(speech: str) -> list[str]:
        return PC.actor_problems(game, "lucy", ActorProposal(intent="x", speech_intent=speech))

    game.turn = 5
    spoke(3, "lucy", said)
    spoke(4, "maine", "I will pay what Lucy asks, forty crowns tonight.")
    assert PC.own_lines(game, "lucy") == [(3, said)]
    again = "I said it plainly: the price is forty crowns, paid tonight, and not a copper less."
    found = problems(again)
    assert len(found) == 1 and "already said at T3" in found[0]
    assert not problems("Forty crowns. You heard me.")  # short
    assert not problems(
        "My price stands as I gave it. Now, who sent you to my bar?"
    )  # a pointer, then new
    assert not PC.actor_problems(  # Maine's own line is not Lucy's
        game, "maine", ActorProposal(intent="x", speech_intent=again)
    )
    spoke(5, "lucy", "Something else entirely that she says this turn, at length and more.")
    assert PC.own_lines(game, "lucy") == [(3, said)]  # this turn's own step is not an earlier line


def test_the_adjudicator_stage_fixes_witnesses_and_shows_rule_breaks_back(game):
    bad = Adjudication(
        accepted_events=[
            AcceptedEvent(description="Lucy leaves", actor_ids=["lucy"], witness_ids=["player"])
        ],
        beat_sheet=BeatSheet(outcome="Kael sees her go.", closing_hook="The door swings."),
    )
    checks: list[list[str]] = []

    class Checking(FakeLLM):
        async def structured(self, *, check=None, **kw):
            result = await super().structured(**kw)
            checks.append(list(check(result)) if check else [])
            return result

    planner = Checking({"adjudicator": [bad]})
    entry = Entry(id=0, seq=0, turn=game.turn, kind=EntryKind.PLAYER)
    turn = Turn(text="hi", first=len(game.transcript), player_entry=entry)
    asyncio.run(adjudicator_stage.run(game, models(planner), turn))
    assert (
        checks and "beat_sheet.outcome" in checks[0][0]
    )  # the stage passes its check to the client
    assert turn.res.accepted_events[0].witness_ids == ["player", "lucy"]
    step = game.transcript[-1].step
    assert step is not None and "added actors to their events' witnesses" in step.summary
