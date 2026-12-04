"""Who knows what: knowledge from witnesses, NPC memory, and what each role's prompt may show."""

from agentic_tavern.game import knowledge as K
from agentic_tavern.game import prompts as P
from agentic_tavern.game import transcript
from agentic_tavern.game import writer as W
from agentic_tavern.game.enums import EntryKind
from agentic_tavern.game.llm_schemas import (
    ActorProposal,
    CarriedItem,
    PlayerAction,
    Reveal,
)
from agentic_tavern.game.state import EventRecord, GameState
from agentic_tavern.settings import GameSettings
from tests.fakes import sheet


def test_new_game_seeds_knowledge_from_witnesses(game):
    assert game.knowledge["player"] == ["e1"]
    assert game.knowledge["lucy"] == ["e1"]  # actor knows too
    assert game.knowledge["maine"] == []
    assert game.milestone_status == {"m1": "pending", "m2": "pending"}
    assert game.npc_state["lucy"].current_intent == "keep the shard"
    assert [t.id for t in game.threads] == ["t1", "t2"]


def test_transcript_uses_summaries_for_older_turns(game):
    for t in range(1, 6):
        game.turn = t
        transcript.add(game, EntryKind.PLAYER, text=f"input {t}", audience=["player", "lucy"])
        transcript.add(game, EntryKind.PROSE, text=f"prose {t}", audience=["player", "lucy"])
        game.turn_summaries[t] = f"summary {t}"
    text = P.transcript(game)
    assert (
        "summary 1" in text
        and "prose 1" not in text
        and "prose 5" in text
        and "summary 5" not in text
    )
    actor_view = P.transcript(game, viewer="lucy")
    assert "summary" not in actor_view and "prose 5" in actor_view


def test_actor_known_events_are_capped_in_chunks(game):
    from agentic_tavern.game.enums import EventSource
    from agentic_tavern.game.state import EventRecord

    # the 16k-planner row of tavern.example.toml (the default is larger)
    row16k = GameSettings(30, 10, 10)

    def add(n, actors=(), source: EventSource = EventSource.GM):
        rec = EventRecord(
            id=f"x{n}",
            description=f"event {n}",
            actor_ids=list(actors),
            witness_ids=["lucy"],
            source=source,
        )
        game.ledger.append(rec)
        game.knowledge["lucy"].append(rec.id)

    add(0, source=EventSource.REVEAL)  # a secret told to Lucy: always kept
    for n in range(1, 31):
        add(n, actors=["lucy"] if n in (2, 3) else [])
    text = P.known_events(game, "lucy", row16k)
    assert "event 1\n" in text + "\n" and "older events" not in text  # 30 recent: under the cap
    add(31)
    text = P.known_events(game, "lucy", row16k)
    lines = text.splitlines()
    assert lines[0].startswith("(…8 older events")  # a whole chunk of 10 dropped, Lucy's own 2 kept
    assert "Lucy stole the shard" in text and "event 0" in text  # seed and reveal
    assert (
        "event 2" in text
        and "event 3" in text
        and "event 1\n" not in text + "\n"
        and "event 11" in text
    )
    for n in range(
        32, 41
    ):  # until the next chunk drops, the list only grows at its end (prefix-cache friendly)
        add(n)
        assert P.known_events(game, "lucy", row16k).startswith(text)
        text = P.known_events(game, "lucy", row16k)
    add(41)
    assert P.known_events(game, "lucy", row16k).startswith("(…18 older events")


def test_only_the_newest_reveals_are_always_listed(game):
    """TASK-071: of the reveals made to a character, the ``ALWAYS_REVEALS`` newest are always listed; older ones are
    known like any other event, so the list stays bounded however many reveals a long game makes."""
    from agentic_tavern.game.enums import EventSource

    def add(n: int) -> None:
        rec = EventRecord(
            id=f"r{n}", description=f"told {n}", witness_ids=["lucy"], source=EventSource.REVEAL
        )
        game.ledger.append(rec)
        game.knowledge["lucy"].append(rec.id)

    for n in range(1, 61):
        add(n)
    _, always, rest = K.known(game, "lucy")
    reveals = [f"r{n}" for n in range(1, 61)]
    assert always == {"e1", *reveals[-K.ALWAYS_REVEALS :]}  # the seed event and the 20 newest
    assert [e.id for e in rest] == reveals[: -K.ALWAYS_REVEALS]
    small = GameSettings(actor_recent_events=5, actor_event_chunk=5, actor_own_events=0)
    text = P.known_events(game, "lucy", small)
    # the 20 newest (41 to 60), and of the older ones the recent window's 5 (36 to 40), as of any event
    assert text.startswith("(…35 older events")
    assert "told 36\n" in text and "told 60" in text and "told 35\n" not in text + "\n"
    for n in range(61, 161):  # however many more
        add(n)
        listed, _ = K.listed_events(game, "lucy", small, P.DEFAULT_MEMORY)
        assert len(listed) <= 1 + K.ALWAYS_REVEALS + small.actor_recent_events


