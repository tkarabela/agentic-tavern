"""Commit: what an adjudicated turn changes in the world (events, knowledge, objects, inventory)."""

import asyncio

from agentic_tavern.game import prompts as P
from agentic_tavern.game import writer as W
from agentic_tavern.game.llm_schemas import (
    AcceptedEvent,
    ActorProposal,
    Adjudication,
    BeatCandidate,
    CarriedItem,
    DirectorTurn,
    MilestoneUpdate,
    PlayerAction,
    Rejection,
    Reveal,
    SceneUpdate,
)
from agentic_tavern.game.stages.commit import commit
from agentic_tavern.game.turn import run_turn
from tests.fakes import FakeLLM, last_prose, models, sheet


def test_commit_knowledge_only_for_witnesses_and_reveal_recipients(game):
    game.turn = 1
    proposals = {
        "lucy": ActorProposal(
            intent="test", reveals=[Reveal(fact="I work for Maine", recipient_ids=["player"])]
        )
    }
    res = Adjudication(
        accepted_events=[
            AcceptedEvent(
                description="Lucy whispers to Kael",
                actor_ids=["lucy"],
                witness_ids=["player"],
                public=False,
            ),
            AcceptedEvent(description="Glass breaks", actor_ids=[], public=True),
        ],
        scene_update=SceneUpdate(objects=["broken glass", "a shard"]),
        milestone_updates=[MilestoneUpdate(milestone_id="m1", status="reached")],
        turn_summary="Lucy whispers; glass breaks.",
    )
    res.scene_update.remove_present_ids = ["maine"]
    changes = commit(game, proposals, res)
    whisper, glass, reveal = game.ledger[1:]
    assert whisper.id in game.knowledge["player"] and whisper.id not in game.knowledge["maine"]
    assert glass.id in game.knowledge["maine"]  # public: everyone present
    assert (
        reveal.source == "reveal"
        and reveal.id in game.knowledge["player"]
        and reveal.id not in game.knowledge["maine"]
    )
    assert game.scene.notable_objects == ["broken glass", "a shard"]
    assert "maine" not in game.scene.present_character_ids
    assert (
        game.milestone_status["m1"] == "reached"
        and game.last_milestone_turn == 1
        and game.last_advance_turn == 1
    )
    assert game.npc_state["lucy"].last_spoke_turn == 1
    assert changes.milestones == ["m1 → reached"]
    assert game.turn_summaries[1] == "Lucy whispers; glass breaks."


def test_rejected_actor_reveals_are_not_recorded(game):
    proposals = {
        "lucy": ActorProposal(intent="x", reveals=[Reveal(fact="secret", recipient_ids=["player"])])
    }
    rejected = Rejection(source="lucy", proposal="secret", reason="no")
    commit(game, proposals, Adjudication(rejected=[rejected], rejected_reveals=["Secret."]))
    assert all(e.source != "reveal" for e in game.ledger)


def test_objects_belong_to_the_place_and_inventory_to_the_player(game):
    game.turn = 1
    commit(
        game,
        {},
        Adjudication(scene_update=SceneUpdate(player_gains=[CarriedItem(name="the shard")])),
    )
    assert game.scene.notable_objects == [] and game.inventory == [
        CarriedItem(id="i1", name="the shard")
    ]  # no list given: the shard here is the one taken, and it leaves the place (TASK-037.3)
    commit(game, {}, Adjudication(scene_update=SceneUpdate(objects=["an empty glass"])))
    assert game.scene.notable_objects == ["an empty glass"]
    commit(game, {}, Adjudication(scene_update=SceneUpdate(location="Kael's flat")))
    assert game.scene.notable_objects == [] and game.inventory == [
        CarriedItem(id="i1", name="the shard")
    ]  # new place, same pockets
    commit(game, {}, Adjudication(scene_update=SceneUpdate(player_loses=["shard"])))
    assert game.inventory == []
    assert "Kael carries: (nothing noted)" in P.public_scene(game)


