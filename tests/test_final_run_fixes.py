"""The phase 0 final run's fixes (devel/docs/experiments/0.4.x-phase0-final-run.md): the card's voice in the closing
line, no empty chapter plans, the player's time and exits, the clock, the next chapter from the last one's end, and
the smaller checks (silent NPCs' words in the events, triggers in scene objects, milestone marks, examples)."""

from agentic_tavern.game import entities as E
from agentic_tavern.game import planner_checks as PC
from agentic_tavern.game import prompts as P
from agentic_tavern.game import prose_checks as C
from agentic_tavern.game import story
from agentic_tavern.game import writer as W
from agentic_tavern.game.enums import EntryKind, MilestoneStatus
from agentic_tavern.game.llm_schemas import (
    AcceptedEvent,
    ActorProposal,
    Adjudication,
    BeatCandidate,
    BeatSheet,
    ChapterPlan,
    DirectorTurn,
    MilestoneUpdate,
    PlayerAction,
    SceneUpdate,
)
from agentic_tavern.game.migrations import upgrade_game
from agentic_tavern.game.stages import commit
from agentic_tavern.game.transcript import add
from agentic_tavern.llm.client import _lookup, json_schema
from agentic_tavern.models import CardAnalysis, DirectorArc, Ending, Milestone

# --- 2. no empty chapter plans --------------------------------------------------------------------------------------


def test_require_reaches_into_list_items():
    schema = json_schema(ChapterPlan, story.CHAPTER_PLAN_REQUIRED)
    milestone = schema["$defs"]["Milestone"]
    assert "title" in milestone["required"] and milestone["properties"]["title"]["minLength"] == 1
    assert schema["$defs"]["DirectorArc"]["properties"]["central_question"]["minLength"] == 1
    plan = ChapterPlan(
        title="Two",
        arc=DirectorArc(
            milestones=[Milestone(title="a"), Milestone(title="")], possible_endings=[]
        ),
    )
    assert _lookup(plan, "arc.milestones[].title") is False  # one milestone has no title
    plan.arc.milestones[1].title = "b"
    assert _lookup(plan, "arc.milestones[].title") is True
    assert _lookup(plan, "arc.possible_endings[].title") is True  # no endings: nothing empty
    plan.arc.possible_endings = [Ending(title="")]
    assert _lookup(plan, "arc.possible_endings[].title") is False


# --- 6b. triggers in scene objects ----------------------------------------------------------------------------------


def test_a_trigger_is_cut_from_a_scene_object():
    objects = [
        "The Court's starling, perched on the stone's top, head turning to follow whichever voice says 'owe'",
        "Nell's iron poker, planted upright in the turf",
        "a bell that rings whenever someone lies",
    ]
    kept, changed = PC.strip_triggers(objects)
    assert kept == [
        "The Court's starling, perched on the stone's top",
        "Nell's iron poker, planted upright in the turf",
        "a bell that rings",  # the part naming the thing keeps the thing
    ]
    assert changed == [objects[0], objects[2]]
    res = Adjudication(scene_update=SceneUpdate(objects=objects[:2]))
    assert PC.fix_objects(res) == [f"cut triggers from objects: {objects[0]}"]
    assert res.scene_update.objects[0] == "The Court's starling, perched on the stone's top"


# --- 6a. silent NPCs' words in the events ---------------------------------------------------------------------------


def test_a_silent_npcs_speech_is_dropped_from_the_events_but_not_their_acts(game):
    res = Adjudication(
        accepted_events=[
            AcceptedEvent(description="Maine answers: the shard is fake", actor_ids=["maine"]),
            AcceptedEvent(description='Maine mutters "fake"', actor_ids=["maine"]),
            AcceptedEvent(
                description="Maine closes the door and tells Kael to sit", actor_ids=["maine"]
            ),
            AcceptedEvent(description="Lucy says the shard is hers", actor_ids=["lucy"]),
        ]
    )
    assert PC.fix_silent_lines(game, {"lucy": ActorProposal(intent="x")}, res) == [
        "dropped lines of NPCs who made no proposal: Maine"
    ]
    assert [e.description for e in res.accepted_events] == [
        "Maine closes the door.",  # the act stays; the order is a line and goes (TASK-021)
        "Lucy says the shard is hers",  # Lucy proposed
    ]


