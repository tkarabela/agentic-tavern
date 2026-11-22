"""Narration: the writer's prose, the continuity editor's review, and the deterministic prose checks."""

import asyncio

from agentic_tavern.game import narration
from agentic_tavern.game import prose_checks as C
from agentic_tavern.game import writer as W
from agentic_tavern.game.llm_schemas import (
    Adjudication,
    ContinuityCheck,
    ContinuityIssue,
    Moment,
)
from agentic_tavern.game.stages.validate import validate_turn
from agentic_tavern.llm.client import LLMError
from agentic_tavern.settings import NlpSettings, Settings
from tests.fakes import NO_EDITOR, SETTINGS, FakeLLM, last_prose, models, sheet


def test_agency_violations():
    assert C.agency_violations("You nod slowly and take the shard.", "Kael", "I look at her") != []
    assert C.agency_violations("You take the shard. Lucy smirks.", "Kael", "I take the shard") == []
    assert C.agency_violations("Kael decides to stay.", "Kael", "hmm") != []
    assert (
        C.agency_violations("You step inside.", "Kael", "I look", strong_only=True) == []
    )  # weak verb only
    assert (
        C.agency_violations('Lucy shrugs. "You took the job, you said yes."', "Kael", "hmm") == []
    )  # NPC speech


def test_writer_retries_once_on_missing_quotes_and_player_speech(game):
    writer = FakeLLM(
        {}, prose=["Lucy asks what it is worth. You say yes.", 'Lucy leans in. "What is it worth?"']
    )
    warnings = asyncio.run(
        narration.write_prose(game, models(FakeLLM({}), writer), sheet(), player_text="hi")
    )
    assert len(writer.prose_messages) == 2
    assert "Important:" in writer.prose_messages[1][-1]["content"]  # correction note on the retry
    assert last_prose(game).text == 'Lucy leans in. "What is it worth?"' and warnings == []
    titles = [e.step.title for e in game.transcript if e.kind == "step"]
    assert titles == [
        "Writer · fake-planner",
        "Continuity",
        "Writer · fake-planner · rewrite",
        "Continuity · re-check",
    ]


def test_writer_falls_back_to_planner(game):
    planner = FakeLLM({}, prose=['Lucy shrugs. "Fine."'])
    writer = FakeLLM({}, prose=[LLMError("down")], model="local")
    warnings = asyncio.run(
        narration.write_prose(game, models(planner, writer), sheet(), player_text="hi")
    )
    assert last_prose(game).text == 'Lucy shrugs. "Fine."'
    assert any("planner model wrote" in w for w in warnings)


def test_continuity_rewrite_requested_by_planner(game):
    issue = ContinuityIssue(
        kind="secret_leak",
        quote="works for Arasaka",
        problem="leaks Lucy's secret",
        fix="do not mention who Lucy works for",
    )
    planner = FakeLLM(
        {
            "continuity": [
                ContinuityCheck(issues=[issue], verdict="rewrite"),
                ContinuityCheck(issues=[], verdict="ok"),
            ]
        }
    )
    writer = FakeLLM(
        {}, prose=['Lucy smiles. "I work for Arasaka."', 'Lucy smiles. "What is it worth?"']
    )
    warnings = asyncio.run(
        narration.write_prose(
            game, models(planner, writer), sheet(), player_text="hi", facts=["Lucy smiles"]
        )
    )
    assert len(writer.prose_messages) == 2
    assert "do not mention who Lucy works for" in writer.prose_messages[1][-1]["content"]
    assert planner.calls == ["continuity check", "continuity check (re-check)"]
    assert last_prose(game).text == 'Lucy smiles. "What is it worth?"' and warnings == []


def test_continuity_minor_issues_only_warn(game):
    issue = ContinuityIssue(
        kind="invented_fact", quote="a cat", problem="a cat appears", fix="drop the cat"
    )
    planner = FakeLLM({"continuity": [ContinuityCheck(issues=[issue], verdict="minor")]})
    writer = FakeLLM({}, prose=['A cat watches. Lucy leans in. "Worth?"'])
    warnings = asyncio.run(
        narration.write_prose(game, models(planner, writer), sheet(), player_text="hi")
    )
    assert len(writer.prose_messages) == 1 and any("invented_fact" in w for w in warnings)


def test_continuity_failure_is_advisory(game):
    class Broken(FakeLLM):
        async def structured(self, **kw):
            raise LLMError("planner down")

    writer = FakeLLM({}, prose=['Lucy leans in. "Worth?"'])
    warnings = asyncio.run(
        narration.write_prose(game, models(Broken({}), writer), sheet(), player_text="hi")
    )
    assert last_prose(game).text == 'Lucy leans in. "Worth?"'
    assert any("continuity check failed" in w for w in warnings)