def test_actor_event_cap_follows_game_settings(game):
    from agentic_tavern.game.state import EventRecord

    for n in range(1, 13):
        rec = EventRecord(
            id=f"y{n}",
            description=f"thing {n}",
            actor_ids=["lucy"] if n == 1 else [],
            witness_ids=["lucy"],
        )
        game.ledger.append(rec)
        game.knowledge["lucy"].append(rec.id)
    small = GameSettings(actor_recent_events=5, actor_event_chunk=5, actor_own_events=0)
    text = P.known_events(game, "lucy", small)
    assert (
        text.startswith("(…10 older events")
        and "thing 1\n" not in text + "\n"
        and "thing 11" in text
    )
    # the actor prompt uses the [game] settings it is given
    assert P.known_events(game, "lucy") in P.actor_user(game, "lucy", PlayerAction(summary="x"))
    assert text in P.actor_user(game, "lucy", PlayerAction(summary="x"), settings=small)
    keep_own = GameSettings(actor_recent_events=5, actor_event_chunk=5, actor_own_events=1)
    assert "thing 1\n" in P.known_events(game, "lucy", keep_own) + "\n"


def test_npcs_see_only_the_visible_part_of_the_inventory(game):
    game.inventory = [
        CarriedItem(name="a map case"),
        CarriedItem(name="the Tern Reach chart", concealed=True),
    ]
    actor = P.actor_user(game, "lucy", PlayerAction(summary="x"))
    assert "Kael visibly carries: a map case" in actor and "Tern Reach" not in actor
    assert "the Tern Reach chart (hidden)" in P.adjudicator_user(
        game, PlayerAction(summary="x"), {}
    )
    note = W.writer_messages(game, "hi", sheet())[-1]["content"]
    assert "You carry: a map case; the Tern Reach chart (hidden)" in note


def _told(game: GameState, eid: str, text: str, who: list[str], turn: int = 2) -> None:
    game.ledger.append(
        EventRecord(
            id=eid,
            turn=turn,
            description=text,
            actor_ids=["player"],
            witness_ids=who,
            source="player",
        )
    )
    for c in who:
        game.knowledge.setdefault(c, []).append(eid)


def test_adjudicator_sees_the_events_an_npc_recall_draws_on(game):
    _told(
        game,
        "T2.1",
        "Kael says his mentor is Orsolya Venn, who taught him to draw every wall twice",
        ["lucy"],
    )
    _told(game, "T3.1", "Kael asks for a drink and pays with two coins", ["lucy", "maine"], turn=3)
    _told(game, "T4.1", "Kael says the shard is cracked along one edge", ["lucy", "maine"], turn=4)
    recall = ActorProposal(
        speech_intent="Remind him his mentor Orsolya Venn taught him to draw every wall twice"
    )
    assert [e.id for e in K.proposal_evidence(game, "lucy", recall)] == ["T2.1"]
    # an NPC that was not told gets nothing to back such a claim
    assert K.proposal_evidence(game, "maine", recall) == []
    assert (
        K.proposal_evidence(game, "lucy", ActorProposal(speech_intent="Order another round")) == []
    )
    action = PlayerAction(summary="asks", speech="Who taught me?")
    prompt = P.adjudicator_user(game, action, {"lucy": recall})
    assert "NPC MEMORY" in prompt and "Lucy Kushinada knows [T2.1] (turn 2)" in prompt
    assert prompt.index("NPC PROPOSALS") < prompt.index("NPC MEMORY")
    assert "NPC MEMORY" not in P.adjudicator_user(
        game, action, {"lucy": ActorProposal(action="sips")}
    )


