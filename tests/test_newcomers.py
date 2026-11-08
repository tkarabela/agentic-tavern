"""People introduced in play (0.4.1): registered with ids of their own instead of being filed under a card
character's, voiced by the adjudicator with their own memory, and promoted to actors when they keep appearing."""

import asyncio

from agentic_tavern.game import prompts as P
from agentic_tavern.game import story
from agentic_tavern.game.enums import EntryKind
from agentic_tavern.game.ids import cast, is_adhoc, register, resolve, resolve_one
from agentic_tavern.game.knowledge import mentioning
from agentic_tavern.game.llm_schemas import (
    AcceptedEvent,
    Adjudication,
    BeatCandidate,
    DirectorTurn,
    Moment,
    NarrationPlan,
    NewPerson,
    PastEvent,
    PlayerAction,
    Promotion,
    SceneUpdate,
)
from agentic_tavern.game.stages import Turn, promote
from agentic_tavern.game.stages.commit import commit
from agentic_tavern.game.stages.scheduler import schedule
from agentic_tavern.game.stages.validate import validate_turn
from agentic_tavern.game.state import Entry
from agentic_tavern.game.steps import PromoteStep, step_data
from agentic_tavern.game.turn import run_turn
from agentic_tavern.models import CastRole, Knowledge
from tests.fakes import FakeLLM, models, sheet


def newcomer(game, name: str, note: str = "") -> str:
    """``register``, for a name that always gets an id."""
    cid = register(game, name, note)
    assert cid is not None
    return cid


# --- ids ------------------------------------------------------------------------------------------------------------


def test_register_gives_a_newcomer_an_id_of_their_own(game):
    assert resolve_one(game, "Cordelia") is None
    cid = newcomer(game, "Cordelia Hart", "Evelyn's sister-in-law")
    assert cid == "cordelia_hart"
    c = P.characters(game)[cid]
    assert c.role == CastRole.MENTIONED and is_adhoc(c) and c.summary == "Evelyn's sister-in-law"
    assert game.knowledge[cid] == [] and cid in game.npc_state
    assert resolve(game, ["Cordelia Hart", "cordelia_hart", "Cordelia"]) == [cid]
    # registering again (by name or id) finds the same person
    assert register(game, "cordelia hart") == cid and register(game, cid) == cid
    assert len(game.extras) == 1
    # a card character is never registered twice
    assert register(game, "Lucy Kushinada") == "lucy" and len(game.extras) == 1


def test_unnamed_passers_by_and_the_player_are_not_registered(game):
    assert register(game, "the clerk") is None
    assert register(game, "a guard") is None
    assert register(game, "Kael") is None  # the player
    assert register(game, "  ") is None
    assert game.extras == []


def test_a_shared_first_name_no_longer_resolves(game):
    register(game, "Ada Pell", "a housekeeper")
    assert resolve_one(game, "Ada") == "ada_pell"
    register(game, "Ada Brook", "a clerk")
    assert resolve_one(game, "Ada") is None  # ambiguous now: never guess which Ada
    assert resolve_one(game, "Ada Brook") == "ada_brook"
    # an id still wins: "lucy" is Lucy Kushinada's, whoever else is called Lucy
    register(game, "Lucy Vance", "a courier")
    assert resolve_one(game, "Lucy") == "lucy" and resolve_one(game, "Lucy Vance") == "lucy_vance"


def test_ids_of_newcomers_do_not_collide(game):
    a = register(game, "Maine", "")  # a card character's name: that character
    b = register(game, "Mrs. Pell", "the housekeeper")
    c = register(game, "Mrs Pell!", "")  # another spelling of the slug, but a different name
    assert a == "maine" and b == "mrs_pell" and c == "mrs_pell_2"


# --- prompts --------------------------------------------------------------------------------------------------------


def test_newcomers_appear_in_the_scene_but_not_the_shared_context(game):
    before = P.shared_context(game)
    cid = newcomer(game, "Pruett", "a clerk at the shipping office")
    assert P.shared_context(game) == before  # static: the cache prefix holds
    scene = P.public_scene(game)
    assert (
        f"id={cid} | Pruett — a clerk at the shipping office (voiced by the adjudicator)" in scene
    )
    assert "Pruett" not in P.public_scene(
        game, viewer="lucy"
    )  # an actor sees who is present, not the list
    assert "new_people" in P.system(game, P.INTERPRETER_SYSTEM)
    assert "new_people" in P.system(game, P.ADJUDICATOR_SYSTEM)


