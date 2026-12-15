"""TASK-116: the player's slash commands in a staged game. ``/close-chapter`` ends the chapter now, offered or not, and
undo reopens it; ``/add-character`` invents a person the story has not met, an actor placed nowhere, whom the director
sees apart and the writer does not until they enter. Neither is ever played as a turn."""

import asyncio
from typing import Any

import pytest

from agentic_tavern import replay as R
from agentic_tavern.errors import InvalidRequestError
from agentic_tavern.game import commands as C
from agentic_tavern.game import prompts as P
from agentic_tavern.game import sessions, story, transcript
from agentic_tavern.game.context import TurnContext
from agentic_tavern.game.enums import ActionKind, ArcState, EntryKind, GameMode
from agentic_tavern.game.ids import profiled, register, waiting_ids
from agentic_tavern.game.llm_schemas import (
    AddedCharacter,
    CastingCheck,
    CastingProblem,
    ChapterOutcome,
    PastEvent,
    PlayerAction,
)
from agentic_tavern.game.record_lane import run_pending
from agentic_tavern.game.stages import promote
from agentic_tavern.game.state import LastAction
from agentic_tavern.game.steps import PromoteStep, step_data
from agentic_tavern.llm.models import Models
from agentic_tavern.models import CastRole, Goals, Knowledge
from tests.fakes import FakeLLM, models
from tests.test_replay import PLANNER, Scripted, _json, play, saved
from tests.test_store import client, saved_game, services, wait  # noqa: F401 - the API's fixtures

DESCRIPTION = "Vera Lasko, my old fence from Night City; Lucy owes her for the shard job."


def vera(**kw: Any) -> AddedCharacter:
    fields: dict[str, Any] = {
        "name": "Vera Lasko",
        "summary": "A fence who moved the player's goods for years.",
        "traits": ["patient", "mercenary"],
        "goals": Goals(immediate=["collect what Lucy owes"], long_term=["retire rich"]),
        "secrets": ["SECRET-sold-the-player-out-once"],
        "stance_toward_player": "fond, wary",
        "history_with_player": "she fenced the player's goods for years",
        "beliefs_about_player": [Knowledge(fact="a runner she trusts", provenance="card")],
        "backstory_events": [
            PastEvent(
                description="Vera fenced the shard Lucy stole, and Lucy never paid her share",
                actor_ids=["Vera Lasko", "Lucy"],
            )
        ],
        "whereabouts": "at her stall in the night market, counting stock",
    }
    return AddedCharacter(**(fields | kw))


# --- parsing --------------------------------------------------------------------------------------------------------


def test_a_command_is_read_by_its_name_and_its_argument():
    assert C.parse("/close-chapter") == C.Command("close-chapter")
    assert C.parse("  /Close-Chapter  ") == C.Command("close-chapter")
    assert C.parse("/add-character Vera,\nmy old fence") == C.Command(
        "add-character", "Vera,\nmy old fence"
    )
    for wrong, said in (
        ("/dance", "unknown command /dance"),
        ("/add-character", "needs <description>"),
        ("/close-chapter now", "takes nothing after it"),
        ("hello", "not a command"),
    ):
        with pytest.raises(InvalidRequestError, match=said):
            C.parse(wrong)


def test_a_double_slash_is_a_literal_slash_in_a_turn():
    assert C.is_command("/close-chapter") and not C.is_command("//close-chapter")
    assert not C.is_command("I say /hi")
    assert C.literal("//shrug") == "/shrug" and C.literal("hello") == "hello"


# --- through the API ------------------------------------------------------------------------------------------------


