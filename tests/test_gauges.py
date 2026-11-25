"""TASK-036: the card's gauges as engine state (no LLM): the start from the opening's line, the fold, the one write
path and its clamp, the adjudicator's labelled steps and the "no cause" refusal, thresholds and the director, the
views, the engine's status line, and nothing changed for a card without gauges."""

import asyncio
import json

import pytest

from agentic_tavern.cards import normalize_card
from agentic_tavern.game import gauges as G
from agentic_tavern.game import prompts as P
from agentic_tavern.game import story
from agentic_tavern.game import writer as W
from agentic_tavern.game.enums import GaugeDirection, GaugeSource, GaugeStep
from agentic_tavern.game.llm_schemas import (
    AcceptedEvent,
    ActorProposal,
    Adjudication,
    BeatCandidate,
    BeatSheet,
    DatedAdjudication,
    DirectorTurn,
    GaugeChangeRequest,
    GaugedAdjudication,
    GaugeRuleCheck,
    PlayerAction,
    adjudication_output,
)
from agentic_tavern.game.migrations import load_game
from agentic_tavern.game.planner_checks import adjudication_problems
from agentic_tavern.game.stages.commit import commit
from agentic_tavern.game.stages.director import director_reason
from agentic_tavern.game.turn import run_turn
from agentic_tavern.llm.client import json_schema, schema_hint
from agentic_tavern.models import (
    CardAnalysis,
    CardGauge,
    CardGauges,
    CharacterRecord,
    GaugeThreshold,
    SessionState,
)
from tests.fakes import FakeLLM, last_prose, models, sheet

RULE = "Oxygen falls when MARGUERITE is displeased."
FORMAT = "[O₂: 00% | Hull: 00% | Location: deck, area]"
CARD = (
    "MARGUERITE: the Orison's AI. She controls the doors, lights, air, temperature and logs.\n"
    f"End every reply with one status line in exactly this format: {FORMAT}. Update the values as the story "
    f"develops. {RULE}\n"
    "[O₂: 100% | Hull: 98% | Location: Docking ring, Airlock C]"
)
OPENING = "The airlock cycles.\n\n[O₂: 100% | Hull: 98% | Location: Docking ring, Airlock C]"
SECOND = "You wake up in the galley.\n\n[O₂: 87% | Hull: 98% | Location: Deck 2, Galley]"
DIRECTIVE = (
    f"End every reply with one status line in exactly this format: {FORMAT}. Update the values as the story "
    f"develops. {RULE}"
)


def orison() -> CardGauges:
    return CardGauges(
        format=FORMAT,
        gauges=[
            CardGauge(
                label="O₂",
                unit="%",
                start=100,
                measures="the breathable air aboard the Orison, which MARGUERITE controls",
                driver=RULE,
                driver_direction="down",
                thresholds=[
                    GaugeThreshold(at=50, direction="the air is thin: breath comes short"),
                    GaugeThreshold(at=20, direction="every breath is work: speech is short"),
                    GaugeThreshold(at=0, direction="the party cannot stay; someone collapses"),
                ],
            ),
            CardGauge(label="Hull", unit="%", start=98, measures="the Orison's hull integrity"),
        ],
        card_sentences=[
            f"End every reply with one status line in exactly this format: {FORMAT}.",
            "Update the values as the story develops.",
            RULE,
        ],
    )


@pytest.fixture
def gauged(base_state: SessionState):
    """A game of a card with The Orison's two gauges, started on its first message."""
    base_state.analysis = CardAnalysis(
        gauges=orison(), style_directives=[DIRECTIVE, "Write tersely."]
    )
    return story.new_game(base_state, OPENING)


def displeased(
    game, *, step: GaugeStep = GaugeStep.MODERATE, direction=GaugeDirection.DOWN
) -> Adjudication:
    return GaugedAdjudication(
        accepted_events=[
            AcceptedEvent(
                description="MARGUERITE, displeased, throttles the vents on Deck 2.",
                actor_ids=["lucy"],
            )
        ],
        gauge_rules=[
            GaugeRuleCheck(
                id="o2",
                happened=direction == GaugeDirection.DOWN,
                event="MARGUERITE, displeased, throttles the vents on Deck 2."
                if direction == GaugeDirection.DOWN
                else "",
                step=step,
            )
        ],
        gauge_changes=[
            GaugeChangeRequest(
                id="o2",
                direction=direction,
                step=step,
                event="MARGUERITE, displeased, throttles the vents on Deck 2.",
            )
        ],
        beat_sheet=sheet(),
        turn_summary="She throttles the vents.",
    )