def test_agency_keyword_hits_are_judged_by_the_editor(game):
    # "until you answer" trips the keyword check; the editor says it is fine, so no rewrite happens
    planner = FakeLLM({"continuity": [ContinuityCheck(verdict="ok")]})
    writer = FakeLLM({}, prose=['Lucy waits. "Well?" She will not move until you answer her.'])
    warnings = asyncio.run(
        narration.write_prose(game, models(planner, writer), sheet(), player_text="hi")
    )
    assert len(writer.prose_messages) == 1 and warnings == []
    step = next(e.step for e in game.transcript if e.kind == "step" and e.step.name == "continuity")
    assert step.data["suspects"] and not step.data["rewrite"]


def test_agency_keyword_hits_force_a_rewrite_without_the_editor(game):
    writer = FakeLLM({}, prose=['"Fine," you say. Lucy nods.', 'Lucy nods. "Fine."'])
    asyncio.run(
        narration.write_prose(
            game, models(FakeLLM({}), writer, NO_EDITOR), sheet(), player_text="hi"
        )
    )
    assert len(writer.prose_messages) == 2


def test_continuity_can_be_disabled(game):
    planner = FakeLLM({})
    asyncio.run(
        narration.write_prose(
            game,
            models(planner, FakeLLM({}, prose=['Lucy leans in. "Worth?"']), NO_EDITOR),
            sheet(),
        )
    )
    assert planner.calls == []  # deterministic checks still run, the planner is not called


def test_repeated_phrases_and_quote_checks():
    prev = ["The neon light flickers across her face as she smiles."]
    assert C.repeated_phrases(
        "Again the neon light flickers across her face as rain falls.", prev
    ) == ["the neon light flickers across her face as"]
    assert C.repeated_phrases("Something new entirely happens here today.", prev) == []
    assert C.quote_issues('She says "hi', sheet()) != []
    assert (
        C.quote_issues("No speech at all.", sheet(moments=[Moment(who="lucy", does="waits")])) == []
    )


def test_strip_ooc():
    assert W.strip_ooc("I go to bed. ((Finish this chapter.))") == "I go to bed."
    assert W.strip_ooc("((Finish this chapter.))") == ""
    assert W.strip_ooc("Hi [OOC: be nicer] there") == "Hi there"
    assert W.strip_ooc('"Night," I say.') == '"Night," I say.'


class CutWriter(FakeLLM):
    """A writer whose server cut the prompt (KoboldCpp with too little context)."""

    async def prose(self, *, trace, **kw):
        text = await super().prose(trace=trace, **kw)
        trace[-1].context_warning = "kept 1448 of about 2900 prompt tokens"
        return text


def test_writer_prompt_cut_becomes_a_warning(game):
    writer = CutWriter({}, prose=['Lucy leans in. "Worth?"'], model="local")
    warnings = asyncio.run(
        narration.write_prose(game, models(FakeLLM({}), writer), sheet(), player_text="hi")
    )
    cut = [w for w in warnings if w.startswith(narration.WRITER_CUT)]
    assert len(cut) == 1
    assert "kept 1448" in cut[0]
    step = next(e.step for e in game.transcript if e.step and e.step.name == "writer")
    assert "prompt cut" in step.summary


def test_names_with_punctuation_are_found_in_prose():
    assert C._mentioned("D.Va (Hana Song)", 'D.Va slaps both palms flat. "Mine."')
    assert C._mentioned('Lena "Tracer" Oxton', "Tracer grins back.")
    assert C._mentioned("Jean-Luc Picard", "Jean nods.")
    assert not C._mentioned("D.Va (Hana Song)", "a d va x")
    assert not C._mentioned("Al", "Al waves.")  # too short to match reliably


def test_proper_nouns():
    text = "Ottoline Vask raised me. I owe Lucy. Ask Brigitte about the Tern Reach."
    assert C.proper_nouns(text) == ["Vask", "Lucy", "Brigitte", "Tern", "Reach"]
    typographic = f"I{chr(0x2019)}m fine, Lucy. Go."
    assert C.proper_nouns(typographic, exclude=["Lucy Kushinada"]) == []


