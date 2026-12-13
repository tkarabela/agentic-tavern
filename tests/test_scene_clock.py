"""TASK-042: the scene's clock as engine state (no LLM): the labels read and rendered, every turn's step, the rules
(no step back, hours only by the player, the day turned only by the player), undo and forks, the times set, the
chapter's step and old saves."""

import json

import pytest

from agentic_tavern.game import prompts as P
from agentic_tavern.game import scene_clock as SC
from agentic_tavern.game import story
from agentic_tavern.game import time_labels as T
from agentic_tavern.game.enums import Materiality
from agentic_tavern.game.llm_schemas import (
    AcceptedEvent,
    Adjudication,
    ChapterPlan,
    PlayerAction,
    SceneUpdate,
    TimeSet,
)
from agentic_tavern.game.migrations import load_game
from agentic_tavern.game.planner_checks import adjudication_problems
from agentic_tavern.game.stages.commit import commit
from agentic_tavern.game.state import Appointment, GameState


def at(game: GameState, time: str) -> None:
    game.scene.time = time
    SC.start(game)


def step(elapsed: str = "", **kw) -> Adjudication:
    su = SceneUpdate(elapsed=elapsed, **kw) if elapsed else SceneUpdate(**kw)
    return Adjudication(scene_update=su)


def talks(materiality: Materiality = Materiality.MINOR) -> PlayerAction:
    return PlayerAction(summary="talks", materiality=materiality)


def sleeps() -> PlayerAction:
    return PlayerAction(summary="sleeps", lets_time_pass=True)


def play(game: GameState, res: Adjudication, action: PlayerAction | None = None) -> None:
    game.turn += 1
    commit(game, {}, res, action or talks())


# --- reading and rendering labels -----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("label", "minute", "precision"),
    [
        ("9:40 p.m., the bus pulling out", 21 * 60 + 40, "minute"),
        ("Thursday, 4:41 PM", 16 * 60 + 41, "minute"),
        ("09:20, the morning after Daegu", 9 * 60 + 20, "minute"),
        ("roughly 14:26, Magpie standard clock", 14 * 60 + 26, "minute"),
        ("Tuesday morning, a little past ten", 10 * 60 + 10, "hour"),
        ("The same evening, four minutes to eleven", 22 * 60 + 56, "hour"),
        ("A wet autumn night, 1889; late, an hour or so short of midnight", 23 * 60, "hour"),
        ("Monday night, half-past nine", 21 * 60 + 30, "hour"),
        ("The small hours deepening, well past two of a wet autumn night", 2 * 60 + 30, "hour"),
        ("Twenty to six, the light going orange", 17 * 60 + 40, "hour"),
        ("Late morning, the grey gone to a thin rain", 10 * 60 + 30, "part"),
        ("Morning; grey light, the day already shortening toward dusk", 9 * 60, "part"),
        ("First light of the next morning", 5 * 60 + 30, "part"),
    ],
)
def test_a_label_reads_as_its_time_of_day(label, minute, precision):
    r = T.read_time(label)
    assert r is not None and (r.minute, r.precision) == (minute, precision)


@pytest.mark.parametrize(
    "label",
    [
        "T+0:22",
        "T+0:07 on Abara's ten-minute sweep",
        "Doors in eighteen minutes",
        "Abara's survey clock past five minutes, holding",
        "The first minutes aboard",
    ],
)
def test_a_count_is_no_time_of_day(label):
    assert T.read_time(label) is None


def test_countdowns_and_durations():
    assert T.countdown("Doors in eighteen minutes") == 18
    assert T.countdown("The survey clock on Abara's pad shows just under nine minutes left") == 9
    assert T.countdown("Late morning, roughly thirty-eight minutes before the Daegu fan-sign") == 38
    assert T.duration("two days later") == 2 * T.DAY and T.duration("half an hour") == 30


def test_a_label_renders_at_the_precision_it_was_read_with():
    assert T.render(21 * 60 + 40, "minute", "p.m.") == "9:40 p.m."
    assert T.render(16 * 60 + 41, "minute", "PM") == "4:41 PM"
    assert T.render(9 * 60 + 5, "minute", "024") == "09:05"
    assert T.render(10 * 60 + 10, "hour") == "a little past ten in the morning"
    assert T.render(23 * 60 + 56, "hour") == "nearly midnight"
    assert T.render(10 * 60 + 40, "part") == "late morning"