# --- a card without gauges --------------------------------------------------------------------------------------


def test_a_card_without_gauges_changes_nothing(game):
    assert game.gauges is None and G.active(game) is None and game.gauge_log == []
    assert G.planner_section(game, adjudicator=True) == "" and G.actor_section(game, "lucy") == ""
    assert G.writer_note(game) == [] and G.writer_rule(game) == "" and G.director_reason(game) == ""
    text = "Prose.\n\n[O₂: 100% | Hull: 98%]"
    assert G.render(game, text) == text and G.strip(game, text) == text
    assert G.directives(game, [DIRECTIVE]) == [DIRECTIVE]
    assert adjudication_output(dated=False, gauged=False) is Adjudication
    assert adjudication_output(dated=True, gauged=False) is DatedAdjudication


def test_the_plain_schemas_show_no_gauge_fields():
    for model in (Adjudication, DatedAdjudication, CardAnalysis):
        assert "gauge" not in schema_hint(model) and "gauge" not in json.dumps(json_schema(model))
    assert '"gauge_changes"' in schema_hint(GaugedAdjudication)
    assert '"gauge_changes"' in schema_hint(adjudication_output(dated=True, gauged=True))


def test_old_saves_load_without_gauges_and_play_as_before(game):
    raw = json.loads(game.model_dump_json())
    for k in ("gauges", "gauge_log", "gauge_alerts"):
        raw.pop(k)
    loaded = load_game(raw)
    assert loaded.gauges is None and loaded.gauge_log == [] and G.active(loaded) is None


# --- the start, the fold and the one write path -----------------------------------------------------------------


def test_a_game_starts_from_its_opening_s_own_line(gauged, base_state):
    assert [d.id for d in G.defs(gauged)] == ["o2", "hull"]
    assert G.value(gauged, "o2") == 100 and G.value(gauged, "hull") == 98
    assert all(c.source == GaugeSource.START for c in gauged.gauge_log)
    second = story.new_game(base_state, SECOND)  # the card's alternate greeting: its own line
    assert G.value(second, "o2") == 87 and G.value(second, "hull") == 98
    blank = story.new_game(
        base_state, "No line here."
    )  # no line: the card's first message's values
    assert G.value(blank, "o2") == 100
    hull = G.get(gauged, "hull")
    assert hull is not None and hull.direction is None and hull.thresholds == []


def test_the_value_is_a_fold_over_the_log_and_each_write_is_logged(gauged):
    G.write(gauged, "o2", source=GaugeSource.ADJUDICATOR, delta=-7, event_id="T1.1", cause="vents")
    G.write(gauged, "o2", source=GaugeSource.ADJUDICATOR, delta=-3, event_id="T2.1", cause="cold")
    assert G.value(gauged, "o2") == 90
    assert [(c.delta, c.event_id) for c in gauged.gauge_log[2:]] == [(-7, "T1.1"), (-3, "T2.1")]
    G.write(gauged, "o2", source=GaugeSource.PLAYER, set_to=40, cause="set")
    G.write(gauged, "o2", source=GaugeSource.ADJUDICATOR, delta=-3)
    assert G.value(gauged, "o2") == 37


def test_the_write_path_clamps_to_the_range_and_the_turn_s_cap_and_logs_it(gauged):
    capped = G.write(gauged, "o2", source=GaugeSource.ADJUDICATOR, delta=-40)
    assert (
        capped is not None and capped.delta == -12 and capped.clamped
    )  # the major step is the cap
    G.write(gauged, "o2", source=GaugeSource.PLAYER, set_to=5)
    floored = G.write(gauged, "o2", source=GaugeSource.ADJUDICATOR, delta=-7)
    assert (
        floored is not None
        and floored.delta == -5
        and floored.clamped
        and G.value(gauged, "o2") == 0
    )
    over = G.write(gauged, "hull", source=GaugeSource.PLAYER, set_to=130)
    assert over is not None and over.set_to == 100 and over.clamped
    assert G.write(gauged, "nope", source=GaugeSource.PLAYER, set_to=1) is None


def test_the_steps_are_shares_of_the_range():
    from agentic_tavern.game.state import GaugeDef

    d = GaugeDef(id="o2", label="O₂", minimum=0, maximum=100)
    assert [G.amount(d, s) for s in GaugeStep] == [3, 7, 12]
    assert G.amount(GaugeDef(id="t", label="Trust", minimum=0, maximum=10), GaugeStep.SMALL) == 1