def test_the_adjudicator_gets_what_present_newcomers_know(game):
    game.turn = 2
    cid = newcomer(game, "Pruett", "a clerk")
    commit(
        game,
        {},
        Adjudication(
            accepted_events=[
                AcceptedEvent(
                    description="Kael tells Pruett the ledger burned",
                    actor_ids=["player"],
                    witness_ids=["Pruett", "player"],
                    public=False,
                )
            ],
            scene_update=SceneUpdate(add_present_ids=["Pruett"]),
        ),
    )
    user = P.adjudicator_user(game, PlayerAction(summary="x"), {})
    assert "WHAT INTRODUCED PEOPLE KNOW" in user
    block = user.split("WHAT INTRODUCED PEOPLE KNOW", 1)[1]
    assert f"Pruett ({cid})" in block and "the ledger burned" in block
    game.scene.present_character_ids.remove(cid)
    assert "WHAT INTRODUCED PEOPLE KNOW" not in P.adjudicator_user(
        game, PlayerAction(summary="x"), {}
    )


# --- commit ---------------------------------------------------------------------------------------------------------


def test_commit_files_a_newcomers_events_under_their_own_id(game):
    game.turn = 3
    res = Adjudication(
        new_people=[NewPerson(name="Pruett", note="a clerk at the shipping office")],
        accepted_events=[
            AcceptedEvent(
                description="Pruett slips out by the side door",
                actor_ids=["Pruett"],
                witness_ids=["player"],
                public=False,
            )
        ],
        scene_update=SceneUpdate(add_present_ids=["Pruett"]),
        beat_sheet=sheet(
            moments=[Moment(who="pruett", does="slips out", says="mutters an excuse")]
        ),
    )
    changes = commit(game, {}, res)
    ev = game.ledger[-1]
    assert ev.actor_ids == ["pruett"] and ev.source == "npc"
    assert ev.id in game.knowledge["pruett"] and ev.id not in game.knowledge["lucy"]
    assert "pruett" in game.scene.present_character_ids
    assert game.npc_state["pruett"].seen_turns == [3]
    assert changes.introduced == ["Pruett (pruett)"]
    # the same person the next turn: no second registration, one more seen turn
    game.turn = 4
    commit(game, {}, Adjudication(beat_sheet=sheet(moments=[Moment(who="Pruett", says="no")])))
    assert len(game.extras) == 1 and game.npc_state["pruett"].seen_turns == [3, 4]


def test_a_newcomer_sharing_a_first_name_is_not_the_card_character(game):
    """The 0.4.0 Leo Marrin bug: Naylor's office events landed in Tommy Doyle's knowledge and mood."""
    game.turn = 1
    commit(
        game,
        {},
        Adjudication(
            new_people=[NewPerson(name="Lucy Vance", note="a courier")],
            accepted_events=[
                AcceptedEvent(
                    description="the courier waits outside",
                    actor_ids=["Lucy Vance"],
                    witness_ids=["Lucy Vance"],
                    public=False,
                )
            ],
            beat_sheet=sheet(moments=[Moment(who="Lucy Vance", does="waits")]),
        ),
    )
    ev = game.ledger[-1]
    assert ev.actor_ids == ["lucy_vance"] and ev.witness_ids == ["lucy_vance"]
    assert ev.id not in game.knowledge["lucy"] and ev.id in game.knowledge["lucy_vance"]
    assert game.npc_state["lucy"].seen_turns == [] and game.npc_state["lucy_vance"].seen_turns == [
        1
    ]


# --- scheduler and validate --------------------------------------------------------------------------------------------


def test_voiced_newcomers_are_never_scheduled_until_promoted(game):
    cid = newcomer(game, "Pruett", "a clerk")
    game.scene.present_character_ids.append(cid)
    action = PlayerAction(summary="x", addressed_character_ids=[cid])
    scores, picked = schedule(game, action, set())
    assert cid not in {s["id"] for s in scores} and cid not in picked
    game.extras[0].role = CastRole.SECONDARY
    scores, picked = schedule(game, action, set())
    assert picked[0] == cid


def test_validate_lets_the_adjudicator_voice_a_newcomer(game):
    cid = newcomer(game, "Pruett", "a clerk")
    game.scene.present_character_ids.append(cid)
    res = Adjudication(beat_sheet=sheet(moments=[Moment(who=cid, says="nods")]))
    assert validate_turn(game, {}, res) == []
    game.extras[0].role = CastRole.SECONDARY  # an actor who made no proposal: still flagged
    assert any("did not act" in w for w in validate_turn(game, {}, res))