# --- every turn moves the clock ------------------------------------------------------------------------------------


def test_every_turn_moves_the_clock_by_its_step_or_the_default(game):
    at(game, "9:40 p.m.")
    play(game, step())  # no step given: the default of a minor input
    assert SC.now(SC.of(game)) == 21 * 60 + 40 + SC.DEFAULT_MINUTES[Materiality.MINOR]
    play(game, step(), talks(Materiality.SCENE_CHANGE))
    play(game, step("a_while"))
    assert game.scene.time == "10:22 p.m."
    steps = [(s.turn, s.minutes, s.by) for s in SC.of(game).steps]
    assert steps == [(1, 2, "default"), (2, 20, "default"), (3, 20, "adjudicator")]


def test_the_clock_never_stands_and_never_goes_back(game):
    at(game, "Tuesday morning, a little past ten")
    times = []
    for _ in range(10):
        play(game, step("moments"))
        times.append(SC.now(SC.of(game)))
    assert times == sorted(set(times))  # it moved every turn, never back
    # ten minutes on it is still a little past ten: the opening's words stand
    assert game.scene.time == "Tuesday morning, a little past ten"
    play(game, step("a_while"))
    assert game.scene.time == "Tuesday, a quarter to eleven in the morning"  # 10:40


def test_the_label_is_kept_until_the_clock_says_otherwise(game):
    at(game, "Late evening; the fire banked low")
    play(game, step("minutes"))
    assert game.scene.time == "Late evening; the fire banked low"  # still late evening
    play(game, step("an_hour"))
    assert game.scene.time == "Night"


def test_a_label_without_a_time_is_kept_with_the_time_since(game):
    at(game, "Doors in eighteen minutes")
    c = SC.of(game)
    assert c.precision == "none" and [a.what for a in c.appointments] == [
        "Doors in eighteen minutes"
    ]
    play(game, step("a_while"))
    assert game.scene.time == "Doors in eighteen minutes — a quarter of an hour on"
    assert "Doors in eighteen minutes: at 19:18, a few minutes ago" in P.public_scene(game)


def test_a_countdown_in_the_label_counts_down(game):
    at(game, "Doors in eighteen minutes")
    play(game, step("minutes"))
    assert game.scene.time == "Doors in fourteen minutes"
    at(game, "Late morning, roughly thirty-eight minutes before the Daegu fan-sign is due to begin")
    for _ in range(4):
        play(game, step("minutes"))
    assert (
        game.scene.time
        == "Late morning, roughly twenty-two minutes before the Daegu fan-sign is due to begin"
    )
    for _ in range(6):
        play(game, step("minutes"))
    assert (
        "minutes before" not in game.scene.time
    )  # the time it counted to has come: the clock's own label


def test_a_countdown_is_recounted_in_words():
    assert T.recount("just under nine minutes left", 1) == "just under one minute left"
    assert T.recount("Doors in eighteen minutes", 75) == "Doors in about an hour"
    assert T.recount("Doors in eighteen minutes", 0) is None
    assert T.number_words(38) == "thirty-eight" and T.number_words(40) == "forty"


def test_a_mission_clock_counts_on(game):
    at(game, "T+0:22 on Abara's ten-minute sweep")
    play(game, step("a_while"))
    assert game.scene.time == "T+0:42 on Abara's ten-minute sweep"
    for _ in range(3):
        play(game, step("a_while"))
    assert game.scene.time == "T+1:42 on Abara's ten-minute sweep"


@pytest.mark.parametrize(
    ("label", "minute"),
    [
        ("Friday, ten sharp", 10 * 60),
        ("Friday, ten a.m.", 10 * 60),
        ("ten in the morning", 10 * 60),
        ("two in the afternoon", 14 * 60),
        ("eleven at night", 23 * 60),
    ],
)
def test_an_hour_in_words_with_its_mark_is_a_time(label, minute):
    r = T.read_time(label)
    assert r is not None and (r.minute, r.precision) == (minute, "hour")


@pytest.mark.parametrize("label", ["Friday at ten", "two of them", "ten minutes", "at ten"])
def test_a_bare_number_word_is_still_no_time(label):
    assert T.read_time(label) is None