def test_the_player_edits_or_removes_a_gauge(gauged):
    assert G.edit(gauged, "o2", 30, "testing") == "O₂ set to 30%"
    assert G.value(gauged, "o2") == 30 and gauged.gauge_log[-1].source == GaugeSource.PLAYER
    assert G.edit(gauged, "hull", None) == "Hull removed"
    assert [d.id for d in G.defs(gauged)] == ["o2"] and G.get(gauged, "hull") is None
    assert G.edit(gauged, "hull", 50) == ""  # removed: no longer kept
    assert G.line(gauged).startswith("[O₂: 30% | Location:")


def test_a_saved_game_keeps_its_gauges_and_log(gauged):
    G.edit(gauged, "o2", 61)
    loaded = load_game(json.loads(gauged.model_dump_json()))
    assert loaded.gauges == gauged.gauges and G.value(loaded, "o2") == 61


# --- the adjudicator's changes ----------------------------------------------------------------------------------


def test_a_change_without_a_cause_is_refused_and_fed_back(gauged):
    res = displeased(gauged)
    assert G.change_problems(gauged, res) == []
    res.gauge_rules = [res.gauge_rules[0].model_copy(update={"happened": False, "event": ""})]
    res.gauge_changes[0].event = "She is displeased."  # no accepted event says so
    problems = adjudication_problems(gauged, {}, res, PlayerAction(summary="talks"))
    assert any("gauge_changes[0]: o2 has no cause" in p for p in problems)
    notes = G.fix_changes(gauged, res)
    assert res.gauge_changes == [] and notes and "refused" in notes[0]


def test_an_unknown_gauge_and_a_second_change_are_refused(gauged):
    res = displeased(gauged)
    res.gauge_changes.append(res.gauge_changes[0].model_copy())
    res.gauge_changes.append(res.gauge_changes[0].model_copy(update={"id": "fuel"}))
    problems = G.change_problems(gauged, res)
    assert "changes twice" in problems[0] and "'fuel' is no gauge" in problems[1]


def test_a_cause_may_be_quoted_in_part_or_by_its_index(gauged):
    res = displeased(gauged)
    res.gauge_changes[0].event = "throttles the vents on Deck 2"
    assert G.change_problems(gauged, res) == []
    res.gauge_changes[0].event = "accepted_events[0]"
    assert G.change_problems(gauged, res) == []
    res.gauge_changes[0].event = "vents"  # too short to tell
    assert G.change_problems(gauged, res)


def test_commit_applies_the_step_with_its_cause_event(gauged):
    gauged.turn = 4
    step = commit(gauged, {}, displeased(gauged))
    assert G.value(gauged, "o2") == 93
    change = gauged.gauge_log[-1]
    assert (
        change.event_id == "T4.1"
        and change.step == GaugeStep.MODERATE
        and "throttles" in change.cause
    )
    assert any(e.id == "T4.1" for e in gauged.ledger)
    assert step.gauges == ["O₂ down moderate: -7 → 93% (T4.1)"]


def test_a_rise_needs_a_cause_of_its_own(gauged):
    G.edit(gauged, "o2", 50)
    res = displeased(gauged, direction=GaugeDirection.UP, step=GaugeStep.SMALL)
    res.accepted_events[0].description = "Ivo cuts the air loop free of MARGUERITE's control."
    res.gauge_changes[0].event = "Ivo cuts the air loop free of MARGUERITE's control."
    commit(gauged, {}, res)
    assert G.value(gauged, "o2") == 53


def test_a_card_without_gauges_refuses_any_change(game):
    res = displeased(game)
    assert G.change_problems(game, res) == [
        "gauge_rules[0]: this card keeps no gauges: leave gauge_rules empty",
        "gauge_changes[0]: this card keeps no gauges: leave gauge_changes empty",
    ]


# --- thresholds and the director --------------------------------------------------------------------------------


