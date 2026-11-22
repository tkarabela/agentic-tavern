"""TASK-028: an NPC's reveal is left out only when the adjudicator rejects that reveal; a rejection of another of the
NPC's proposals leaves it in.

Built from recorded turns (TASK-028's table): at Leo T22 the adjudicator rejected Marrin moving Evelyn off the landing,
and his reveal that the telephone exchange serves Calder Street was left out with it; at Katya T30 it rejected
Katya's denial, and her reveal was the same denial.
"""

from agentic_tavern.game.llm_schemas import ActorProposal, Adjudication, Rejection, Reveal
from agentic_tavern.game.stages.commit import commit

EXCHANGE = "The telephone exchange pencilled in Danvers's margin serves Calder Street."
DENIAL = "Lucy does not know who paid the seller of the tape."


def _proposals(*facts: str) -> dict[str, ActorProposal]:
    return {
        "lucy": ActorProposal(
            intent="x", reveals=[Reveal(fact=f, recipient_ids=["player"]) for f in facts]
        )
    }


def _stored(game) -> list[str]:
    return [e.description.split(" revealed: ")[1] for e in game.ledger if e.source == "reveal"]


def test_a_rejection_of_another_proposal_keeps_the_reveal(game):
    game.turn = 22
    moved = Rejection(
        source="lucy",
        proposal="Lucy and Kael move off the cellar landing toward the alley.",
        reason="The player decides whether and when she leaves the landing.",
    )
    commit(game, _proposals(EXCHANGE), Adjudication(rejected=[moved]))
    assert _stored(game) == [EXCHANGE]


def test_the_rejected_reveal_alone_is_left_out(game):
    game.turn = 30
    denied = Rejection(
        source="lucy",
        proposal="Lucy says she does not know who paid the seller.",
        reason="Contradicts the established beat.",
    )
    res = Adjudication(
        rejected=[denied],
        rejected_reveals=[  # case and punctuation aside
            "lucy does not know who paid the seller of the tape"
        ],
    )
    commit(game, _proposals(DENIAL, EXCHANGE), res)
    assert _stored(game) == [EXCHANGE]


def test_a_rejection_in_the_reveals_words_does_not_reject_it(game):
    # only rejected_reveals rejects a reveal: a rejection whose proposal happens to be the fact is another proposal
    game.turn = 30
    other = Rejection(source="lucy", proposal=DENIAL, reason="no")
    commit(game, _proposals(DENIAL), Adjudication(rejected=[other]))
    assert _stored(game) == [DENIAL]