def test_a_time_set_on_a_day_alone_is_that_day_s_morning(game):
    at(game, "Thursday, 4:41 PM")
    assert SC.time_of(game, "Saturday") == 2 * T.DAY + 9 * 60
    assert SC.time_of(game, "Friday, ten sharp") == T.DAY + 10 * 60
    at(
        game, "4:41 PM"
    )  # no weekday known: a day alone cannot be placed; it is not asked again, and kept in its words (TASK-090)
    assert SC.time_of(game, "Saturday") is None
    res = step("moments")
    res.times_set = [TimeSet(what="the coal cart comes again", at="Saturday")]
    assert not adjudication_problems(game, {}, res, talks())
    assert not SC.fix(game, res) and len(res.times_set) == 1
    play(game, res)
    assert SC.of(game).appointments[0].words == "Saturday"


def test_the_planners_see_the_clock_and_a_character_only_the_label(game):
    at(game, "Monday night, November 1927")
    play(game, step("a_while"))
    planner = P.public_scene(game)
    assert "The clock: day 1, 23:05" in planner and "since this scene began" in planner
    seen = P.public_scene(game, viewer="lucy")
    assert "The clock" not in seen and "Time: Monday night, November 1927" in seen


# --- the rules --------------------------------------------------------------------------------------------------------


def test_hours_are_the_players(game):
    at(game, "Late evening")
    problems = adjudication_problems(game, {}, step("hours"), talks())
    assert any("hours pass only by their choice" in p for p in problems)
    play(game, step("hours"))  # past the retries: held to an hour
    assert SC.of(game).steps[-1].minutes == 60
    assert not any("elapsed" in p for p in adjudication_problems(game, {}, step("hours"), sleeps()))


def test_a_wait_is_as_long_as_the_player_asked(game):
    # EXP-080: "let a few minutes pass" is a wait the interpreter marks, and minutes are what it takes
    at(game, "Late evening")
    assert not adjudication_problems(game, {}, step("minutes"), sleeps())
    play(game, step(), sleeps())  # no step given on a wait: a while
    assert SC.of(game).steps[-1].minutes == SC.WAIT_MINUTES


def test_the_day_turns_only_by_the_player(game):
    at(game, "Monday night")
    for _ in range(10):
        play(game, step("an_hour"))
    c = SC.of(game)
    assert SC.day(c) == 0 and SC.night_ending(c) and c.steps[-1].held
    assert game.scene.time == "Monday, the small hours, before dawn"
    assert "the day turns only when the player sleeps" in P.public_scene(game)
    play(game, step("until", until="dawn"), sleeps())
    assert SC.day(c) == 1 and game.scene.time == "Tuesday, dawn"


def test_until_goes_to_the_next_coming_of_the_time(game):
    at(game, "9:40 p.m.")
    play(game, step("until", until="the next morning"), sleeps())
    assert game.scene.time == "9:00 a.m., the next day"
    play(game, step("until", until="6 p.m."), sleeps())
    assert game.scene.time == "6:00 p.m., the next day"


def test_a_night_slept_through_is_not_three_hours(game):
    # TASK-054: a sleep at 22:32 labelled hours, with the beat on the next morning, put that morning at 1:32 ("the
    # small hours")
    at(game, "10:32 p.m.")
    res = step("hours", atmosphere="The morning after the storm: grey light, wet streets")
    assert any("goes on the next day" in p for p in adjudication_problems(game, {}, res, sleeps()))
    res = Adjudication(
        scene_update=SceneUpdate(elapsed="hours"),
        accepted_events=[AcceptedEvent(description="In the morning the player reads the letter.")],
    )
    assert any("goes on the next day" in p for p in SC.problems(game, res, sleeps()))
    # three hours of sleep that are the night's: no next day named, or hours that land in the morning
    assert not SC.problems(game, step("hours", atmosphere="The room dark and still"), sleeps())
    at(game, "4:30 a.m.")
    assert not SC.problems(
        game, step("hours", atmosphere="He wakes to grey morning light"), sleeps()
    )


def test_an_until_that_names_no_time_is_asked_again(game):
    at(game, "Late evening")
    res = step("until", until="whenever")
    assert any("names no time" in p for p in adjudication_problems(game, {}, res, sleeps()))


