"""TASK-058: a private event records why it is private. Code types the player's whisper as confidential; the adjudicator
labels the rest (a private event, a reveal kept in confidence); an answer to the player's whisper given in confidence
stays within its hearers; a public event is always physical; WHO KNOWS WHAT says who told a confidence."""

from agentic_tavern.game import migrations
from agentic_tavern.game import prompts as P
from agentic_tavern.game.enums import EventScope, EventSource
from agentic_tavern.game.llm_schemas import (
    AcceptedEvent,
    ActorProposal,
    Adjudication,
    PlayerAction,
    Reveal,
)
from agentic_tavern.game.stages.commit import commit

CONF, PHYS = EventScope.CONFIDENTIAL, EventScope.PHYSICAL
WHISPER = PlayerAction(
    summary="Kael whispers to Lucy where the key is",
    private_speech="The key is under the Saltmarrow Gate.",
    private_to_ids=["lucy"],
)


def ev(description, actors, witnesses=(), *, public=False, scope=PHYS):
    return AcceptedEvent(
        description=description,
        actor_ids=list(actors),
        witness_ids=list(witnesses),
        public=public,
        scope=scope,
    )


def played(game):
    return [e for e in game.ledger if e.turn == game.turn and e.source != EventSource.SEED]


def by_text(game, text):
    return next(e for e in played(game) if text in e.description)


def test_the_players_whisper_is_confidential_in_code(game):
    game.turn = 1
    res = Adjudication(
        accepted_events=[
            # the adjudicator's label is not needed: code knows who the whisper was for
            ev(
                "Kael whispers to Lucy that the key is under the Saltmarrow Gate",
                ["player"],
                ["lucy"],
            ),
            ev("Kael leans close to Lucy", ["player"], public=True, scope=CONF),
        ]
    )
    commit(game, {}, res, WHISPER)
    whisper = by_text(game, "Saltmarrow Gate")
    assert whisper.scope == CONF and not whisper.public
    # a public event is physical whatever the label says: no one chose its audience
    lean = by_text(game, "leans close")
    assert lean.public and lean.scope == PHYS


def test_the_backstop_keeps_the_whispered_words_confidential(game):
    game.turn = 1
    commit(
        game, {}, Adjudication(accepted_events=[ev("Lucy nods", ["lucy"], public=True)]), WHISPER
    )
    said = by_text(game, "said:")
    assert "Saltmarrow Gate" in said.description
    assert said.scope == CONF and sorted({*said.actor_ids, *said.witness_ids}) == ["lucy", "player"]


def test_a_player_event_wider_than_the_whisper_is_not_typed_by_code(game):
    game.turn = 1
    res = Adjudication(accepted_events=[ev("Kael checks the door", ["player"], ["lucy", "maine"])])
    commit(game, {}, res, WHISPER)
    assert by_text(game, "checks the door").scope == PHYS


def test_the_adjudicators_label_on_a_private_event(game):
    game.turn = 1
    res = Adjudication(
        accepted_events=[
            ev("Maine slips Lucy a folded note", ["maine"], ["lucy"], scope=CONF),
            ev("Maine sees a rider through the hedge", ["maine"]),
        ]
    )
    commit(game, {}, res)
    assert by_text(game, "folded note").scope == CONF
    assert by_text(game, "rider").scope == PHYS


def test_a_reveal_is_confidential_only_when_the_adjudicator_says_so(game):
    game.turn = 1
    proposals = {
        "lucy": ActorProposal(
            reveals=[
                Reveal(fact="I work for Maine", recipient_ids=["player"]),
                Reveal(fact="The safe is empty", recipient_ids=["player", "maine"]),
            ]
        )
    }
    commit(game, proposals, Adjudication(confidential_reveals=["i work for maine."]))
    assert by_text(game, "work for Maine").scope == CONF
    # most reveals are a secret said openly to the room (step 0: 10 of 46 in confidence)
    assert by_text(game, "safe is empty").scope == PHYS


def test_an_answer_to_the_whisper_given_in_confidence_stays_within_its_hearers(game):
    game.turn = 1
    res = Adjudication(
        accepted_events=[
            # recorded public, as step 0's five leaks were: the label holds it to the whisper's hearers
            ev("Lucy murmurs that it goes no further", ["lucy"], public=True, scope=CONF),
            # an answer said openly stays as recorded
            ev("Lucy announces she is going for a walk", ["lucy"], public=True),
            # someone the player did not whisper to: the label of a public event is ignored
            ev("Maine mutters to himself", ["maine"], public=True, scope=CONF),
        ]
    )
    commit(game, {}, res, WHISPER)
    held = by_text(game, "goes no further")
    assert not held.public and held.scope == CONF
    assert sorted({*held.actor_ids, *held.witness_ids}) == ["lucy", "player"]
    assert "T1" in held.id and held.id not in game.knowledge.get("maine", [])
    walk = by_text(game, "going for a walk")
    assert walk.public and walk.scope == PHYS and "maine" in walk.witness_ids
    mutter = by_text(game, "mutters")
    assert mutter.public and mutter.scope == PHYS


def test_who_knows_what_says_who_told_a_confidence(game):
    game.turn = 1
    res = Adjudication(
        accepted_events=[
            ev("Maine slips Lucy a folded note", ["maine"], ["lucy"], scope=CONF),
            ev("Maine sees a rider through the hedge", ["maine"]),
        ]
    )
    commit(game, {}, res)
    items = "\n".join(P.who_knows_items(game))
    assert "folded note — told in confidence by Maine; known only by:" in items
    assert "through the hedge — known only by:" in items


def test_an_older_save_finds_the_players_whispers_again(game):
    game.turn = 1
    commit(
        game,
        {},
        Adjudication(
            accepted_events=[
                ev("Kael whispers to Lucy about the gate", ["player"], ["lucy"]),
                ev("Maine slips Lucy a folded note", ["maine"], ["lucy"], scope=CONF),
            ]
        ),
        WHISPER,
    )
    data = game.model_dump(mode="json")
    for e in data["ledger"]:
        e.pop("scope")
    data["transcript"].append(
        {
            "kind": "step",
            "turn": 1,
            "text": "",
            "step": {
                "name": "interpreter",
                "data": {"private_speech": WHISPER.private_speech, "private_to_ids": ["lucy"]},
            },
        }
    )
    old = migrations.upgrade_game(data)
    scopes = {e["description"]: e["scope"] for e in old["ledger"] if e["turn"] == 1}
    assert scopes["Kael whispers to Lucy about the gate"] == "confidential"
    # an NPC's confidence only the adjudicator could label: an older save reads it as physical
    assert scopes["Maine slips Lucy a folded note"] == "physical"
    # a scope already saved is left as it is
    old["ledger"][-1]["scope"] = "confidential"
    assert migrations.upgrade_game(old)["ledger"][-1]["scope"] == "confidential"
