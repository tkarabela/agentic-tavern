"""Step records and transcript entries as the API sends them: typed, whatever version saved them."""

from agentic_tavern.api.schemas import EntryView
from agentic_tavern.game.llm_schemas import BeatCandidate, DirectorTurn
from agentic_tavern.game.state import Entry, StepInfo
from agentic_tavern.game.steps import (
    ActorStep,
    AdjudicatorStep,
    CandidateRecord,
    DirectorStep,
    EmptyStep,
    NarrationStep,
    RawStep,
    SeedStep,
    WriterStep,
    step_data,
)


def test_each_step_reads_back_as_its_model():
    assert isinstance(step_data("actor:lucy", {"intent": "bargain"}), ActorStep)
    assert isinstance(step_data("chapter_opening", {"npc_updates": []}), NarrationStep)
    skipped = step_data("director", {"pacing": "3 turns in scene"})
    assert isinstance(skipped, DirectorStep) and skipped.pacing and not skipped.candidates


def test_old_records_are_translated():
    old_turn = step_data(  # 0.2.0: no pressures, a score since replaced
        "director", {"candidates": [{"description": "x", "scores": {"player_agency": 3}}]}
    )
    assert isinstance(old_turn, DirectorStep)
    assert old_turn.candidates[0].pressure is None and old_turn.candidates[0].scores == {
        "player_agency": 3
    }
    old_beat = step_data(  # 0.2.0: story_moved not judged, objects added one by one
        "adjudicator", {"scene_update": {"add_objects": ["a glass"], "remove_objects": ["a coin"]}}
    )
    assert isinstance(old_beat, AdjudicatorStep) and not old_beat.story_moved_recorded
    assert (old_beat.objects_added, old_beat.objects_removed) == (["a glass"], ["a coin"])
    gm = step_data(
        "gm", {"rejected": [{"source": "lucy", "reason": "no"}], "segments": []}
    )  # 0.1.0
    assert isinstance(gm, AdjudicatorStep) and gm.rejected[0].reason == "no"
    actor = step_data("actor:lucy", {"dialogue": "Took you long enough."})  # 0.1.0
    assert isinstance(actor, ActorStep) and actor.speech_intent == "Took you long enough."
    writer = step_data("writer", {"model": "m", "retry_reason": "no quotes"})  # early 0.2.0
    assert isinstance(writer, WriterStep) and writer.retry_reason == "no quotes"
    adj = step_data("adjudicator", {"scene_update": {"player_gains": ["a shard"]}})  # 0.3.0 items
    assert isinstance(adj, AdjudicatorStep) and adj.scene_update.player_gains[0].name == "a shard"
    old = {
        "planner": {"model": "p", "source": "s"},
        "writer": {"model": "w", "source": "s"},
    }  # 0.2.0
    seed = step_data("seed", {"events": [], "models": old})
    assert isinstance(seed, SeedStep) and seed.models is not None
    assert seed.models["writer"]["model"] == "w" and seed.models["writer"]["context"] is None
    seed = step_data("seed", {"events": [], "models": {"planner": "m"}})  # unreadable: left out
    assert isinstance(seed, SeedStep) and seed.models is None


def test_records_without_a_model_come_back_raw():
    assert step_data("prepare", {}) == EmptyStep()
    assert step_data("someday", {"x": 1}) == RawStep(data={"x": 1})
    assert step_data("scheduler", {"scores": "not a list"}) == RawStep(
        data={"scores": "not a list"}
    )


def test_old_narration_and_dialogue_entries_come_as_prose():
    narration = EntryView.of(Entry(id=1, seq=1, turn=0, kind="narration", text="Neon hums."))
    dialogue = EntryView.of(
        Entry(id=2, seq=2, turn=0, kind="dialogue", speaker_id="lucy", text="Hi.")
    )
    assert (narration.kind, narration.speaker_ids) == ("prose", [])
    assert (dialogue.kind, dialogue.speaker_ids) == ("prose", ["lucy"])
    step = EntryView.of(Entry(id=3, seq=3, turn=1, kind="step", step=StepInfo(name="validate")))
    assert step.step is not None and step.step.data == EmptyStep() and step.step.status == "running"


def test_the_director_record_keeps_every_field_of_the_director_turn():
    # DirectorStep mirrors DirectorTurn (not a subclass: its candidates keep old scores and missing pressures)
    assert set(DirectorTurn.model_fields) <= set(DirectorStep.model_fields)
    assert set(BeatCandidate.model_fields) <= set(CandidateRecord.model_fields)