# --- a skip goes as far as its label says (TASK-108) ----------------------------------------------------------------

H = 60
RELEASE = "RELEASE, a Sunday five weeks out, written on the board"


def on(game: GameState, d: int, minute: int) -> int:
    """The clock moved on by the player's skips to ``minute`` of game day ``d``; returns the minute."""
    c = SC.of(game)
    SC.advance(game, d * T.DAY + minute - SC.now(c), step="skip", by="player", players=True)
    assert SC.day(c) == d
    return SC.now(c)


@pytest.mark.parametrize(
    ("turn", "d", "minute", "label", "released", "minutes"),
    [
        # EXP-122.F3, SOLSTICE (the opening named no weekday): a span, a numbered day, the release by its words
        (
            "S34",
            3,
            10 * H + 10,
            "9 a.m. three weeks later, the morning of the Haeundae shoot",
            False,
            30170,
        ),
        ("S35", 4, 9 * H, "6 p.m., three weeks later", False, 30780),
        ("S45", 4, 20 * H + 19, "the night before release", False, 49106),  # set in the same answer
        ("S46", 4, 22 * H + 45, "the night before release", True, 48960),
        ("S50", 6, 10 * H + 25, "9 p.m., the night before the release", True, 46715),
        ("S51", 6, 21 * H, "8 a.m. on day 40, the release morning", True, 46740),
        ("S54", 8, 8 * H + 4, "the morning of release day, day 40", True, 44696),
        ("S56", 8, 10 * H + 30, "8 a.m. Sunday, the release day", True, 44490),
        ("S57", 9, 8 * H, "8 a.m. on the Sunday release day, day 40", True, 43200),
        ("S58", 10, 8 * H, "8 a.m. on day 40, the morning of release day", True, 41760),
        # The Orison: a numbered day ahead, and one that is today, a minute gone by
        ("O66", 3, 8 * H + 4, "8:03 a.m. on the fourth day (one minute ago)", False, 0),
        ("O77", 5, 8 * H, "8 a.m. the eighth day", False, 2880),
        ("O78", 6, 8 * H, "8:00 a.m. the tenth day", False, 4320),
    ],
)
def test_a_skip_goes_as_far_as_its_label_says(game, turn, d, minute, label, released, minutes):
    """EXP-122.F3: each of these took a day at most (the next coming of its time of day)."""
    at(game, "10:38 a.m.")
    t = on(game, d, minute)
    setting = []
    if released:  # a5, set at T45 as 'five weeks from now, Sunday': day 40, 22:45
        SC.of(game).appointments.append(
            Appointment(id="a5", what=RELEASE, at=39 * T.DAY + 22 * H + 45)
        )
    else:
        setting = [TimeSet(what=RELEASE, at="five weeks from now, Sunday")]
    target, _ = SC.until_of(game, label, setting if turn == "S45" else [])
    assert target is not None and target - t == minutes


def test_a_skip_that_names_no_more_than_its_time_goes_as_before(game):
    at(game, "10:38 a.m.")
    t = on(game, 2, 21 * H)
    for label in (
        "10 p.m. the third day",
        "the next morning",
        "6 p.m.",
        "dawn",
        "the end of the three-day fair, 11 p.m.",
    ):
        assert SC.until_of(game, label) == (
            SC.time_of(game, label),
            "" if "third" not in label else "day 3",
        )
    assert SC.until_of(game, "in twenty minutes") == (t + 20, "")


def test_a_skip_whose_day_the_clock_cannot_place_is_logged_unread(game):
    at(game, "10:38 a.m.")  # no weekday named
    on(game, 1, 14 * H + 17)
    for label in (
        "2 p.m. on the fifteenth",
        "Friday, 6 p.m.",
        "9 a.m. the day after the gala",
        "the night before release",  # no time set for the release (TASK-108 rung 3)
    ):
        target, read = SC.until_of(game, label)
        assert target == SC.time_of(game, label) and read == "its day unread"
    play(game, step("until", until="2 p.m. on the fifteenth"), sleeps())
    assert SC.of(game).steps[-1].step == "until '2 p.m. on the fifteenth' (its day unread)"