def whisper_turn(game):
    action = PlayerAction(
        summary="Kael whispers to Lucy where the key is",
        observable_by_npcs="Kael leans close to Lucy and whispers something.",
        private_speech="The key is under the Saltmarrow Gate.",
        private_to_ids=["Lucy"],
        addressed_character_ids=["lucy"],
    )
    planner = FakeLLM(
        {
            "interpreter": [action],
            "director": [DirectorTurn(candidates=[BeatCandidate(description="Lucy listens")])],
            "actor": [ActorProposal(intent="listen", speech_intent="nods", mood="intent")],
            "adjudicator": [
                Adjudication(
                    beat_sheet=sheet(),
                    accepted_events=[
                        AcceptedEvent(
                            description="Kael whispers to Lucy that the key is under the Saltmarrow Gate",
                            actor_ids=["player"],
                            witness_ids=["player", "lucy"],
                            public=False,
                        )
                    ],
                )
            ],
        }
    )
    writer = FakeLLM({}, prose=['You lean in. Lucy nods. "Got it."'])
    asyncio.run(
        run_turn(
            game,
            "*whispers to Lucy* The key is under the Saltmarrow Gate.",
            models(planner, writer),
        )
    )
    return action


def test_a_whisper_reaches_only_the_addressed_npc(game):
    action = whisper_turn(game)
    entry = next(e for e in game.transcript if e.kind == "player")
    assert "Saltmarrow" in entry.perceived["lucy"] and "Saltmarrow" not in entry.perceived["maine"]
    assert "Saltmarrow" in P.transcript(game, viewer="lucy")
    maine = P.transcript(game, viewer="maine")
    assert "whispers something" in maine and "Saltmarrow" not in maine
    assert last_prose(game).audience == ["lucy", "player"]  # the prose narrates the whisper
    assert "Saltmarrow" not in P.actor_user(game, "maine", action)
    assert "Saltmarrow" in P.actor_user(game, "lucy", action)
    assert "known only by: Lucy Kushinada, Kael" in P.director_user(game, action, "x")
    # the adjudicator recorded the names, so there is no backstop event
    assert [e.source for e in game.ledger if e.turn == 1] == ["player"]


def test_player_speech_with_unrecorded_names_becomes_a_player_event(game):
    game.turn = 1
    action = PlayerAction(summary="x", speech="My mentor was Ottoline Vask, from Harrowmere.")
    res = Adjudication(accepted_events=[AcceptedEvent(description="Kael talks about his mentor")])
    commit(game, {}, res, action)
    said = game.ledger[-1]
    assert said.source == "player" and said.actor_ids == ["player"] and said.public
    assert "Ottoline Vask, from Harrowmere" in said.description
    assert said.id in game.knowledge["maine"]
    # nothing named, or the names already recorded: no extra event
    n = len(game.ledger)
    commit(game, {}, Adjudication(), PlayerAction(summary="x", speech="Give it back, Lucy."))
    recorded = Adjudication(
        accepted_events=[AcceptedEvent(description="Kael names his mentor, Ottoline Vask")]
    )
    commit(game, {}, recorded, PlayerAction(summary="x", speech="It was Ottoline Vask."))
    assert len(game.ledger) == n + 1


def test_carried_items_are_deduplicated_and_replaced(game):
    def carry(*names: str, loses: tuple[str, ...] = (), concealed: bool = False) -> None:
        su = SceneUpdate(
            player_gains=[CarriedItem(name=n, concealed=concealed) for n in names],
            player_loses=list(loses),
        )
        commit(game, {}, Adjudication(scene_update=su))

    carry("A refuel chit for the berth she has not yet paid")
    carry("a refuel chit for an unpaid berth")
    assert [i.name for i in game.inventory] == ["a refuel chit for an unpaid berth"]
    carry("the incident report, still unsigned")
    carry("the incident report, signed", loses=("the incident report, still unsigned",))
    assert [i.name for i in game.inventory] == [
        "a refuel chit for an unpaid berth",
        "the incident report, signed",
    ]
    carry("a silver key")
    carry("a brass key")  # a different key
    assert len(game.inventory) == 4
    carry("a brass key", loses=("brass key",), concealed=True)  # hidden in a boot
    assert game.inventory[-1] == CarriedItem(id="i6", name="a brass key", concealed=True)