# --- 3. the player's time and exits; 6c and 6d ----------------------------------------------------------------------


def _director(description: str, **kw: object) -> DirectorTurn:
    return DirectorTurn(candidates=[BeatCandidate(description=description)], **kw)  # pyrefly: ignore[bad-argument-type]


def test_only_the_player_sends_the_player_away_or_lets_the_hours_pass(game):
    stay = PlayerAction(summary="Kael stays and asks about the debt")
    away = _director("Lucy tells Kael to go home", exit_character_ids=["player"])
    assert any("sends the player away" in p for p in PC.director_problems(game, away, 0, stay))
    leaving = PlayerAction(summary="Kael leaves", leaves_scene=True)
    assert not any(
        "sends the player away" in p for p in PC.director_problems(game, away, 0, leaving)
    )

    jump = _director(
        "The cab fades into the fog. The scene cuts to Tuesday morning: Lucy's office."
    )
    in_cab = PlayerAction(summary="Kael rides the cab across town", leaves_scene=True)
    assert any("jumps ahead in time" in p for p in PC.director_problems(game, jump, 0, in_cab))
    sleeps = PlayerAction(summary="Kael sleeps until morning", lets_time_pass=True)
    assert not any("jumps ahead" in p for p in PC.director_problems(game, jump, 0, sleeps))
    carved = _director("She asks for a name cut to answer the debt, and the stone waits.")
    assert not any("jumps ahead" in p for p in PC.director_problems(game, carved, 0, stay))


def test_examples_in_a_beat_are_not_facts(game):
    d = _director("Lucy names the debt's terms (e.g. three secrets and safe passage).")
    assert any(
        "gives examples" in p for p in PC.director_problems(game, d, 0, PlayerAction(summary="x"))
    )


def test_a_milestone_the_director_marks_reached_cites_its_turn(game):
    game.turn = 5
    game.turn_summaries[3] = "Lucy hands Kael the shard and names her price for the deal."
    vague = _director(
        "x", milestone_updates=[MilestoneUpdate(milestone_id="m1", status=MilestoneStatus.REACHED)]
    )
    action = PlayerAction(summary="Kael counts the money")
    assert any("marks m1 reached" in p for p in PC.director_problems(game, vague, 0, action))
    cited = _director(
        "x",
        milestone_updates=[
            MilestoneUpdate(
                milestone_id="m1",
                status=MilestoneStatus.REACHED,
                note="turn 3: Lucy hands over the shard",
            )
        ],
    )
    assert not any("reached" in p for p in PC.director_problems(game, cited, 0, action))
    cited.milestone_updates[
        0
    ].note = "turn 3: the crew signs the contract"  # that turn shows nothing of it
    assert any("marks m1 reached" in p for p in PC.director_problems(game, cited, 0, action))


# --- 4. the clock ---------------------------------------------------------------------------------------------------


def test_the_clock_counts_turns_and_places_under_one_time(game):
    game.scene.time = "Late night"
    assert P.clock_note(game) == ""
    game.turn = 3
    for where in ("Alley", "Clinic"):
        commit.commit(game, {}, Adjudication(scene_update=SceneUpdate(location=where)))
    assert [E.name(game, p) for p in game.time_places] == ["Bar", "Alley", "Clinic"]
    note = P.clock_note(game)
    assert "'Late night' for 3 turns, across 3 places" in note and "scene_update.time" in note
    commit.commit(game, {}, Adjudication(scene_update=SceneUpdate(time="Dawn")))
    assert (game.time_set_turn, game.time_places, P.clock_note(game)) == (
        3,
        [game.scene.place_id],
        "",
    )