def test_a_skip_past_the_longest_is_held_and_says_so(game):
    at(game, "10:38 a.m.")
    game.turn += 1
    s, _, notes = SC.commit(game, step("until", until="8 a.m. on day 400"), sleeps(), moved=False)
    assert s.minutes == SC.LONGEST and s.held > 0
    assert notes[0].endswith("min held: a skip goes 365 days at most")
    assert SC.day(SC.of(game)) == 365


def test_a_skip_to_a_time_set_goes_to_its_day(game):
    at(game, "10:38 a.m.")
    res = step("minutes")
    res.times_set = [TimeSet(what="the gala at the old theatre", at="in three days, at 7 p.m.")]
    play(game, res)
    t = SC.now(SC.of(game))
    assert SC.until_of(game, "the morning of the gala") == (3 * T.DAY + 9 * H, "[a1]")
    assert SC.until_of(game, "9 a.m. the day after the gala") == (
        4 * T.DAY + 9 * H,
        "[a1], the day after",
    )
    assert SC.until_of(game, "the gala") == (3 * T.DAY + 19 * H, "[a1]")
    assert SC.until_of(game, "the dinner") == (None, "")  # names no time set: as before, no time
    play(game, step("until", until="the night before the gala"), sleeps())
    s = SC.of(game).steps[-1]
    assert (s.minutes, s.step) == (
        2 * T.DAY + 22 * H + 45 - t,
        "until 'the night before the gala' ([a1], the day before)",
    )


# --- a skip's label keeps the span the player asked for (TASK-109) --------------------------------------------------


def skips(note: str) -> PlayerAction:
    return PlayerAction(summary="skips ahead", ooc_note=note, ooc_request="skip_time")


def short(game: GameState, res: Adjudication, action: PlayerAction) -> list[str]:
    return [p for p in SC.problems(game, res, action) if p.startswith("the player asked to skip")]


def test_a_skip_short_of_the_span_asked_is_sent_back(game):
    """TASK-108's fork 34b: 'skip three weeks ahead', until '12:00', the noon of a deadline of Bae's (110 minutes)."""
    at(game, "10:38 a.m.")
    on(game, 3, 10 * H + 10)
    game.turn += 1
    SC.of(game).appointments.append(
        Appointment(
            id="a4", what="Bae's deadline: the tank reading in writing", at=3 * T.DAY + 12 * H
        )
    )
    asked = skips("skip three weeks ahead: the video shot, the release a month away")
    found = short(game, step("until", until="12:00"), asked)
    assert len(found) == 1 and "('21 days later, 9 a.m.')" in found[0]
    for label in ("three weeks later, 10 a.m.", "20 days later, 6 p.m.", "12:00, Bae's deadline"):
        assert not short(game, step("until", until=label), asked)
    assert not short(
        game, step("until", until="12:00"), skips("skip to noon")
    )  # a time today: as before
    # a span said in character is not the request
    in_character = skips("skip to the end of the meeting")
    in_character.speech = "The release is three weeks out."
    assert not short(game, step("until", until="12:00"), in_character)


def test_a_skip_stopped_at_a_time_set_before_the_span_names_it(game):
    """The Orison T60: 'skip two days', landed at the Magpie's fuel deadline, set in the same answer."""
    at(game, "10:38 a.m.")
    on(game, 2, 11 * H + 4)
    game.turn += 1
    asked = skips("skip two days: the rows woken one by one")
    deadline = [TimeSet(what="the Magpie's fuel deadline", at="6:04 a.m. the fourth day")]
    res = step("until", until="6 a.m. the fourth day")
    res.times_set = deadline
    assert short(game, res, asked)
    res = step("until", until="6 a.m. the fourth day, the Magpie's fuel deadline")
    res.times_set = deadline
    assert not short(game, res, asked)
    assert short(game, step("until", until="6 a.m. the fourth day"), skips("skip to day 6"))
    assert not short(game, step("until", until="8 a.m., day 6"), skips("skip to day 6"))