# --- promotion ------------------------------------------------------------------------------------------------------


def _seen(game, cid, turns):
    game.npc_state[cid].seen_turns = list(turns)


def _turn(game):
    entry = Entry(id=0, seq=0, turn=game.turn, kind=EntryKind.PLAYER)
    return Turn(text="", first=len(game.transcript), player_entry=entry)


def test_a_newcomer_seen_in_three_turns_is_promoted(game):
    cid = newcomer(game, "Pruett", "a clerk")
    game.turn = 5
    _seen(game, cid, [3, 4])
    assert promote.due(game) == []
    _seen(game, cid, [3, 4, 5])
    assert promote.due(game) == [cid]
    planner = FakeLLM(
        {
            "promote": [
                Promotion(
                    name="Someone Else",  # the name stays the story's
                    summary="A nervous shipping clerk.",
                    traits=["nervous", "precise"],
                    stance_toward_player="wary",
                )
            ]
        }
    )
    asyncio.run(promote.run(game, models(planner), _turn(game)))
    c = P.characters(game)[cid]
    assert c.role == CastRole.SECONDARY and not is_adhoc(c)
    assert c.name == "Pruett" and c.traits == ["nervous", "precise"]
    assert c.stance_toward_player == "wary" and game.npc_state[cid].stance_toward_player == "wary"
    assert [x.id for x in cast(game)][-1] == cid  # same id: knowledge and ledger carry over
    st = game.transcript[-1].step
    assert st.name == "promote" and st.status == "done"
    assert step_data(st.name, st.data).kind == "promote"
    assert promote.due(game) == []


def _patrick(game):
    """Patrick, mentioned at dinner but never met: what the story says about him is in events he does not know."""
    game.turn = 2
    cid = newcomer(game, "Patrick", "a guy from Lucy's class")
    commit(
        game,
        {},
        Adjudication(
            accepted_events=[
                AcceptedEvent(
                    description="Lucy says Patrick sits two rows back and only talks about his car",
                    actor_ids=["lucy"],
                    witness_ids=["lucy", "player"],
                    public=False,
                )
            ]
        ),
    )
    return cid


def test_the_promotion_sees_what_the_story_says_about_them_and_the_brief(game):
    cid = _patrick(game)
    about = mentioning(game, cid, "Patrick")
    assert [e.description for e in about] == [
        "Lucy says Patrick sits two rows back and only talks about his car"
    ]
    assert mentioning(game, cid, "Mrs. Pell") == []  # a title alone names nobody
    user = P.promote_user(game, cid, "Lucy's lab partner last year; they fell out over a project.")
    said, known_part = user.split("WHAT THE STORY SAYS ABOUT THEM", 1)[1].split(
        "WHAT THEY TOOK PART IN", 1
    )
    assert "two rows back" in said and "two rows back" not in known_part
    assert "THE PLAYER'S BRIEF (canon):\nLucy's lab partner last year" in user
    related = user.split("RELATED CHARACTERS", 1)[1].split("EARLIER:", 1)[0]
    assert (
        '"id": "lucy"' in related and '"backstory"' in related
    )  # Lucy: in the event and the brief
    assert '"id": "kiwi"' not in related
    assert "is canon" in P.PROMOTE_SYSTEM