def test_the_adjudicator_moves_the_clock_when_it_is_due(game):
    game.scene.time = "Monday night"
    stay = PlayerAction(summary="Kael asks about the debt")
    same = Adjudication(scene_update=SceneUpdate(time="Monday night"))
    clock = "scene_update.time is unchanged"
    assert not any(clock in p for p in PC.adjudication_problems(game, {}, same, stay))
    waits = PlayerAction(summary="Kael waits for dawn", lets_time_pass=True)
    assert any(clock in p for p in PC.adjudication_problems(game, {}, same, waits))
    game.current_beat, game.beat_turn = BeatCandidate(description="x", skips_time=True), game.turn
    skip = PlayerAction(summary="x", ooc_note="skip to morning", ooc_request="skip_time")
    assert any(clock in p for p in PC.adjudication_problems(game, {}, same, skip))
    leaves = PlayerAction(summary="Kael takes a cab home", leaves_scene=True)
    assert not any(clock in p for p in PC.adjudication_problems(game, {}, same, leaves))  # (a)
    game.current_beat = None
    game.turn = P.CLOCK_TURNS  # the time has stood this many turns, but in one scene: (b)
    assert not any("THE CLOCK" in p for p in PC.adjudication_problems(game, {}, same, stay))
    game.scene_start_turn = 2  # a new scene under the same time
    assert any("THE CLOCK" in p for p in PC.adjudication_problems(game, {}, same, stay))
    later = Adjudication(scene_update=SceneUpdate(time="Near midnight"))
    assert not any(clock in p for p in PC.adjudication_problems(game, {}, later, stay))


def test_an_older_save_gets_its_clock_from_the_commits(game):
    data = game.model_dump(mode="json") | {"version": "0.4.1"}  # before the clock
    del data["time_set_turn"], data["time_places"]
    data["transcript"] = [
        {
            "kind": "step",
            "turn": 2,
            "step": {"name": "commit", "data": {"scene": ["location → Alley", "time → Dusk"]}},
        },
        {
            "kind": "step",
            "turn": 4,
            "step": {"name": "commit", "data": {"scene": ["location → Clinic"]}},
        },
    ]
    upgrade_game(data)
    assert (data["time_set_turn"], data["time_places"]) == (2, ["Alley", "Clinic"])


# --- 5. the next chapter starts from the last one's end -------------------------------------------------------------


def test_the_next_chapter_is_told_how_the_last_one_ended(game):
    game.turn = 7
    add(game, EntryKind.PLAYER, text="I keep the map case and pay the debt.")
    game.finale_ending = "Kael paid the debt and kept the case."
    user = P.chapter_user(game)
    assert "THE PLAYER'S LAST TURNS" in user and "[turn 7] I keep the map case" in user
    assert "Never undo them" in P.ARC_PLANNER_SYSTEM
    opening = P.chapter_opening_user(game, "none")
    assert "HOW THE LAST CHAPTER ENDED: Kael paid the debt" in opening and "[turn 7]" in opening


# --- 1. the card's voice in the closing line ------------------------------------------------------------------------

FIRST_PERSON = "Write Lucy Kushinada's replies as her first-person, past-tense narration."


def test_the_narrator_is_the_character_the_directive_names(game):
    assert W.narrator(game) == ""
    game.base.analysis = CardAnalysis(style_directives=["Keep it tense.", FIRST_PERSON])
    assert W.narrator(game) == "lucy"


def test_the_note_asks_for_the_closing_line_in_the_cards_voice(game):
    sheet = BeatSheet(
        outcome="The door gives.", closing_hook="Lucy tips her hat and opens the door."
    )
    note = W._note(sheet, game)
    assert (
        "show it, do not sum it up" in note and "retell" not in note
    )  # the second person: as before
    game.base.analysis = CardAnalysis(style_directives=[FIRST_PERSON])
    note = W._note(sheet, game)
    assert note.split("\n")[1].startswith('(This note is written to Kael as "you"')
    assert (
        "retell it in the first person, past tense, in your own words, never copying this line"
        in note
    )