def test_a_skip_to_the_day_before_an_event_with_no_time_is_sent_back(game):
    """TASK-108's forks 45a, 45b: 'skip to the night before release', no time set for the release."""
    at(game, "10:38 a.m.")
    on(game, 4, 20 * H + 19)
    game.turn += 1
    asked = skips("end the scene, skip to the night before release")
    res = step("until", until="the night before release")
    assert any("an event the clock has no time for" in p for p in SC.problems(game, res, asked))
    res.times_set = [TimeSet(what=RELEASE, at="five weeks from now, Sunday")]
    assert not SC.problems(game, res, asked)
    assert not SC.problems(game, step("until", until="the next morning"), asked)


def test_a_time_set_with_the_skip_to_it_is_placed_before_the_skip(game):
    """TASK-110's smoke: the release set 'five weeks from now, Sunday' in the answer that skips to the night before it
    was placed five weeks after the landing; on the player's skip the answer's times are placed before the step, as
    its until reads them. On another turn a time is still placed after the beat's step."""
    at(game, "10:38 a.m.")
    on(game, 4, 20 * H + 19)
    res = step("until", until="Saturday night, the night before release")
    res.times_set = [TimeSet(what=RELEASE, at="five weeks from now, Sunday")]
    play(game, res, skips("end the scene, skip to the night before release"))
    c = SC.of(game)
    release = next(a for a in c.appointments if a.what == RELEASE)
    assert SC.day(c, release.at) == 4 + 35 and 0 < release.at - SC.now(c) < T.DAY


def test_the_night_before_a_time_set_is_read_before_a_span_beside_it(game):
    """TASK-110's fork 45c: 'the night before release, five weeks from now' went by the span to the release's own
    night, a day late and past the release set in the same answer."""
    at(game, "10:38 a.m.")
    t = on(game, 4, 20 * H + 19)
    setting = [TimeSet(what=RELEASE, at="five weeks from now, Sunday")]
    landed, read = SC.until_of(game, "the night before release, five weeks from now", setting)
    assert landed is not None and SC.day(SC.of(game), landed) == 4 + 34 and "the day before" in read
    # fork 45d: a weekday before it is the day before too
    landed, read = SC.until_of(game, "10 p.m., the Saturday before release", setting)
    assert landed is not None and SC.day(SC.of(game), landed) == 4 + 34 and "the day before" in read
    span, _ = SC.until_of(game, "9 a.m. three weeks later")  # a span alone: as before
    assert span is not None and span - t > 20 * T.DAY


# --- undo and forks ------------------------------------------------------------------------------------------------


def test_a_snapshot_cuts_the_clock_at_its_turn(game):
    at(game, "9:40 p.m.")
    play(game, step("a_while"))
    before = GameState.model_validate(json.loads(game.model_dump_json()))
    play(game, step("an_hour"))
    assert SC.now(SC.of(before)) == 22 * 60 and before.scene.time == "10:00 p.m."
    assert len(SC.of(game).steps) == 2


# --- the times set (TASK-042.4) -----------------------------------------------------------------------------------


def test_a_time_set_is_held_on_the_clock(game):
    at(game, "1:22 PM")
    res = step("minutes")
    res.times_set = [TimeSet(what="the fan-sign begins", at="2:00 PM")]
    play(game, res)
    assert "[a1] the fan-sign begins: at 2:00 PM, in half an hour" in P.public_scene(game)
    for _ in range(3):
        play(game, step("a_while"))
    assert "[a1] the fan-sign begins: at 2:00 PM, half an hour ago" in P.public_scene(game)
    done = step("moments")
    done.times_done = ["a1"]
    play(game, done)
    assert "TIMES SET: none" in P.public_scene(game)


def test_a_time_set_that_has_just_gone_by_is_today_s(game):
    at(game, "2:20 PM")
    res = step("moments")
    res.times_set = [TimeSet(what="the fan-sign began", at="2:00 PM")]
    play(game, res)
    assert "the fan-sign began: at 2:00 PM, a quarter of an hour ago" in P.public_scene(game)


def test_a_time_from_now_and_a_time_named_again(game):
    at(game, "9:40 p.m.")
    res = step("moments")
    res.times_set = [TimeSet(what="the air runs out", at="nine minutes left")]
    play(game, res)
    a = SC.of(game).appointments[0]
    assert a.at == 21 * 60 + 40 + 1 + 9
    again = step("moments")
    again.times_set = [TimeSet(what="The air runs out", at="in twenty minutes")]
    play(game, again)
    assert len(SC.of(game).appointments) == 1 and a.at == 21 * 60 + 42 + 20