def test_make_actor_builds_a_record_and_a_shared_past_from_the_brief(game):
    cid = _patrick(game)
    ledger_before = len(game.ledger)
    planner = FakeLLM(
        {
            "promote": [
                Promotion(
                    name="Patrick Moore",  # a fuller form of the story's name is taken
                    summary="Lucy's former lab partner, a car-obsessed classmate.",
                    traits=["earnest", "talkative"],
                    secrets=["still has Lucy's notes from the project"],
                    stance_toward_player="curious",
                    history_with_player="strangers",
                    beliefs_about_player=[Knowledge(fact="Lucy's friend", provenance="inferred")],
                    backstory_events=[
                        PastEvent(
                            description="Patrick and Lucy were lab partners and fell out over a project",
                            actor_ids=["Patrick", "Lucy"],
                            witness_ids=["Lucy Kushinada"],
                        ),
                        PastEvent(
                            description="Patrick rebuilt his first car with his uncle",
                            actor_ids=["Uncle Bob"],  # nobody in the cast: dropped, Patrick added
                        ),
                        PastEvent(description="  "),  # empty: skipped
                    ],
                )
            ]
        }
    )
    brief = "Lucy's lab partner last year; they fell out over a project."
    asyncio.run(promote.promote_character(game, models(planner), cid, brief, manual=True))
    c = P.characters(game)[cid]
    assert c.role == CastRole.SECONDARY and c.name == "Patrick Moore" and c.id == cid
    assert c.secrets == ["still has Lucy's notes from the project"]
    assert (
        c.history_with_player == "strangers" and c.beliefs_about_player[0].fact == "Lucy's friend"
    )
    assert resolve_one(game, "Patrick") == cid  # still found by the name the story used
    shared, car = game.ledger[ledger_before:]
    assert shared.id == f"{cid}.b1" and shared.source == "seed" and shared.turn == 0
    assert set(shared.actor_ids) == {cid, "lucy"} and not shared.public
    assert shared.id in game.knowledge["lucy"] and shared.id in game.knowledge[cid]
    assert shared.id not in game.knowledge["player"]
    assert car.actor_ids == [] and car.witness_ids == [cid]
    # Lucy's actor now remembers the shared past (seed events are always listed)
    assert "fell out over a project" in P.known_events(game, "lucy")
    st = game.transcript[-1].step
    data = step_data(st.name, st.data)
    assert isinstance(data, PromoteStep)
    assert st.title == "Make actor · Patrick" and data.manual and data.brief == brief
    assert len(data.backstory) == 2 and data.mentions and "is now an actor" in st.summary
    assert "THE PLAYER'S BRIEF (canon):\nLucy's lab partner" in st.calls[0].messages[0]["content"]


def test_a_failed_promotion_leaves_them_voiced_and_waits(game):
    cid = newcomer(game, "Pruett", "a clerk")
    game.turn = 5
    _seen(game, cid, [1, 2, 3])
    planner = FakeLLM({"promote": []})  # the call fails (nothing queued)
    asyncio.run(promote.run(game, models(planner), _turn(game)))  # never raises
    assert is_adhoc(P.characters(game)[cid])
    assert game.npc_state[cid].promotion_failed_turn == 5
    assert game.transcript[-1].step.status == "error"
    game.turn = 9
    assert promote.due(game) == []
    game.turn = 10
    assert promote.due(game) == [cid]


# --- a whole turn ---------------------------------------------------------------------------------------------------


def test_a_turn_that_introduces_someone_never_files_them_under_a_card_id(game):
    planner = FakeLLM(
        {
            "opening": [NarrationPlan(beat_sheet=sheet(outcome=""))],
            "interpreter": [
                PlayerAction(
                    summary="Kael calls the housekeeper over",
                    speech="Mrs. Pell, a word.",
                    observable_by_npcs="Kael: Mrs. Pell, a word.",
                    new_people=[NewPerson(name="Mrs. Pell", note="the widow's housekeeper")],
                    addressed_character_ids=["Mrs. Pell"],
                )
            ],
            "director": [
                DirectorTurn(
                    candidates=[
                        BeatCandidate(description="the housekeeper answers", thread_id="t1")
                    ]
                )
            ],
            "adjudicator": [
                Adjudication(
                    accepted_events=[
                        AcceptedEvent(
                            description="Mrs. Pell says the widow is out", actor_ids=["mrs_pell"]
                        )
                    ],
                    scene_update=SceneUpdate(add_present_ids=["Mrs. Pell"]),
                    beat_sheet=sheet(moments=[Moment(who="mrs_pell", says="the widow is out")]),
                    turn_summary="Mrs. Pell answers.",
                )
            ],
        }
    )
    writer = FakeLLM(
        {}, prose=["Neon hums.", 'Mrs. Pell dries her hands. "She is out."'] * 3, model="w"
    )
    m = models(planner, writer)
    asyncio.run(story.start_game(game, m))
    asyncio.run(run_turn(game, "Mrs. Pell, a word.", m))
    interp = next(e.step for e in game.transcript if e.step and e.step.name == "interpreter")
    assert interp.data["addressed_character_ids"] == ["mrs_pell"]
    assert "introduced: Mrs. Pell" in interp.summary
    assert [c.id for c in game.extras] == ["mrs_pell"]
    ev = game.ledger[-1]
    assert ev.actor_ids == ["mrs_pell"] and not {"lucy", "maine", "kiwi"} & set(ev.actor_ids)
    assert "mrs_pell" in game.scene.present_character_ids
    sched = next(e.step for e in game.transcript if e.step and e.step.name == "scheduler")
    assert sched.data["picked"] == [] or "mrs_pell" not in sched.data["picked"]
    note = writer.prose_messages[-1][-1]["content"]
    assert "Mrs. Pell — the widow's housekeeper" in note