def test_npc_memory_lists_where_the_player_first_said_a_coined_word_the_npc_says(game, monkeypatch):
    """TASK-087 (EXP-108): the word was told once and then repeated in play, and the NPC answers at length about the
    page and the landing; summed rarity ranks the long, wordy events first and misses the first telling. It is listed
    now, first, and a character's name the NPC says pulls in nothing."""
    _told(game, "T2.1", "Kael tells Lucy alone that his stepmother's name is Dungar", ["lucy"])
    for t in range(3, 6):  # the word said again, in other words
        _told(
            game,
            f"T{t}.1",
            f"Kael asks Lucy again whether Dungar is on any page, at the {t} o'clock call",
            ["lucy"],
            turn=t,
        )
    for t in range(6, 12):  # what the answer's other words match better
        _told(
            game,
            f"T{t}.1",
            "Kael says aloud on the landing that the name goes on no page, that it came from his own mouth, "
            f"and that the landing is for carrying posters at half past one, not mine ({t})",
            ["lucy"],
            turn=t,
        )
    answer = ActorProposal(
        speech_intent="Dungar. That's the name and it came from your mouth, not mine, so it goes on this landing "
        "and no page of mine. Now, the posters: who carries what up at half past one? Maine, take the banner.",
        reveals=[
            Reveal(fact="Kael told Lucy his stepmother's name is Dungar", recipient_ids=["maine"])
        ],
    )
    events = [e for e in K.known(game, "lucy")[0] if e.source == "player"]
    docs = [K._words(e.description) for e in events]
    df: dict[str, int] = {}
    for d in docs:
        for w in d:
            df[w] = df.get(w, 0) + 1
    ids = [e.id for e in K.proposal_evidence(game, "lucy", answer)]
    assert ids[0] == "T2.1"  # the first telling, ahead of the ranking
    assert len(ids) <= K.EVIDENCE_EVENTS + K.EVIDENCE_COINED
    # Maine and Lucy are names, not coined words: no event is listed for them
    assert [e.id for e in K.first_tellings(game, answer, events, docs, df)] == ["T2.1"]
    prompt = P.adjudicator_user(
        game, PlayerAction(summary="asks", speech="Remind me?"), {"lucy": answer}
    )
    assert "Lucy Kushinada knows [T2.1] (turn 2)" in prompt
    # the summed-rarity ranking alone (before TASK-087) misses it
    monkeypatch.setattr(K, "first_tellings", lambda *a, **k: [])
    assert "T2.1" not in [e.id for e in K.proposal_evidence(game, "lucy", answer)]


def test_memory_denials_are_forgotten_after_their_scene(game):
    game.scene_index = 1
    for eid, scene, src, text in (
        ("T5.1", 0, "npc", "Lucy says she does not remember Kael telling her his mentor's name"),
        (
            "T5.2",
            0,
            "reveal",
            "Lucy Kushinada revealed: Lucy says Kael never told her where he grew up",
        ),
        ("T5.3", 0, "player", "Kael says he cannot remember the harbour's name"),
        ("T6.1", 1, "npc", "Lucy says she doesn't recall the toast"),
    ):
        game.ledger.append(
            EventRecord(id=eid, scene=scene, description=text, witness_ids=["lucy"], source=src)
        )
        game.knowledge["lucy"].append(eid)
    text = P.known_events(game, "lucy")
    assert "T5.1" not in text and "T5.2" not in text  # an earlier scene's denials, even a reveal
    assert (
        "T5.3" in text and "T6.1" in text
    )  # the player's own words; a denial in the current scene


def test_prompts_give_the_player_authority_over_their_own_character():
    assert "authority over facts about their own character" in P.ADJUDICATOR_SYSTEM
    assert "the world never proves it wrong" in P.ADJUDICATOR_SYSTEM
    assert "reject a proposal that contradicts established state" in P.ADJUDICATOR_SYSTEM
    assert "authority over facts about their own character" in P.INTERPRETER_SYSTEM
    assert "never claim to see, feel or find something on {player}" in P.ACTOR_SYSTEM
    assert "never choose a beat that proves" in P.DIRECTOR_SYSTEM
    assert "assumed = true" in P.NARRATION_PLAN_SYSTEM
    assert "an item they said they lack turns up" in P.CONTINUITY_SYSTEM


def test_bluffs_are_lies_not_facts():
    assert "then it is a bluff" in P.INTERPRETER_SYSTEM
    assert "the player profile" in (PlayerAction.model_fields["bluffs"].description or "")
    assert "unless the player's action lists it in bluffs" in P.ADJUDICATOR_SYSTEM
    assert "never as a fact: the truth listed with the bluff stands" in P.ADJUDICATOR_SYSTEM
    assert "it is no bluff: the claim is true" in P.ADJUDICATOR_SYSTEM
    assert "establishes nothing" in P.INTERPRETER_SYSTEM
    assert "a fact they state that is not a bluff" in P.ADJUDICATOR_SYSTEM
    assert "bluffs is a lie" in P.DIRECTOR_SYSTEM
    assert "record it as a bluff" in P.CONTINUITY_SYSTEM
    assert PlayerAction().bluffs == []  # older interpreter outputs and saves still validate


def test_writer_never_sees_secrets(game):
    game.scene.present_character_ids.append("kiwi")
    text = "\n".join(m["content"] for m in W.writer_messages(game, "hello", sheet()))
    assert "silver bob" in text and "Took you long enough." in text  # looks and voice: yes
    for private in ("SECRET-", "FEAR-", "BACKSTORY-", "keep the shard"):
        assert private not in text  # secrets, fears, backstory, goals: never


def test_continuity_prompt_sees_secrets_writer_does_not(game):
    prompt = P.continuity_user(game, "prose", sheet(), "hi", [], "")
    assert "SECRET-works-for-arasaka" in prompt  # the editor must know secrets to catch leaks
    assert "Kael" in P.continuity_system(game)