def test_an_id_that_is_none_is_asked_again_and_a_time_with_none_is_dropped(game):
    at(game, "9:40 p.m.")
    res = step("moments")
    res.times_set = [TimeSet(what="Claire lands", at="soon"), TimeSet(what="the ferry", at=" ")]
    res.times_done = ["a7"]
    problems = adjudication_problems(game, {}, res, talks())
    assert problems == [p for p in problems if "times_done lists a7" in p] and problems
    assert (
        SC.fix(game, res)
        and [ts.what for ts in res.times_set] == ["Claire lands"]
        and res.times_done == []
    )


# --- the times set in words (TASK-090) -------------------------------------------------------------------------------


def test_a_time_tied_to_an_event_is_kept_in_its_words_and_not_asked_again(game):
    """SOLSTICE-088, T20: asked again for 'tonight, after the fan-sign', the model gave 'in two hours', and the call
    went on the list at 5:52, a time nobody set."""
    at(game, "3:52 PM")
    res = step("moments")
    res.times_set = [
        TimeSet(what="the Seoul label's answer is due", at="11 p.m. tonight"),
        TimeSet(what="the call from Seoul about money", at="tonight, after the fan-sign"),
    ]
    assert not adjudication_problems(game, {}, res, talks())
    assert not SC.fix(game, res)
    play(game, res)
    a1, a2 = SC.of(game).appointments
    assert (a1.at, a1.words) == (23 * 60, "")
    assert a2.words == "tonight, after the fan-sign" and a2.due_turn < 0
    text = SC.planner_lines(game)
    assert (
        "[a2] the call from Seoul about money: tonight, after the fan-sign (no clock time; set at"
        in text
    )
    assert "17:52" not in text and "5:52" not in text
    again = step("moments")
    again.times_set = [
        TimeSet(what="The call from Seoul about money", at="tonight, after the fan-sign")
    ]
    play(game, again)  # named again in the same words: unchanged
    assert len(SC.of(game).appointments) == 2
    done = step("moments")
    done.times_done = ["a2"]
    play(game, done)
    assert "call from Seoul" not in SC.planner_lines(game)


def test_a_time_in_words_passes_after_its_turns_or_two_days(game):
    at(game, "3:52 PM")
    res = step("moments")
    res.times_set = [TimeSet(what="the call", at="after the fan-sign")]
    play(game, res)
    a = SC.of(game).appointments[0]
    for _ in range(SC.WORDS_TURNS - 1):
        play(game, step("moments"))
    assert a.done_turn < 0
    play(game, step("moments"))
    assert a.done_turn == game.turn and "TIMES SET: none" in SC.planner_lines(game)
    res = step("moments")
    res.times_set = [TimeSet(what="the pressing order goes to the plant", at="the twenty-fifth")]
    play(game, res)
    b = SC.of(game).appointments[1]
    play(game, step("until", until="the next morning"), sleeps())
    assert b.done_turn < 0
    play(game, step("until", until="the next morning"), sleeps())
    assert b.done_turn == game.turn


def test_a_day_named_by_its_number_places_the_time_on_that_day(game):
    """SOLSTICE-086, T87: three times set days ahead ('the morning of the sixth day from today (day nine)', 'day
    eight', 'the twenty-fifth') were put on today, once the check's retry had given each a clock time."""
    at(game, "10:30 AM")
    c = SC.of(game)
    assert SC.set_time_of(game, "07:30, day 3") == 2 * T.DAY + 7 * 60 + 30
    assert (
        SC.set_time_of(game, "02:00, day 2") == T.DAY + 2 * 60
    )  # the night after day 1, before its dawn
    assert (
        SC.set_time_of(game, "the morning of the sixth day from today (day nine)")
        == 8 * T.DAY + 9 * 60
    )
    assert (
        SC.set_time_of(game, "the evening of the tenth day") == 9 * T.DAY + 19 * 60 + 30  # evening
    )
    assert SC.set_time_of(game, "in three days, at noon") == 3 * T.DAY + 12 * 60
    assert (
        SC.set_time_of(game, "half past ten today, day 1") == 10 * 60 + 30
    )  # today's, just gone by
    assert (
        SC.set_time_of(game, "the day before the performance (day eight), at the latest") is None
    )  # no time
    assert SC.set_time_of(game, "the twenty-fifth, by five o'clock in the afternoon") is None
    assert SC.set_time_of(game, "the 25th at noon") is None
    assert (
        SC.set_time_of(game, "five o'clock in the afternoon") == 17 * 60
    )  # no day named: as before
    assert SC.set_time_of(game, "in twenty minutes") == SC.now(c) + 20
    res = step("moments")
    res.times_set = [
        TimeSet(
            what="Yerim sings the title track",
            at="the morning of the sixth day from today (day nine)",
        ),
        TimeSet(
            what="the pressing order goes to the plant", at="the twenty-fifth, by five o'clock"
        ),
    ]
    play(game, res)
    a1, a2 = c.appointments
    assert SC.day(c, a1.at) == 8 and not a1.words
    assert a2.words == "the twenty-fifth, by five o'clock"