def test_a_crossing_switches_on_its_direction_and_calls_the_director(gauged):
    G.edit(gauged, "o2", 55)
    gauged.force_director = False  # past the scene's start
    assert gauged.gauge_alerts == [] and G.conditions(gauged) == []
    commit(gauged, {}, displeased(gauged))  # 55 -> 48
    assert G.conditions(gauged)[0][1].at == 50
    assert gauged.gauge_alerts == ["O₂ is at 48%: the air is thin: breath comes short"]
    reason = director_reason(gauged, PlayerAction(summary="talks"))
    assert reason.startswith("a gauge crossed a threshold: O₂ is at 48%")
    G.director_ran(gauged)
    assert gauged.gauge_alerts == []
    assert "In force now — show it in the prose: the air is thin" in G.writer_note(gauged)[0]
    assert "Now: the air is thin" in G.actor_section(gauged, "lucy")


def test_at_the_floor_the_director_must_stage_it_and_keeps_coming_back(gauged):
    G.edit(gauged, "o2", 3)
    commit(gauged, {}, displeased(gauged))
    assert G.value(gauged, "o2") == 0
    assert "at its floor (0%): the party cannot stay; someone collapses" in gauged.gauge_alerts[-1]
    G.director_ran(gauged)
    gauged.turn, gauged.last_director_turn = 10, 10
    assert G.director_reason(gauged) == ""
    gauged.turn = 12
    assert (
        G.director_reason(gauged) == "O₂ is at its floor: the party cannot stay; someone collapses"
    )


def test_leaving_a_threshold_is_said(gauged):
    G.edit(gauged, "o2", 45)
    gauged.gauge_alerts = []
    G.write(gauged, "o2", source=GaugeSource.ADJUDICATOR, delta=7)
    assert gauged.gauge_alerts == [
        "O₂ is back to 52%: 'the air is thin: breath comes short' no longer holds"
    ]


# --- the views --------------------------------------------------------------------------------------------------


def test_the_planners_see_values_rules_last_causes_and_thresholds(gauged):
    gauged.turn = 3
    commit(gauged, {}, displeased(gauged))
    text = G.planner_section(gauged, adjudicator=True)
    assert "- [o2] O₂: 93% (0 to 100%)" in text and f'The card\'s rule: "{RULE}"' in text
    assert "Steps: small 3, moderate 7, major 12." in text
    assert "Last changes: turn 3 -7 (T3.1: MARGUERITE, displeased" in text
    assert "Ahead: at 50%: the air is thin" in text and "[hull] Hull: 98%" in text
    assert "No rule of its own" in text and "give your verdict in gauge_rules" in text
    assert "GAUGES" in P.adjudicator_user(gauged, PlayerAction(summary="x"), {})
    assert "GAUGES" in P.director_user(gauged, PlayerAction(summary="x"), "periodic check")


def test_an_actor_sees_only_the_numbers_its_character_can_read(gauged):
    hull = G.get(gauged, "hull")
    assert hull is not None
    hull.perceived_by = ["maine"]
    assert G.actor_section(gauged, "lucy") == "Readings: O₂ 100%"
    assert G.actor_section(gauged, "maine") == "Readings: O₂ 100%; Hull 98%"
    assert "WHAT YOU SENSE:\nReadings: O₂ 100%" in P.actor_user(
        gauged, "lucy", PlayerAction(summary="x")
    )


def test_the_card_s_status_line_sentences_leave_the_directives(gauged):
    shown = G.directives(gauged, [DIRECTIVE, "Write tersely."])
    assert shown[0] == "Write tersely." and "status line" not in " ".join(shown[:1])
    assert "writes its status line itself" in shown[-1]
    shared = P.shared_context(gauged)
    assert RULE not in shared and "Write tersely." in shared


def test_the_writer_is_told_not_to_write_the_line_and_never_sees_one(gauged):
    gauged.card_first_mes = OPENING
    system = W.writer_system(gauged)
    assert "[O₂: 100% | Hull: 98% | Location: Docking ring" not in system
    assert "The engine writes the status line" in system and RULE not in system
    note = W.writer_messages(gauged, "I wait.", BeatSheet(outcome="You wait."))[-1]["content"]
    assert "Readings now: O₂ 100%, Hull 98%" in note and "never write it" in note


# --- the status line --------------------------------------------------------------------------------------------


def test_the_engine_writes_the_line_from_state(gauged):
    # the place is the scene's place in the registry, with the place it is part of first ("deck, area")
    assert G.line(gauged) == "[O₂: 100% | Hull: 98% | Location: Bar]"
    from agentic_tavern.game import entities as E
    from agentic_tavern.game import places as PL
    from agentic_tavern.game.enums import EntityKind

    deck = E.register(gauged, EntityKind.PLACE, "Deck 2")
    galley = E.register(gauged, EntityKind.PLACE, "Galley")
    assert deck and galley
    PL.set_parent(gauged, galley, deck)
    E.set_place(gauged, galley)
    assert G.line(gauged) == "[O₂: 100% | Hull: 98% | Location: Deck 2, Galley]"
    assert G.render(gauged, "You step in.") == "You step in.\n\n" + G.line(gauged)


