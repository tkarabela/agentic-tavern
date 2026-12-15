"""Whole turns through every stage, with fake models; out-of-character requests; validation."""

import asyncio

from agentic_tavern.game import prompts as P
from agentic_tavern.game import story, transcript
from agentic_tavern.game.enums import EntryKind
from agentic_tavern.game.llm_schemas import (
    AcceptedEvent,
    ActorProposal,
    Adjudication,
    BeatCandidate,
    DirectorTurn,
    NarrationPlan,
    PlayerAction,
    SceneUpdate,
)
from agentic_tavern.game.record_lane import run_pending
from agentic_tavern.game.stages.director import apply_director, director_reason
from agentic_tavern.game.stages.validate import planner_cuts
from agentic_tavern.game.state import StepInfo
from agentic_tavern.game.steps import step_data, step_kind
from agentic_tavern.game.turn import run_turn
from agentic_tavern.llm.trace import LLMCall
from tests.fakes import FakeLLM, models, sheet


def test_full_opening_and_turn_with_fake_llm(game):
    planner = FakeLLM(
        {
            "opening": [NarrationPlan(beat_sheet=sheet(outcome=""))],
            "interpreter": [
                PlayerAction(
                    summary="Kael asks for the shard",
                    speech="Give it back.",
                    observable_by_npcs="Kael: Give it back.",
                    addressed_character_ids=["Lucy"],
                    materiality="material",
                )
            ],
            "director": [
                DirectorTurn(
                    candidates=[BeatCandidate(description="Lucy bargains", thread_id="t1")],
                    scene_goal="bargain",
                    enter_character_ids=["kiwi"],
                )
            ],
            "actor": [
                ActorProposal(
                    intent="bargain", speech_intent="asks what it's worth", mood="amused"
                ),
                ActorProposal(intent="watch", mood="bored", action="sits down"),
            ],
            "adjudicator": [
                Adjudication(
                    beat_sheet=sheet(),
                    turn_summary="Kael demands the shard; Lucy bargains.",
                    beat_status="landed",
                    accepted_events=[
                        AcceptedEvent(description="Kiwi arrives", actor_ids=["kiwi"], public=True)
                    ],
                )
            ],
        }
    )
    writer = FakeLLM(
        {},
        prose=[
            'Neon hums. Lucy looks up. "Took you long enough."',
            'Lucy leans in. "What\'s it worth to you?" You lean on the bar.',
        ],
        model="fake-writer",
    )
    m = models(planner, writer)
    asyncio.run(story.start_game(game, m))
    assert [e.kind for e in game.transcript] == [
        "step",
        "step",
        "step",
        "prose",
        "step",
    ]  # seed, plan, writer, prose, continuity
    opening = game.transcript[3]
    assert (
        opening.speaker_ids == ["lucy"]
        and not opening.streaming
        and opening.text.startswith("Neon")
    )

    asyncio.run(run_turn(game, "Give it back.", m))
    assert game.asks_due  # TASK-084: queued for the record lane, which makes it after the turn
    asyncio.run(run_pending(game, m))
    assert not game.asks_due
    steps = [e.step for e in game.transcript if e.kind == "step"]
    names = [s.name for s in steps]
    assert names[4:7] == ["interpreter", "director", "scheduler"]
    assert names[-6:] == ["adjudicator", "commit", "writer", "continuity", "validate", "asks"]
    assert all(s.status in ("done", "skipped") for s in steps)
    assert "kiwi" in game.scene.present_character_ids  # entered via director
    assert (
        next(s for s in steps if s.name == "scheduler").data["picked"][0] == "lucy"
    )  # first name -> id
    assert game.turn_summaries[1].startswith("Kael demands") and game.beat_status == "landed"
    assert game.last_advance_turn == 1  # an advance beat landed
    warnings = next(s for s in steps if s.name == "validate").data["warnings"]
    assert any(
        "act for the player" in w for w in warnings
    )  # "You lean" was not typed (weak: warn, no retry)
    assert any(
        "Kiwi" in w and "dropped" in w for w in warnings
    )  # Kiwi's action is not in the beat sheet
    # the writer got a roleplay-style chat: system, previous prose, then the player's message + narrator note
    msgs = writer.prose_messages[-1]
    assert [x["role"] for x in msgs] == ["system", "user", "assistant", "user"]
    assert (
        msgs[-1]["content"].startswith("Give it back.") and "[Narrator note" in msgs[-1]["content"]
    )
    # the planner never wrote prose; the writer never got JSON work
    assert all("writer" not in c for c in planner.calls) and all(
        c.startswith("writer") for c in writer.calls
    )
    assert all(e.seq > 0 for e in game.transcript) and len({e.seq for e in game.transcript}) == len(
        game.transcript
    )
    # every step record reads back as its typed model (what the API sends), with no field left out
    for s in steps:
        typed = step_data(s.name, s.data)
        assert typed.kind == step_kind(s.name), s.name
        assert set(s.data) <= set(type(typed).model_fields), (
            s.name,
            set(s.data) - set(typed.model_fields),
        )