def test_the_commands_are_listed_and_never_played_as_a_turn(client, services, base_state):  # noqa: F811
    listed = client.get("/api/games/commands").json()
    assert [c["name"] for c in listed] == ["close-chapter", "add-character"]
    assert listed[1]["arg"] == "<description>"
    gid = saved_game(services.storage.games, base_state)
    r = client.post(f"/api/games/{gid}/turn", json={"text": "/close-chapter"})
    assert r.status_code == 400 and "not a turn" in r.json()["detail"]
    r = client.post(f"/api/games/{gid}/command", json={"text": "/dance"})
    assert r.status_code == 400 and "unknown command" in r.json()["detail"]
    # // sends a literal slash as the turn's text
    assert client.post(f"/api/games/{gid}/turn", json={"text": "//shrug"}).status_code == 202
    g = wait(client, gid)
    assert [e["text"] for e in g["entries"] if e["kind"] == "player"] == ["/shrug"]


def test_close_chapter_ends_it_now_and_undo_reopens_it(client, services, base_state, monkeypatch):  # noqa: F811
    async def fake_continue(game, ctx):
        game.turn += 1
        transcript.add(game, EntryKind.CHAPTER, text=f"Chapter {game.chapter + 1}")
        game.chapter, game.arc_state = game.chapter + 1, ArcState.ACTIVE

    monkeypatch.setattr(sessions, "continue_story", fake_continue)
    gid = saved_game(services.storage.games, base_state)
    url = f"/api/games/{gid}/command"
    r = client.post(url, json={"text": "/close-chapter"})
    assert r.status_code == 202 and r.json() == {"accepted": True, "name": "close-chapter"}
    g = wait(client, gid)
    w = g["world"]
    # the outcome's call fails here (no model): the provisional line stands, and the chapter still ends
    assert w["arc_state"] == "awaiting_choice" and w["turn"] == 1
    assert w["last_action"]["kind"] == "close"
    chapters = [e["text"] for e in g["entries"] if e["kind"] == "chapter"]
    assert chapters == [f"Chapter 1 complete — {story.CLOSED_ENDING}"]
    assert story.CLOSED_BY_PLAYER in [e["text"] for e in g["entries"] if e["kind"] == "system"]
    # closed once: a second close is refused, the choice is now open
    assert client.post(url, json={"text": "/close-chapter"}).status_code == 409
    assert client.post(f"/api/games/{gid}/turn", json={"text": "hi"}).status_code == 409
    # undo reopens the chapter where it was
    assert client.post(f"/api/games/{gid}/undo").json() == {"turn": 0}
    g = client.get(f"/api/games/{gid}").json()
    assert g["world"]["arc_state"] == "active"
    assert not [e for e in g["entries"] if e["kind"] == "chapter"]
    # from the finale, its climax still open (nothing offered), it closes too; then the next chapter
    services.games.get(gid).arc_state = ArcState.FINALE
    assert client.post(url, json={"text": "/close-chapter"}).status_code == 202
    assert wait(client, gid)["world"]["arc_state"] == "awaiting_choice"
    assert client.post(f"/api/games/{gid}/chapter", json={"choice": "continue"}).status_code == 202
    assert wait(client, gid)["world"]["arc_state"] == "active"


def test_commands_are_for_staged_games_only(client, services, base_state):  # noqa: F811
    gid = saved_game(services.storage.games, base_state)
    services.games.get(gid).mode = GameMode.CHAT
    for text in ("/close-chapter", f"/add-character {DESCRIPTION}"):
        r = client.post(f"/api/games/{gid}/command", json={"text": text})
        assert r.status_code == 409 and "staged" in r.json()["detail"]


def test_add_character_runs_in_the_background_with_the_description(
    client,  # noqa: F811
    services,  # noqa: F811
    base_state,
    monkeypatch,
):
    calls = []

    async def fake_add(game, ctx, description):  # the casting call, minus the LLM
        calls.append(description)
        await asyncio.sleep(0.01)
        return "vera"

    monkeypatch.setattr(sessions, "add_character", fake_add)
    gid = saved_game(services.storage.games, base_state)
    url = f"/api/games/{gid}/command"
    assert client.post(url, json={"text": f"/add-character  {DESCRIPTION} "}).status_code == 202
    g = wait(client, gid)
    assert calls == [DESCRIPTION] and g["world"]["turn"] == 0  # not a turn
    long = client.post(url, json={"text": "/add-character " + "x" * 5000})
    assert long.status_code == 400  # longer than MAX_BRIEF