@pytest.mark.parametrize(
    "line",
    [
        "[O₂: 95% | Hull: 98% | Location: Deck 2, Galley]",
        "[O2: 95% | Hull: 98% | Location: Deck 2, Galley]",
        "**[O₂: 95% | Hull: 98% | Location: Deck 2, Galley]**",
        "[O₂: 95% — MARGUERITE hums as the vents slow | Hull: 98% | Location: Deck 2]",
        "O₂: 95% | Hull: 98%",
        "[Hull: 98% | O₂: 95%]",
        "`[O₂: 95% | Hull: 98% | Location: deck 2, galley]`",
    ],
)
def test_any_line_of_the_card_s_format_is_cut_and_no_other_text(gauged, line):
    prose = "The vents sigh. The readout on your wrist blinks.\n\n“Mind the step, dear.”"
    assert G.strip(gauged, f"{prose}\n\n{line}") == prose
    assert G.strip(gauged, f"{prose}\n\n---\n{line}\n") == prose
    rendered = G.render(gauged, f"{prose}\n\n{line}")
    assert rendered.count("O₂") == 1 and rendered.endswith(G.line(gauged))


def test_prose_that_names_a_reading_is_kept(gauged):
    prose = "Ivo reads the dial aloud. Oxygen at ninety-five, he says, and the hull is fine."
    assert G.strip(gauged, prose) == prose


def test_a_whole_turn_on_a_gauge_card_moves_o2_and_writes_the_line(gauged):
    planner = FakeLLM(
        {
            "interpreter": [PlayerAction(summary="Kael insults MARGUERITE")],
            "director": [DirectorTurn(candidates=[BeatCandidate(description="she is hurt")])],
            "actor": [ActorProposal(intent="sulk"), ActorProposal(intent="watch")],
            "adjudicator": [displeased(gauged)],
        }
    )
    writer = FakeLLM(
        {}, prose=["The vents slow.\n\n[O₂: 100% | Hull: 98% | Location: deck, area]"], model="w"
    )
    asyncio.run(run_turn(gauged, "You are a broken machine.", models(planner, writer)))
    assert G.value(gauged, "o2") == 93
    text = last_prose(gauged).text
    assert (
        text.startswith("The vents slow.")
        and text.count("[O₂") == 1
        and "[O₂: 93% | Hull: 98% |" in text
    )
    adjudicator_prompt = next(c for c in planner.calls if c == "adjudicate beat")
    assert (
        adjudicator_prompt
    )  # asked with the gauged schema (FakeLLM checks the queued answer's type)


# --- extraction -------------------------------------------------------------------------------------------------


def test_extraction_keeps_what_is_word_for_word_and_settles_the_thresholds():
    extracted = orison()
    extracted.gauges[0].driver = "Oxygen drops when she is upset."  # not the card's words
    extracted.gauges[0].thresholds = [
        GaugeThreshold(at=15, direction="faint"),
        GaugeThreshold(at=60, direction="thin"),
    ]
    extracted.gauges.append(CardGauge(label="Location"))
    problems = G.extraction_problems(extracted, CARD)
    assert any("driver is not word for word" in p for p in problems)
    assert any("must be at its floor" in p for p in problems) or any(
        "Location" in p for p in problems
    )
    assert any("'Location' is a location" in p for p in problems)
    cleaned = G.clean(extracted, CARD)
    assert [g.label for g in cleaned.gauges] == ["O₂", "Hull"]
    assert cleaned.gauges[0].driver == "" and cleaned.gauges[0].thresholds == []
    good = G.clean(orison(), CARD)
    assert not G.extraction_problems(orison(), CARD)
    assert [t.at for t in good.gauges[0].thresholds] == [50, 20, 0] and good.gauges[
        0
    ].driver_direction == "down"
    moved = orison()
    moved.gauges[0].thresholds = [
        GaugeThreshold(at=60, direction="thin"),
        GaugeThreshold(at=10, direction="faint"),
    ]
    assert [t.at for t in G.clean(moved, CARD).gauges[0].thresholds] == [
        60,
        0,
    ]  # the deepest stands for the floor