def test_third_person_narration_and_pasted_input_force_a_rewrite(game):
    writer = FakeLLM({}, prose=['Kael steps closer. Lucy says, "No."', 'Lucy says, "No."'])
    warnings = asyncio.run(
        narration.write_prose(
            game, models(FakeLLM({}), writer), sheet(), player_text="I step closer"
        )
    )
    assert len(writer.prose_messages) == 2
    assert 'Kael is always "you"' in writer.prose_messages[1][-1]["content"]
    assert warnings == []
    assert C.pov_issues('Lucy says, "Kael, wait." You stop.', "Kael") == []  # dialogue may name him
    typed = "I put the brass compass on the table and tell her it was my mentor's"
    assert C.echoes_player(f"{typed}. Lucy frowns.", typed)
    assert not C.echoes_player("You set the compass down. Lucy frowns.", typed)


def test_a_second_rewrite_only_when_the_editor_still_asks(game):
    issue = ContinuityIssue(kind="player_agency", quote="x", problem="acts for Kael", fix="cut it")
    planner = FakeLLM(
        {"continuity": [ContinuityCheck(issues=[issue], verdict="rewrite") for _ in range(3)]}
    )
    writer = FakeLLM({}, prose=['Lucy smiles. "Deal."'] * 3)
    warnings = asyncio.run(
        narration.write_prose(game, models(planner, writer), sheet(), player_text="hi")
    )
    assert len(writer.prose_messages) == 3
    assert planner.calls.count("continuity check (re-check)") == 2
    assert any("Continuity (after rewrite): player_agency" in w for w in warnings)
    # a deterministic slip on the re-check only warns
    writer = FakeLLM({}, prose=['Kael waits. Lucy smiles. "Deal."'] * 2)
    warnings = asyncio.run(narration.write_prose(game, models(FakeLLM({}), writer), sheet()))
    assert len(writer.prose_messages) == 2 and any("third person" in w for w in warnings)


def test_unnamed_speakers_keep_their_own_label(game):
    s = sheet(moments=[Moment(who="the archivist", does="clips a badge", says="two went down")])
    note = W.writer_messages(game, "hi", s)[-1]["content"]
    assert "- the archivist: clips a badge" in note
    assert validate_turn(game, {}, Adjudication(beat_sheet=s)) == []
    assert W.sheet_speakers(game, s) == []


def test_model_hints_reach_the_editor_and_never_force_a_rewrite(game, monkeypatch):
    from agentic_tavern import nlp

    hints = Settings(paths=SETTINGS.paths, nlp=NlpSettings(agency=True, moments=True))
    monkeypatch.setattr(nlp, "agency", lambda s, text, player, typed: ["You draw your knife."])
    monkeypatch.setattr(nlp, "moment_scores", lambda s, prose, player, hyps: [0.95] * len(hyps))
    planner = FakeLLM({"continuity": [ContinuityCheck(verdict="ok")]})
    writer = FakeLLM({}, prose=['Lucy leans in. "What is it worth?" You draw your knife.'])
    beat = sheet(moments=[Moment(who="lucy", does="leans in", says="asks what it is worth")])
    asyncio.run(narration.write_prose(game, models(planner, writer, hints), beat, player_text="hi"))
    step = next(e.step for e in game.transcript if e.kind == "step" and e.step.name == "continuity")
    user = step.calls[0].messages[0]["content"]
    assert "…You draw your knife.…" in user
    assert (
        "MAY BE MISSING FROM THE PROSE" in user
        and "- Lucy Kushinada: leans in; says: asks what it is worth" in user
    )
    assert step.data["nlp"]["agency"]["hits"] and step.data["nlp"]["moments"]["scores"] == [0.95]
    assert not step.data["rewrite"] and len(writer.prose_messages) == 1
    # without the editor, a model-only suspect is not a problem
    no_editor = Settings(paths=SETTINGS.paths, game=NO_EDITOR.game, nlp=hints.nlp)
    writer = FakeLLM({}, prose=['Lucy leans in. "What is it worth?" You draw your knife.'])
    asyncio.run(
        narration.write_prose(game, models(FakeLLM({}), writer, no_editor), beat, player_text="hi")
    )
    assert len(writer.prose_messages) == 1


def test_constrained_speech_reaches_the_writer_as_exact_words(game):
    s = sheet(
        moments=[
            Moment(
                who="maine",
                does="raises his glass",
                says="says he likes your tie",
                exact_words="Мне нравится ваш галстук.",
            )
        ],
        may_state=["The glass is empty."],
    )
    note = W.writer_messages(game, "hi", s)[-1]["content"]
    assert '"Мне нравится ваш галстук."' in note and "never translates" in note
    assert "likes your tie" not in note  # the writer never learns the meaning
    assert "may reveal — through what is seen, said and done, never as a summary: The glass" in note
    assert "You may state" not in note