# --- /close-chapter -------------------------------------------------------------------------------------------------


def test_close_chapter_writes_the_outcome_from_the_record(game):
    planner = FakeLLM({"outcome": [ChapterOutcome(outcome="Kael left the shard question open.")]})
    asyncio.run(story.close_chapter(game, models(planner)))
    assert game.arc_state == ArcState.AWAITING_CHOICE and game.turn == 1
    assert game.finale_ending == "Kael left the shard question open."
    assert game.transcript[-1].kind == EntryKind.CHAPTER
    assert game.transcript[-1].text == "Chapter 1 complete — Kael left the shard question open."
    assert planner.calls == ["chapter outcome"]


# --- /add-character -------------------------------------------------------------------------------------------------


def test_add_character_builds_an_actor_placed_nowhere_with_a_shared_past(game):
    ledger_before = len(game.ledger)
    planner = FakeLLM({"promote": [vera()]})
    cid = asyncio.run(promote.add_character(game, models(planner), DESCRIPTION))
    c = P.characters(game)[cid]
    assert cid == "vera_lasko" and c.role == CastRole.SECONDARY and c.name == "Vera Lasko"
    assert c.secrets == ["SECRET-sold-the-player-out-once"]
    assert cid not in game.scene.present_character_ids
    rt = game.npc_state[cid]
    assert rt.added_turn == 0 and rt.whereabouts.startswith("at her stall")
    assert rt.current_intent == "collect what Lucy owes" and rt.stance_toward_player == "fond, wary"
    (shared,) = game.ledger[ledger_before:]
    assert set(shared.actor_ids) == {cid, "lucy"} and shared.source == "seed"
    assert shared.id in game.knowledge["lucy"] and shared.id in game.knowledge[cid]
    assert "never paid her share" in P.known_events(game, "lucy")  # Lucy remembers her
    st = game.transcript[-1].step
    data = step_data(st.name, st.data)
    assert (
        isinstance(data, PromoteStep) and data.added and data.manual and data.brief == DESCRIPTION
    )
    assert st.title == "Add character · Vera Lasko" and "not in the story yet" in st.summary
    prompt = st.calls[0].messages[0]["content"]
    assert f"THE PLAYER'S DESCRIPTION (canon):\n{DESCRIPTION}" in prompt
    assert "- lucy | Lucy Kushinada" in prompt  # the cast, to tie them to
    assert "BACKSTORY-orphan" in prompt  # Lucy is named: her record, so the shared past fits it


def test_the_director_sees_an_added_person_apart_and_the_writer_not_until_they_enter(game):
    cid = asyncio.run(promote.add_character(game, models(FakeLLM({"promote": [vera()]})), "Vera"))
    assert waiting_ids(game) == {cid}
    game.turn = game.scene_start_turn = (
        2  # TASK-120.4: the planners see them from the scene after the add's
    )
    assert cid not in {
        c.id for c in profiled(game)
    }  # the writer's and the director's in-play profiles
    action = PlayerAction(summary="Kael waits", observable_by_npcs="Kael waits.")
    director = P.director_user(game, action, "")
    assert "PEOPLE THE PLAYER ADDED (private)" in director
    assert "SECRET-sold-the-player-out-once" in director and "at her stall" in director
    assert P.NOT_YET_MET in P.introduced_people(game)  # the adjudicator's and planners' cast list
    assert '"not_in_the_story_yet"' in P.chapter_user(game)
    # once on stage they are an ordinary actor in play
    game.scene.present_character_ids.append(cid)
    assert waiting_ids(game) == set()
    assert cid in {c.id for c in profiled(game)}
    assert "PEOPLE THE PLAYER ADDED" not in P.director_user(game, action, "")
    assert P.NOT_YET_MET not in P.introduced_people(game)


