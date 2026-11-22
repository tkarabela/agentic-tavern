"""TASK-026: a reveal resting on an attempt the adjudicator rejected is not stored as something an NPC knows.

Built from a recorded turn (EXP-038.F8.d): the player's ghost tried to put a brass badge on the table, the adjudicator
rejected it ("cannot produce solid matter"), and the actor's reveal "concealing the brass badge" was stored anyway,
because only the player's attempt was in ``rejected``. The adjudicator now rejects such a reveal under the actor's
own source, and commit leaves it out.
"""

from agentic_tavern.game import prompts as P
from agentic_tavern.game.llm_schemas import (
    AcceptedEvent,
    ActorProposal,
    Adjudication,
    Rejection,
    Reveal,
)
from agentic_tavern.game.stages.commit import commit

BADGE = "A small brass badge stamped TALLOW SEAL appears on the cloth under Lucy's palm."
CONCEALED = "Lucy is deliberately concealing the brass badge from Maine."
NOTHING_SOLID = AcceptedEvent(
    description="Nothing solid appears: the cloth goes cold in one small round patch under Lucy's hand.",
    actor_ids=["player"],
    witness_ids=["player", "lucy"],
    public=False,
)


def _proposals() -> dict[str, ActorProposal]:
    return {
        "lucy": ActorProposal(
            intent="palm the badge before Maine sees it",
            reveals=[Reveal(fact=CONCEALED, recipient_ids=["player"])],
        )
    }


def _reveals(game) -> list[str]:
    return [e.description for e in game.ledger if e.source == "reveal"]


def test_as_recorded_only_the_attempt_rejected_keeps_the_reveal(game):
    # the recorded adjudication: the reveal was not named, so commit stored it (the behaviour the rule closes)
    game.turn = 8
    res = Adjudication(
        rejected=[Rejection(source="player", proposal=BADGE, reason="cannot produce solid matter")],
        accepted_events=[NOTHING_SOLID],
    )
    commit(game, _proposals(), res)
    assert [r.split(" revealed: ")[1] for r in _reveals(game)] == [CONCEALED]


def test_a_reveal_rejected_under_its_actor_is_not_stored(game):
    game.turn = 8
    res = Adjudication(
        rejected=[
            Rejection(source="player", proposal=BADGE, reason="cannot produce solid matter"),
            Rejection(
                source="lucy",
                proposal=CONCEALED,
                reason="rests on a badge that never appeared",
            ),
        ],
        rejected_reveals=[CONCEALED],
        accepted_events=[NOTHING_SOLID],
    )
    commit(game, _proposals(), res)
    assert _reveals(game) == []
    assert not any("badge" in e.description for e in game.ledger if e.turn == 8)


def test_another_npcs_reveal_stands_beside_a_rejected_attempt(game):
    game.turn = 8
    proposals = {
        "maine": ActorProposal(
            intent="x", reveals=[Reveal(fact="Maine owes rent", recipient_ids=["player"])]
        )
    }
    commit(
        game,
        proposals,
        Adjudication(rejected=[Rejection(source="player", proposal=BADGE, reason="no")]),
    )
    assert [r.split(" revealed: ")[1] for r in _reveals(game)] == ["Maine owes rent"]


def test_the_adjudicator_is_told_reveals_can_be_rejected():
    assert "An NPC's reveals are proposals too" in P.ADJUDICATOR_SYSTEM
    assert "an attempt you rejected" in P.ADJUDICATOR_SYSTEM
    assert "verbatim into rejected_reveals" in P.ADJUDICATOR_SYSTEM