def ooc_turn(game, request, note, adjudication, prose='Lucy nods. "Night."', *, for_now=False):
    planner = FakeLLM(
        {
            "interpreter": [
                PlayerAction(
                    summary="Kael goes to bed",
                    ooc_request=request,
                    ooc_note=note,
                    ooc_for_now=for_now,
                )
            ],
            "director": [
                DirectorTurn(
                    candidates=[BeatCandidate(description="Lucy backs off", pressure="low")]
                )
            ],
            "actor": [
                ActorProposal(intent="say goodnight", speech_intent="good night", mood="tired")
            ],
            "adjudicator": [adjudication],
        }
    )
    writer = FakeLLM({}, prose=[prose])
    game.force_director = False
    asyncio.run(run_turn(game, f"I go home and go to bed. (({note}))", models(planner, writer)))
    return planner, writer


def test_ooc_end_chapter_ends_it_with_milestones_open(game):
    planner, writer = ooc_turn(
        game,
        "end_chapter",
        "Finish this chapter.",
        Adjudication(beat_sheet=sheet(), turn_summary="Kael goes home to sleep."),
    )
    assert "director turn" not in planner.calls
    director = next(
        e.step for e in game.transcript if e.kind == "step" and e.step.name == "director"
    )
    assert director.status == "skipped" and "end the chapter" in director.summary
    assert game.scene_index == 1 and game.scene_summaries == [
        "Kael goes home to sleep."
    ]  # forced close
    assert game.arc_state == "awaiting_choice" and game.milestone_status["m1"] == "pending"
    assert any(e.kind == "chapter" and "Chapter 1 complete" in e.text for e in game.transcript)
    assert "((" not in writer.prose_messages[0][-1]["content"]  # the writer never sees OOC text
    assert writer.prose_messages[0][-1]["content"].startswith("I go home and go to bed.")
    # the Arc Planner re-evaluates the unfinished milestones
    prompt = P.chapter_user(game)
    assert "UNFINISHED MILESTONES" in prompt and '"title": "Deal"' in prompt


def test_ooc_skip_time_closes_the_scene_and_softens_the_next_director(game):
    ooc_turn(
        game,
        "skip_time",
        "skip to the next morning",
        Adjudication(
            beat_sheet=sheet(),
            scene_update=SceneUpdate(elapsed="until", until="next morning"),
            turn_summary="Night passes.",
        ),
    )
    assert (
        game.scene.time == "Morning, the next day"
    )  # TASK-042: the engine's clock, by the player's skip
    assert game.force_director and game.arc_state == "active"
    assert game.pending_ooc == "skip ahead in time"
    assert "skip ahead in time" in director_reason(game, PlayerAction(summary="I wake up"))
    assert "do not put pressure on a sleeping" in P.director_user(
        game, PlayerAction(summary="x"), "scene start"
    )
    apply_director(game, DirectorTurn(candidates=[BeatCandidate(description="morning")]))
    assert game.pending_ooc == ""


def _adjudicator_prompt(game) -> str:
    adj = next(
        e.step
        for e in reversed(game.transcript)
        if e.kind == "step" and e.step.name == "adjudicator"
    )
    return adj.calls[0].messages[-1]["content"]


def test_a_skip_asked_with_the_scenes_end_is_the_players_skip(game):
    """TASK-110: '((end the scene, skip to ...))' filed as end_scene is filed as the skip in code: the adjudicator is
    given the skip's note, and the clock takes its until as the player's (as end_scene, it held the step to an hour
    and the check refused the until)."""
    ooc_turn(
        game,
        "end_scene",
        "end the scene, skip to the next morning",
        Adjudication(
            beat_sheet=sheet(),
            scene_closed=True,
            scene_update=SceneUpdate(elapsed="until", until="next morning"),
            turn_summary="Night passes.",
        ),
    )
    prompt = _adjudicator_prompt(game)
    assert "TO SKIP AHEAD IN TIME" in prompt and "TO WRAP UP THIS SCENE" not in prompt
    assert game.scene.time == "Morning, the next day" and game.pending_ooc == "skip ahead in time"
    interp = next(
        e.step for e in game.transcript if e.kind == "step" and e.step.name == "interpreter"
    )
    assert "OOC skip_time" in interp.summary and "the model filed end_scene" in interp.summary