def test_an_old_save_s_times_set_load_on_the_clock(game):
    at(game, "1:22 PM")
    res = step("moments")
    res.times_set = [TimeSet(what="the fan-sign begins", at="2:00 PM")]
    play(game, res)
    raw = json.loads(game.model_dump_json())
    raw["clock"]["appointments"][0].pop("words")
    old = load_game(raw)
    assert SC.of(old).appointments[
        0
    ].words == "" and "the fan-sign begins: at 2:00 PM" in SC.planner_lines(old)


def test_an_appointment_long_past_is_dropped_from_view(game):
    at(game, "9:40 p.m.")
    res = step("moments")
    res.times_set = [TimeSet(what="the last bus", at="10 p.m.")]
    play(game, res)
    for _ in range(4):
        play(game, step("an_hour"))
    assert SC.open_appointments(SC.of(game)) == []


# --- chapters and the opening ----------------------------------------------------------------------------------------


def test_a_new_chapter_steps_to_the_time_it_opens_at(game):
    at(game, "Monday night")
    plan = ChapterPlan(title="t", time_skip="two days")
    plan.scene.time = "morning"
    story.apply_chapter(game, plan)
    c = SC.of(game)
    assert SC.day(c) == 2 and game.scene.time == "Wednesday morning"
    assert c.steps[-1].by == "chapter"


def test_a_chapter_at_the_time_it_is_now_takes_up_now(game):
    at(game, "9:40 p.m.")
    play(game, step("until", until="morning"), sleeps())  # to nine in the morning, the next day
    c = SC.of(game)
    t, d = SC.now(c), SC.day(c)
    plan = ChapterPlan(title="t", time_skip="None — a few minutes on, the same morning")
    plan.scene.time = "Nine o'clock in the morning, the third day"
    story.apply_chapter(game, plan)
    assert SC.day(c) == d and 0 <= SC.now(c) - t <= 20  # not tomorrow's nine o'clock


def test_a_new_game_opens_its_clock_from_the_opening(base_state):
    assert base_state.scene is not None
    base_state.scene.time = "Thursday, 4:32 PM"
    game = story.new_game(base_state, "first message")
    c = SC.of(game)
    assert (c.start, c.precision, c.style, c.weekday) == (16 * 60 + 32, "minute", "PM", 3)
    assert game.scene.time == "Thursday, 4:32 PM"


def test_an_opening_with_no_time_is_approximate(game):
    c = SC.of(game)  # the test card's scene has no time
    assert c.approximate and c.precision == "part" and c.start == SC.EVENING


# --- old saves (TASK-042.8) ------------------------------------------------------------------------------------------


def test_an_old_save_gets_a_clock_from_its_label_and_plays_on(game):
    raw = json.loads(game.model_dump_json())
    raw.pop("clock")
    raw["scene"]["time"] = "Tuesday morning, a little past ten"
    raw |= {"time_set_turn": 3, "time_places": ["p1"]}  # the P0 clock's fields, dropped
    old = load_game(raw)
    c = SC.of(old)
    assert (c.start, c.precision, c.weekday) == (10 * 60 + 10, "hour", 1)
    assert old.scene.time == "Tuesday morning, a little past ten"  # stands until the clock moves
    play(old, step("an_hour"))
    assert old.scene.time == "Tuesday, a little past eleven in the morning"