def test_voice_slips_in_a_first_person_past_tense_story():
    hook = "Lucy tips her fedora low over her eyes and opens the door."
    pasted = "I stood up.\n\nLucy tips her fedora low over her eyes and opens the door."
    problems = C.voice_issues(
        pasted, hook, "Lucy Kushinada", first_person=True, past_tense=True, narrator_present=True
    )
    assert [p.split(":")[0] for p in problems] == [C.HOOK_COPIED, C.NARRATOR_NAMED]
    retold = "I stood up, tipped my fedora low over my eyes and opened the door for you."
    assert (
        C.voice_issues(
            retold,
            hook,
            "Lucy Kushinada",
            first_person=True,
            past_tense=True,
            narrator_present=True,
        )
        == []
    )
    in_voice = "I waited.\n\nThe rain slackened against the glass and the bottle stood unopened."
    assert (
        C.voice_issues(
            in_voice,
            "The rain slackened against the glass and the bottle stood unopened.",
            past_tense=True,
        )
        == []
    )
    gone = "As you slid into the backseat, a man in a dark coat watched your cab."
    assert [p.split(":")[0] for p in C.voice_issues(gone, first_person=True, past_tense=True)] == [
        C.NO_NARRATOR
    ]
    # a present-tense card may end on its hook as it stands
    assert C.voice_issues("Bessie sets the tray down.", "Bessie sets the tray down.") == []


# --- the retest's follow-ups (a)-(e) (0.4.x-phase0-final-run.md, "Proposed next") -----------------------------------


def test_a_leave_moves_the_time_but_not_the_day_or_its_part(game):  # (a)
    game.scene.time = "Monday night, later"
    cab = PlayerAction(summary="Evelyn takes a cab home", leaves_scene=True)

    def flagged(new: str, action: PlayerAction = cab) -> bool:
        res = Adjudication(scene_update=SceneUpdate(time=new))
        return any(
            "the player only left" in p for p in PC.adjudication_problems(game, {}, res, action)
        )

    assert flagged("Tuesday morning, as you wake")  # Leo g31c t13
    assert flagged("The next morning")
    assert not flagged("Monday night, near midnight")
    assert not flagged(
        "Tuesday morning", PlayerAction(summary="x", leaves_scene=True, lets_time_pass=True)
    )
    game.scene.time = "9:40 p.m."
    assert not flagged("10:15 p.m.") and flagged("8:00 a.m.")
    stay = PlayerAction(summary="Evelyn talks")
    assert not flagged("Tuesday morning", stay)  # the clock's own business, not a leave


def test_the_clock_waits_in_the_finale_climax(game):  # (b)
    game.scene.time = "Dawn"
    game.turn, game.scene_start_turn = P.CLOCK_TURNS + 2, 2
    assert P.clock_due(game)
    game.arc.milestones = [
        Milestone(id="m1", title="The debt"),
        Milestone(id="m2", title="The judgment"),
    ]
    game.arc_state = "finale"
    assert not P.clock_due(game)


def test_the_editor_and_writer_tell_a_scene_without_the_narrator_in_the_third_person(game):  # (d)
    from agentic_tavern.game.narration import _voice_rule

    game.base.analysis = CardAnalysis(style_directives=[FIRST_PERSON])
    game.scene.present_character_ids = ["lucy"]
    assert "told by Lucy" in _voice_rule(game)
    game.scene.present_character_ids = []
    rule = _voice_rule(game)
    assert rule.startswith("tell this scene in the third person") and "not Lucy" in rule
    sheet = BeatSheet(outcome="x", closing_hook="y")
    note = P.continuity_user(game, "prose", sheet, "", [], "", voice=rule)
    assert "that is the story's voice, not a slip" in note


def test_a_closing_line_retold_in_the_past_tense_is_not_flagged():  # (e)
    hook = "a slow sip of the coffee, waiting for the name to sink in"
    told = "He sat back. I took a slow sip of the coffee, waiting for the name to sink in."
    pasted = "He sat back. A slow sip of the coffee, waiting for the name to sink in."
    assert C.voice_issues(told, hook, past_tense=True) == []  # Leo g31c t16
    assert [p.split(":")[0] for p in C.voice_issues(pasted, hook, past_tense=True)] == [
        C.HOOK_COPIED
    ]