def test_missing_exact_words_force_a_rewrite(game):
    s = sheet(moments=[Moment(who="maine", says="greets you", exact_words="Добрый вечер.")])
    assert C.exact_words_issues(game, 'Maine nods. "Добрый вечер!"', s) == []
    assert C.exact_words_issues(game, 'Maine nods. "Добрый,  вечер…"', s) == []
    assert C.exact_words_issues(game, 'Maine nods. "Good evening."', s)
    writer = FakeLLM({}, prose=['Maine nods. "Good evening."', 'Maine nods. "Добрый вечер."'])
    warnings = asyncio.run(
        narration.write_prose(game, models(FakeLLM({}), writer), s, player_text="hi")
    )
    assert len(writer.prose_messages) == 2 and warnings == []
    assert "Maine must say exactly “Добрый вечер.”" in writer.prose_messages[1][-1]["content"]


# --- the card's point of view and tense (0.4.0-default-cards recommendation 1) ---


def test_the_cards_voice_overrides_the_second_person_default(game):
    from agentic_tavern.models import CardAnalysis

    assert W.narration_voice(game) == W.NarrationVoice("second", "present")
    assert 'Second person, present tense: "you" is Kael.' in W.writer_system(game)
    game.base.analysis = CardAnalysis(
        style_directives=[
            "Write Leo Marrin's replies as his first-person, past-tense narration.",
            "Never speak, think or act for Kael.",
        ]
    )
    voice = W.narration_voice(game)
    assert voice == W.NarrationVoice("first", "past") and not voice.second_person
    system = W.writer_system(game)
    assert "First person, past tense" in system and "never call Kael by name" not in system
    assert "you write in the first person, past tense)" in system
    game.base.analysis = CardAnalysis(
        style_directives=["Never write in the first person; keep it vivid."]
    )
    assert (
        W.narration_voice(game).person == "second"
    )  # a directive against a voice does not ask for it


def test_naming_the_player_is_no_slip_in_a_third_person_card(game):
    from agentic_tavern.game.enums import Purpose
    from agentic_tavern.models import CardAnalysis

    draft = 'Kael pushed the door open. "Late," Lucy said.'
    ctx = models(FakeLLM({}), settings=NO_EDITOR)

    def review() -> str:
        notes, _ = asyncio.run(
            narration._review(game, ctx, draft, sheet(), "I go in.", Purpose.TURN, [], "")
        )
        return notes

    assert "second person" in review()
    game.base.analysis = CardAnalysis(style_directives=["Use third-person past tense."])
    assert "second person" not in review()


# --- closing hooks: optional, and a counter for images they keep returning to (roadmap §4.3) ---


def test_without_a_hook_the_writer_stops_at_the_players_turn(game):
    note = W.writer_messages(game, "I wait.", sheet(closing_hook=""))[-1]["content"]
    assert "Length: two or three paragraphs, then stop. Stop where it is Kael's turn" in note
    note = W.writer_messages(game, "I wait.", sheet())[-1]["content"]
    assert "then stop. End on this, said once, then stop" in note and "She waits." in note


def test_the_adjudicator_hears_of_closing_images_the_last_beats_kept_returning_to(game):
    from agentic_tavern.game import prompts as P
    from agentic_tavern.game.enums import EntryKind, StepStatus
    from agentic_tavern.game.llm_schemas import PlayerAction
    from agentic_tavern.game.state import Entry, StepInfo

    def hook(turn: int, text: str) -> None:
        step = StepInfo(
            name="adjudicator",
            status=StepStatus.DONE,
            data={"beat_sheet": {"closing_hook": text}},
        )
        game.transcript.append(
            Entry(id=1000 + turn, seq=1000 + turn, turn=turn, kind=EntryKind.STEP, step=step)
        )

    for t, text in enumerate(
        [
            "Lucy turns the pencil over and waits.",
            "The pencil rolls to the edge of the table.",
            "Maine laughs; Lucy's pencil taps once.",
            "Rain on the window.",
        ]
    ):
        hook(t, text)
    assert P.hook_motifs(game) == ["pencil"]  # Lucy, a name, never counts
    assert "RECENT CLOSING IMAGES kept returning to: pencil." in P.adjudicator_user(
        game, PlayerAction(summary="x"), {}
    )
    for t, text in enumerate(
        ["A gull cries.", "Kiwi shrugs.", "", "Dawn greys.", "The bell rings."], 4
    ):
        hook(t, text)
    assert P.hook_motifs(game) == []
    assert "RECENT CLOSING IMAGES" not in P.adjudicator_user(game, PlayerAction(summary="x"), {})