def test_the_scenes_end_with_a_skip_to_a_place_is_the_skip_and_the_chapters_end_is_filed_as_given(
    game,
):
    """TASK-113: a skip to a place with the scene's end is the player's skip, with the note for a skip that names no
    time (TASK-110 filed it as given: e123's SOLSTICE T98, 'end the scene; skip to the care home', closed the scene
    at the clinic). The chapter's skip is the arc planner's: as before."""
    ooc_turn(
        game,
        "end_scene",
        "end the scene here; skip to inside the inn",
        Adjudication(beat_sheet=sheet()),
    )
    prompt = _adjudicator_prompt(game)
    assert "TO SKIP AHEAD TO A PLACE OR A MOMENT" in prompt
    assert "TO WRAP UP THIS SCENE" not in prompt and "TO SKIP AHEAD IN TIME" not in prompt
    ooc_turn(
        game,
        "end_chapter",
        "end the chapter; skip to the next morning",
        Adjudication(beat_sheet=sheet(), turn_summary="Kael goes home to sleep."),
    )
    assert "TO END THE CHAPTER HERE" in _adjudicator_prompt(game)
    assert "TO SKIP AHEAD IN TIME" not in _adjudicator_prompt(game)
    assert game.arc_state == "awaiting_choice"


def test_a_skip_to_a_place_filed_as_a_steer_is_the_players_skip(game):
    """TASK-113: '((skip to the loading stone))' filed as a steer is the skip, in code: the adjudicator gets the note
    for a skip to a place, the scene closes, and the remark is not kept among the player's standing wishes (as a
    steer it was a 4-minute step in the scene as it stood, and stood in the director's prompt for 33 turns)."""
    ooc_turn(
        game,
        "steer",
        "skip to the loading stone",
        Adjudication(
            beat_sheet=sheet(),
            scene_update=SceneUpdate(
                elapsed="until", until="7:40 p.m.", location="the loading stone"
            ),
            turn_summary="Mira reaches the loading stone.",
        ),
    )
    assert "TO SKIP AHEAD TO A PLACE OR A MOMENT" in _adjudicator_prompt(game)
    assert game.ooc_notes == [] and game.pending_ooc == "skip ahead in time"
    interp = next(
        e.step for e in game.transcript if e.kind == "step" and e.step.name == "interpreter"
    )
    assert "OOC skip_time" in interp.summary and "the model filed steer" in interp.summary
    ooc_turn(game, "steer", "skip the small talk", Adjudication(beat_sheet=sheet()))
    assert game.ooc_notes == ["skip the small talk"]  # goes nowhere: a wish about the telling


def test_ooc_steer_is_remembered_and_shown(game):
    planner, _ = ooc_turn(game, "steer", "make Lucy less clingy", Adjudication(beat_sheet=sheet()))
    assert game.ooc_notes == ["make Lucy less clingy"] and "director turn" in planner.calls
    assert "make Lucy less clingy" in P.director_user(
        game, PlayerAction(summary="x"), "periodic check"
    )
    assert "make Lucy less clingy" in P.adjudicator_user(game, PlayerAction(summary="x"), {})


def test_an_ooc_note_about_the_moment_lasts_only_until_the_scene_ends(game):
    ooc_turn(game, "steer", "make Lucy less clingy", Adjudication(beat_sheet=sheet()))
    ooc_turn(game, "steer", "it's Thursday", Adjudication(beat_sheet=sheet()), for_now=True)
    assert game.ooc_notes == ["make Lucy less clingy"] and game.ooc_scene_notes == ["it's Thursday"]
    assert "- it's Thursday (for this scene)" in P.adjudicator_user(
        game, PlayerAction(summary="x"), {}
    )
    ooc_turn(game, "none", "", Adjudication(beat_sheet=sheet(), scene_closed=True))
    assert game.ooc_notes == ["make Lucy less clingy"] and game.ooc_scene_notes == []


def test_planner_prompt_cuts_are_collected(game):
    first = len(game.transcript)
    actor = StepInfo(name="actor:lucy", title="Actor · Lucy")
    actor.calls = [
        LLMCall(stage="actor", label="actor: Lucy", context_warning="counted only 900"),
        LLMCall(stage="actor", label="actor: Lucy", attempt=2),
    ]
    writer = StepInfo(name="writer", title="Writer")
    writer.calls = [LLMCall(stage="writer", context_warning="cut")]  # reported by write_prose
    transcript.add(game, EntryKind.STEP, step=actor)
    transcript.add(game, EntryKind.STEP, step=writer)
    cuts = planner_cuts(game, first)
    assert len(cuts) == 1
    assert "actor: Lucy" in cuts[0]