def test_assumed_items_are_not_established(game):
    game.inventory = [
        CarriedItem(name="a wallet with cash"),
        CarriedItem(name="a phone, in his pocket", assumed=True),
    ]
    planner_view = P.public_scene(game)
    assert "Kael carries: a wallet with cash\n" in planner_view
    assert "may also carry (unconfirmed — only Kael can confirm or deny): a phone" in planner_view
    actor = P.actor_user(game, "lucy", PlayerAction(summary="x"))
    assert "phone" not in actor and "Kael visibly carries: a wallet with cash" in actor
    note = W.writer_messages(game, "hi", sheet())[-1]["content"]
    assert "phone" not in note  # the writer never narrates an assumption as fact


def test_the_player_confirms_or_denies_assumed_items(game):
    game.inventory = [
        CarriedItem(name="a phone, in his pocket", assumed=True),
        CarriedItem(name="a wallet", assumed=True),
    ]
    su = SceneUpdate(player_loses=["a phone"], player_gains=[CarriedItem(name="a wallet")])
    changes = commit(game, {}, Adjudication(scene_update=su))
    assert game.inventory == [CarriedItem(id="i2", name="a wallet")]  # i1: the shard in the scene
    assert "✓ carried: a wallet (confirmed)" in str(changes)


def test_a_carried_item_changes_by_id_and_is_put_away_when_the_scene_moves_on(game):
    game.turn = 1
    game.inventory = [
        CarriedItem(id="i1", name="a phone", assumed=True),
        CarriedItem(id="i2", name="a wallet", assumed=True),
    ]

    def turn(su: SceneUpdate) -> None:
        commit(game, {}, Adjudication(scene_update=su))

    def phone(state: str) -> CarriedItem:
        return CarriedItem(id="i1", name="Kael's phone", state=state)

    # he reads his messages, then takes a call: the same phone each time (now confirmed), never a second one
    turn(SceneUpdate(player_gains=[phone("in hand, open to Lucy's messages")]))
    turn(SceneUpdate(player_gains=[phone("held to his ear")]))
    assert [(i.id, i.name, i.state, i.assumed) for i in game.inventory] == [
        ("i1", "Kael's phone", "held to his ear", False),
        ("i2", "a wallet", "", True),
    ]
    assert "Kael carries: [i1] Kael's phone (held to his ear)\n" in P.public_scene(game)
    assert P.public_scene(game, "player").endswith("You carry: Kael's phone (held to his ear)")
    # an hour on it is back in his pocket (TASK-042: a step of a while or more moves the time on)
    turn(SceneUpdate(elapsed="an_hour"))
    assert game.inventory[0].state == ""
    # arriving somewhere with it out: this turn's state survives the move
    turn(SceneUpdate(location="the overlook", player_gains=[phone("in hand")]))
    assert game.inventory[0].state == "in hand"
    # a new scene puts away what is set somewhere, but what he holds stays in hand (TASK-004.4)
    turn(
        SceneUpdate(player_gains=[CarriedItem(id="i2", name="a wallet", state="open on the bench")])
    )
    commit(game, {}, Adjudication(scene_closed=True, scene_summary="They watched the river."))
    assert [i.state for i in game.inventory[:2]] == ["in hand", ""]
    turn(SceneUpdate(location="the car park"))
    assert game.inventory[0].state == "in hand"
    turn(SceneUpdate(elapsed="a_while"))
    assert game.inventory[0].state == ""
    # new items get fresh ids; losses go by id
    turn(SceneUpdate(player_gains=[CarriedItem(name="a river stone")]))
    assert game.inventory[-1].id == "i3"
    turn(SceneUpdate(player_loses=["[i2] the wallet", "i3"]))
    assert [i.id for i in game.inventory] == ["i1"]