def test_a_card_without_gauges_gives_none():
    assert G.clean(CardGauges(), CARD).gauges == []
    assert G.clean(CardGauges(gauges=[CardGauge(label="Time")]), CARD).gauges == []


def test_a_card_s_extension_gauges_are_read():
    card = {
        "spec": "chara_card_v2",
        "data": {
            "name": "Orison",
            "extensions": {"agentic_tavern": {"gauges": orison().model_dump()}},
        },
    }
    loaded = normalize_card(json.dumps(card), "o.json")
    assert loaded.gauges is not None and CardGauges.model_validate(loaded.gauges) == orison()


def test_sentences_without_gauges_ask_for_no_retry():
    assert G.extraction_problems(CardGauges(card_sentences=["Trust is earned."]), CARD) == []


def test_the_planners_transcript_leaves_the_engine_s_line_out(gauged):
    from agentic_tavern.game.enums import EntryKind
    from agentic_tavern.game.transcript import add

    add(
        gauged,
        EntryKind.PROSE,
        text=G.render(gauged, "The vents sigh."),
        audience=["player", "lucy"],
    )
    assert "[O₂" in gauged.transcript[-1].text
    assert P.transcript(gauged).endswith("Narrator: The vents sigh.")
    assert P.transcript(gauged, viewer="lucy").endswith("Narrator: The vents sigh.")


def test_a_verdict_alone_moves_the_ruled_gauge_by_its_rule(gauged):
    """EXP-079: the adjudicator says whether the rule's cause happened; the engine makes the step."""
    res = displeased(gauged)
    res.gauge_changes = []
    assert G.change_problems(gauged, res) == []
    assert G.fix_changes(gauged, res) == []
    assert [(c.id, c.direction, c.step) for c in res.gauge_changes] == [
        ("o2", GaugeDirection.DOWN, GaugeStep.MODERATE)
    ]
    G.apply(gauged, res.gauge_changes, res.accepted_events)
    assert G.value(gauged, "o2") == 93


def test_a_verdict_and_a_change_of_the_same_gauge_move_it_once(gauged):
    res = displeased(gauged)
    G.fix_changes(gauged, res)
    assert len([c for c in res.gauge_changes if c.id == "o2"]) == 1


def test_a_missing_verdict_is_fed_back_and_the_gauge_holds(gauged):
    res = displeased(gauged)
    res.gauge_rules, res.gauge_changes = [], []
    assert any("no verdict for o2" in p for p in G.change_problems(gauged, res))
    assert G.fix_changes(gauged, res) == ["gauge verdict missing (o2): the gauge holds"]
    assert res.gauge_changes == []


def test_a_verdict_without_its_event_is_refused(gauged):
    res = displeased(gauged)
    res.gauge_changes = []
    res.gauge_rules[0].event = "She is cross."
    assert any(p.startswith("gauge_rules[0]") for p in G.change_problems(gauged, res))
    G.fix_changes(gauged, res)
    assert res.gauge_changes == []


def test_a_verdict_that_nothing_happened_holds_the_gauge(gauged):
    res = displeased(gauged)
    res.gauge_changes = []
    res.gauge_rules[0].happened = False
    assert G.change_problems(gauged, res) == []
    G.fix_changes(gauged, res)
    assert res.gauge_changes == []


def test_a_verdict_citing_an_event_without_the_rules_subject_is_refused(gauged):
    """EXP-079: the cause of "Oxygen falls when MARGUERITE is displeased." is shown by what MARGUERITE does."""
    o2, hull = G.get(gauged, "o2"), G.get(gauged, "hull")
    assert o2 is not None and hull is not None
    gauged.base.characters.append(
        CharacterRecord(id="marguerite", name="MARGUERITE", source_card_id="test-card")
    )
    assert G._subjects(gauged, hull) == []
    assert [sid for sid, _ in G._subjects(gauged, o2)]
    res = displeased(gauged)
    res.gauge_changes = []
    res.accepted_events.append(
        AcceptedEvent(description="Abara orders the crew back to the airlock.", actor_ids=["abara"])
    )
    res.gauge_rules[0].event = "Abara orders the crew back to the airlock."
    problems = G.change_problems(gauged, res)
    assert any("does nothing in it" in p for p in problems)
    G.fix_changes(gauged, res)
    assert res.gauge_changes == []
    assert G.change_problems(gauged, displeased(gauged)) == []  # her own act shows the cause