def test_an_added_person_the_story_only_mentioned_by_name_is_that_person(game):
    mentioned = register(game, "Vera Lasko", "a fence Lucy mentioned")
    cid = asyncio.run(promote.add_character(game, models(FakeLLM({"promote": [vera()]})), "Vera"))
    assert cid == mentioned
    assert [c.id for c in game.extras] == [cid] and game.extras[0].role == CastRole.SECONDARY


def test_a_failed_add_character_adds_nobody(game):
    with pytest.raises(IndexError):  # nothing queued: the call fails
        asyncio.run(promote.add_character(game, models(FakeLLM({"promote": []})), "Vera"))
    assert game.extras == [] and game.transcript[-1].step.status == "error"
    assert game.transcript[-1].step.title == f"Add character · {promote.ADDED_NAME}"


def test_the_casting_check_reads_the_answer_against_what_the_call_was_given(game):
    found: list[str] = []
    trace: list = []
    problem = CastingProblem(kind="player", problem="'Kael owes her money': not in the description")
    planner = FakeLLM(
        {"promote": [CastingCheck(problems=[problem, CastingProblem(kind="ids", problem=" ")])]}
    )
    given = "THE PLAYER'S DESCRIPTION (canon): Vera"
    check = promote.casting_check(game, models(planner), given, trace, found)
    assert (
        asyncio.run(check(vera())) == [f"player: {problem.problem}"] == found
    )  # an empty problem is dropped
    prompt = trace[0].messages[0]["content"]
    assert prompt.startswith(given) and "SECRET-sold-the-player-out-once" in prompt
    # a failed check finds nothing: the record stands
    assert (
        asyncio.run(
            promote.casting_check(game, models(FakeLLM({"promote": []})), "", [], [])(vera())
        )
        == []
    )


# --- the replay -----------------------------------------------------------------------------------------------------


def test_a_game_with_both_commands_replays_identically(game, tmp_path):
    settings = play(game, tmp_path)  # the opening and one turn, against scripted endpoints
    planner = Scripted(
        PLANNER,
        {
            "promote": _json(
                vera(whereabouts="behind the bar"),
                CastingCheck(
                    problems=[
                        CastingProblem(kind="present", problem="'behind the bar': where Kael is")
                    ]
                ),
                vera(),  # the answer shown back once with the problem, fixed
                CastingCheck(),
            ),
            "outcome": _json(ChapterOutcome(outcome="Kael pressed Lucy for the shard.")),
        },
    )
    ctx = TurnContext(Models(planner, planner), settings)
    cid = asyncio.run(promote.add_character(game, ctx, DESCRIPTION))
    assert game.npc_state[cid].whereabouts.startswith("at her stall")  # the fixed answer
    st = game.transcript[-1].step
    data = step_data(st.name, st.data)
    assert isinstance(data, PromoteStep)
    assert data.checked == ["present: 'behind the bar': where Kael is"]
    asyncio.run(run_pending(game, ctx))
    game.last_action = LastAction(
        kind=ActionKind.CLOSE
    )  # as ``GameSessions.close_chapter`` records it
    asyncio.run(story.close_chapter(game, ctx))
    asyncio.run(run_pending(game, ctx))
    assert game.arc_state == ArcState.AWAITING_CHOICE

    recorded, calls = saved(game, tmp_path)
    acts = R.actions(recorded)
    assert [a.kind for a in acts] == ["opening", "turn", "add_character", "close"]
    assert acts[2].brief == DESCRIPTION
    result = asyncio.run(R.replay(recorded, calls, settings))
    assert result.done == 4 and result.divergences == []
    assert R.differences(R.normalized(recorded, calls), R.normalized(result.game)) == []
