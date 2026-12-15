"""TASK-042: the scene's clock as engine state, moved by what is played (RES-004 §10.2, RES-006 §6, RES-010.F3).

The game holds a minute (``SceneClock``: the opening's minute of the day and every step since, each keyed by its turn
and cause), so the time is a fold over its steps and undo, swipes and forks cut it with the state they restore.
Every played turn moves it on: the adjudicator labels how long the beat takes (``SceneUpdate.elapsed``), the code
gives the minutes, and a turn it gives none for takes the default of the player's input (its materiality), so the
clock cannot stall. It never goes back. A step of hours is the player's (their wait, rest, sleep or skip, or a
journey they make): without their skip a longer step holds at the end of the night (``hold``), while a beat's own
time passes it (TASK-046.1); on a card with a calendar the day turns only by the player, and a night played through
runs on. ``scene.time`` is rendered from it, at the precision the game opened with (``time_labels``).

Times set in the story (a meeting, the start of an event, a card's countdown) are held on the clock as appointments
(``Appointment``), which the planners see as "in 20 minutes" or "20 minutes ago"; nothing fires when one falls due.

No pacing rule reads the clock and the chapter's turn budget never moves it (RES-010.F3). Every view takes a viewer
(``label``, ``planner_lines``): in P1 everyone sees the same time."""

import re
from bisect import bisect_right
from typing import TYPE_CHECKING

from . import card_calendar as cal
from . import time_labels as T
from .enums import Elapsed, Materiality
from .state import Appointment, ClockStep, SceneClock
from .time_labels import DAY, HOUR, Precision
from .world import player_moves_on

if TYPE_CHECKING:
    from collections.abc import Sequence

    from .llm_schemas import Adjudication, PlayerAction, TimeSet
    from .state import GameState

# an opening that is a count of time since a start ('T+0:22', a mission clock): it counts on with the clock
_COUNT_UP = re.compile(r"\bT\+(\d{1,3}):(\d{2})\b")
# a chapter's skip text that names a day (TASK-043.3): a phrase, never 'next' or 'following' anywhere ('Bae's sedan
# following with its headlights dipped' had turned SOLSTICE's chapter a day)
_NAMES_A_DAY = re.compile(
    r"\b(?:the\s+)?(?:next|following)\s+(?:day|morning|afternoon|evening|night|dawn|week)\b"
    r"|\bday\s+after\b|\bovernight\b|\btomorrow\b|\bthe\s+morning\s+after\b|\bafter\s+(?:a|the)\s+night\b",
    re.IGNORECASE,
)
# a beat that goes on the next day, in the adjudicator's own words (TASK-054: an event that happens 'in the morning',
# an atmosphere of the 'morning after', given with a step of hours late in the evening)
_NEXT_DAY_BEAT = re.compile(
    r"\b(?:next|following)\s+(?:day|morning|dawn)\b|\btomorrow\b|\bovernight\b|\bin\s+the\s+morning\b"
    r"|\bmorning\s+after\b|\b(?:wakes?|woke|waking)\b|\bdawn\s+(?:breaks|comes)\b"
    r"|\bat\s+(?:dawn|sunrise|daybreak)\b",
    re.IGNORECASE,
)

# the minutes of each labelled step (TASK-042.2); minutes is 4: the turns labelled so are 3 minutes by a blind
# reading, and at 5 a run's clock came out a median 1.56 times the reading, at 4 1.33 (EXP-083)
STEP_MINUTES = {
    Elapsed.MOMENTS: 1,
    Elapsed.MINUTES: 4,
    Elapsed.A_WHILE: 20,
    Elapsed.AN_HOUR: 60,
    Elapsed.HOURS: 180,
}
# a turn the adjudicator gives no step for: by what the player's input is (EXP-080: fitted on the 11 long runs of the
# archive a reader timed, all within a factor of 2 of the reading; a turn of play is 1.5 to 5 minutes of business)
DEFAULT_MINUTES = {Materiality.MINOR: 2, Materiality.MATERIAL: 4, Materiality.SCENE_CHANGE: 20}
WAIT_MINUTES = 20  # a wait the player chose, when the adjudicator gives no step for it
PLAYERS = (Elapsed.HOURS, Elapsed.UNTIL)  # steps only the player's choice takes
LARGEST_OWN = Elapsed.AN_HOUR  # the largest step without it
BEAT = STEP_MINUTES[
    Elapsed.A_WHILE
]  # a beat's own time: it passes the night's end without the player (TASK-046.1)
DAWN = 5 * HOUR  # a game's day runs from dawn to the end of the night after it
EVENING = 19 * HOUR  # the start of a game whose opening names no time at all
NIGHT_ENDS = 4 * HOUR  # past this the director is told the night is at its end
MORNING_ENDS = 12 * HOUR  # hours landing from dawn to noon may be the next morning (TASK-054)
# the longest skip the player's choice may take (TASK-108: 14 days had held SOLSTICE's release, 35 days out; Tomas
# chose a year, 2026-12-13)
LONGEST = 365 * DAY
SHOWN_FOR = 3 * HOUR  # an appointment past due is shown this long, then it has passed
PAST_DUE_TURNS = 10  # TASK-065.1: and for no more than this many turns
TIMES_SHOWN = 8  # TASK-065.1: the times the planners see in full (past due, then the nearest ahead)
# TASK-090: a time in words (one the clock cannot place) is shown, the newest this many, until it is ended or has
# stood this many turns, or the day has turned twice since it was set
WORDS_SHOWN = 4
WORDS_TURNS = 30
WORDS_DAYS = 2
_NUMBER_WORDS = (
    "one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen"
    "|eighteen|nineteen|twenty"
)
_ORDINAL_WORDS = "first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth"
_DAY_COUNTS = {
    w: i + 1 for words in (_NUMBER_WORDS, _ORDINAL_WORDS) for i, w in enumerate(words.split("|"))
}
# TASK-090: a day named by its number, as the planners' clock counts them ('day 3', 'day nine', 'the tenth day'), or
# by days from today ('the sixth day from today', 'in three days'); the first form that matches is taken
_GAME_DAY = re.compile(rf"\bday\s+(?P<n>\d{{1,3}}|{_NUMBER_WORDS})\b", re.IGNORECASE)
_DAYS_ON = re.compile(
    rf"\b(?P<n>\d{{1,2}}|{_NUMBER_WORDS}|{_ORDINAL_WORDS})(?:st|nd|rd|th)?\s+days?\s+(?:from|after)\s+"
    r"(?:today|now|this\s+one)\b|\bin\s+(?P<m>\d{1,2}|" + _NUMBER_WORDS + r")\s+days?\b",
    re.IGNORECASE,
)
_ORDINAL_DAY = re.compile(rf"\bthe\s+(?P<n>{_ORDINAL_WORDS})\s+day\b", re.IGNORECASE)
# a day the clock cannot place: a date, a day before or after an event, next week or month
_UNPLACED_DAY = re.compile(
    r"\b\d{1,2}(?:st|nd|rd|th)\b"
    r"|\bthe\s+(?:(?:twenty|thirty)[- ]?(?:first|second|third|fourth|fifth|sixth|seventh|eighth|ninth)"
    r"|eleventh|twelfth|thirteenth|fourteenth|fifteenth|sixteenth|seventeenth|eighteenth|nineteenth|twentieth"
    r"|thirtieth)\b"
    r"|\b(?:January|February|March|April|May|June|July|August|September|October|November|December)\s+\d"
    r"|\bthe\s+day\s+(?:before|after)\b|\bnext\s+(?:week|month|year)\b",
    re.IGNORECASE,
)
_PLAIN_PARTS = frozenset({"morning", "afternoon", "evening", "night"})
# TASK-108: a span of days or weeks a skip's label goes on by, with the time of day it lands at ('9 a.m. three weeks
# later', 'after two days, at dawn'); a span without such words is not taken ('the end of the three-day festival')
_SPAN_ON = re.compile(
    r"\b(?:in|after)\s+(?P<a>[\w-]+(?:\s+and\s+a\s+half)?\s+(?:days?|weeks?|nights?))\b"
    r"|\b(?P<b>[\w-]+(?:\s+and\s+a\s+half)?\s+(?:days?|weeks?|nights?))\s+"
    r"(?:later|on|ahead|hence|afterwards?|from\s+(?:now|today))\b",
    re.IGNORECASE,
)
# TASK-108: a skip to the day before or after a time set ('the night before release', 'the morning after the gala');
# a weekday so is the day before or after too (TASK-110's fork 45d: '10 p.m., the Saturday before release' went to
# the release's own day, past the release)
_BEFORE_AFTER = re.compile(
    r"\b(?:day|night|evening|eve|morning|afternoon|monday|tuesday|wednesday|thursday|friday|saturday|sunday)"
    r"\s+(?P<rel>before|after)\b",
    re.IGNORECASE,
)
_WORD = re.compile(r"[a-z][a-z'-]{3,}")
# the words of a skip's label that say when, not what: never matched against a time set's words
_WHEN_WORDS = (
    frozenset(
        [
            "morning",
            "afternoon",
            "evening",
            "night",
            "midnight",
            "noon",
            "dawn",
            "dusk",
            "daybreak",
            "sunrise",
            "sunset",
            "light",
            "first",
            "last",
            "day",
            "days",
            "week",
            "weeks",
            "month",
            "months",
            "year",
            "years",
            "hour",
            "hours",
            "minute",
            "minutes",
            "today",
            "tonight",
            "tomorrow",
            "yesterday",
            "next",
            "following",
            "same",
            "later",
            "early",
            "late",
            "about",
            "around",
            "before",
            "after",
            "until",
            "till",
            "from",
            "with",
            "when",
            "then",
            "this",
            "that",
            "these",
            "those",
            "there",
            "where",
            "while",
            "into",
            "over",
            "past",
            "half",
            "quarter",
            "o'clock",
            "sharp",
            "exactly",
            "just",
            "time",
            "once",
            "again",
            "ahead",
            "skip",
            "back",
            "start",
            "end",
        ]
    )
    | {w.lower() for w in T.WEEKDAYS}
    | set(_NUMBER_WORDS.split("|"))
    | set(_ORDINAL_WORDS.split("|"))
)
_ORDINALS = [
    "first",
    "second",
    "third",
    "fourth",
    "fifth",
    "sixth",
    "seventh",
    "eighth",
    "ninth",
    "tenth",
]


# --- the time ----------------------------------------------------------------------------------------------------


def of(game: GameState) -> SceneClock:
    """The game's clock (one from its label, for a game that has none: ``ensure``)."""
    if game.clock is None:
        ensure(game)
    assert game.clock is not None  # noqa: S101 - ensure sets it
    return game.clock


def now(c: SceneClock) -> int:
    """The clock's minute: since midnight of the day the game opened on."""
    return c.start + sum(s.minutes for s in c.steps)


def _days(c: SceneClock) -> tuple[list[int], int]:
    """TASK-046.1: (the first minute of each game day after the opening's, the last minute of the current one), a
    fold over the steps. A day ends at the dawn after it; a step past that dawn turns the day at each dawn it
    crosses, unless it ran on without the player's skip (``ClockStep.night``): then the night runs on to the next
    dawn and the day does not turn."""
    t = c.start
    end = ((t - DAWN) // DAY + 1) * DAY + DAWN - 1
    starts: list[int] = []
    for s in c.steps:
        t += s.minutes
        while end < t:
            if not s.night:
                starts.append(end + 1)
            end += DAY
    return starts, end


def day(c: SceneClock, minute: int | None = None) -> int:
    """The game's day of ``minute`` (default now), counted from the opening's (0). A day turns at dawn when the player
    turns it (their skip, or a chapter); a time to come is on the day its dawns make it."""
    t = now(c) if minute is None else minute
    starts, end = _days(c)
    if t > end:
        return len(starts) + 1 + (t - end - 1) // DAY
    return bisect_right(starts, t)


def hold(c: SceneClock, minute: int | None = None) -> int:
    """The last minute of ``minute``'s game day (the end of the night after it): the furthest a long step goes
    without the player's skip."""
    t = now(c) if minute is None else minute
    starts, end = _days(c)
    if t > end:
        return end + ((t - end - 1) // DAY + 1) * DAY
    if (i := bisect_right(starts, t)) < len(starts):
        return starts[i] - 1
    return end


def _next_morning(t: int, minute: int) -> int:
    """TASK-046.2: 'the next morning' at ``minute``: that minute on the date after the last dawn before ``t``, the
    first after ``t``. 'Just before five the next morning', said at 23:14, is in five hours (on the game day's count it
    had been a day later); said at two in the morning, 'eight the next morning' is in six."""
    at = ((t - DAWN) // DAY + 1) * DAY + minute
    while at <= t:
        at += DAY
    return at


def night_ending(c: SceneClock) -> bool:
    """The night is at its end: the clock is between ``NIGHT_ENDS`` and dawn, and only the player turns the day."""
    return NIGHT_ENDS <= now(c) % DAY < DAWN


def day_name(game: GameState, c: SceneClock, d: int) -> str:
    """The day's name in a label: the calendar's day, else the weekday the opening named, else the day's place
    after the first ('the next day', 'the third day'); the first day has none."""
    if (calendar := cal.active(game)) is not None:
        return calendar.days[min(c.first_day + d, len(calendar.days) - 1)].name
    if c.weekday >= 0:
        return T.WEEKDAYS[(c.weekday + d) % 7]
    if d <= 0:
        return ""
    if d == 1:
        return "the next day"
    return f"the {_ORDINALS[d]} day" if d < len(_ORDINALS) else f"day {d + 1}"


def _recounted(c: SceneClock, since: int) -> str | None:
    """The opening's label with its countdown counted down by ``since`` minutes, None when it has none or the time
    it counts to has come."""
    if (mins := T.countdown(c.opening)) is None:
        return None
    return T.recount(c.opening, mins - since)


def render(game: GameState, c: SceneClock, minute: int | None = None) -> str:
    """The label of ``minute`` (default now), at the game's precision, with its day and era."""
    t = now(c) if minute is None else minute
    d = day(c, t)
    if c.precision == Precision.NONE and d == 0:
        # the opening named no time: its words, and the time since
        since = t - c.start
        if (m := _COUNT_UP.search(c.opening)) is not None:  # a mission clock: 'T+0:22' counts on
            at = int(m[1]) * 60 + int(m[2]) + since
            return f"{c.opening[: m.start(1)]}{at // 60}:{at % 60:02d}{c.opening[m.end(2) :]}"
        if since and (left := _recounted(c, since)):  # 'Doors in eighteen minutes' counts down
            return left
        if c.scene_start > c.start:
            # TASK-043.4: the opening's words hold for the opening scene only ('Immediately after boarding' had stood
            # for 100 turns); after it, the time since is all the clock knows, since no time of day was named
            words = T.span_words(since)
            return f"{words[:1].upper()}{words[1:]} in"
        return c.opening if since < 10 else f"{c.opening.rstrip('. ')} — {T.span_words(since)} on"  # noqa: PLR2004 - a few minutes
    time = T.render(t, c.precision, c.style)
    if (
        d == 0
        and t > c.start
        and time == T.render(c.start, c.precision, c.style)
        and (left := _recounted(c, t - c.start))
    ):
        # the opening's words stand while the part of the day does, but a countdown in them counts down ('Late
        # morning, roughly thirty-eight minutes before the fan-sign' to '…roughly twenty-one minutes before…')
        return left
    name = day_name(game, c, d)
    if not name:
        text = time
    elif name.startswith(
        ("the ", "day ")
    ):  # a day known only by its place: 'morning, the next day'
        text = f"{time}, {name}"
    else:  # 'Tuesday morning', 'Tuesday, a little past ten in the morning'
        text = f"{name} {time}" if time in _PLAIN_PARTS else f"{name}, {time}"
    text = text[:1].upper() + text[1:]
    return f"{text}, {c.era}" if c.era and c.era not in text else text


def label(game: GameState, viewer: str | None = None) -> str:  # noqa: ARG001 - RES-010.F3: P1's views are one
    """The time ``viewer`` sees (TASK-042.7: in P1 every character sees the same time, ``scene.time``)."""
    return game.scene.time


def _show(game: GameState, c: SceneClock) -> str:
    """Render the time into ``scene.time`` when its label changed; returns the label ("" when it did not)."""
    text = render(game, c)
    if text == c.shown:
        return ""
    c.shown = game.scene.time = text
    return text


# --- the opening, and old saves ----------------------------------------------------------------------------------


def _read(game: GameState) -> tuple[T.Reading | None, str]:
    """The opening's time: from its label, else (approximate) from the opening's words."""
    if (r := T.read_time(game.scene.time)) is not None:
        return r, ""
    for text in (game.scene.atmosphere, game.card_first_mes[:2000]):
        if (r := T.read_time(text)) is not None:
            return r, "approximate"
    return None, "approximate"


def start(game: GameState, opening: str = "") -> list[str]:
    """A new game's clock, from the opening scene's time (``scene.time``, its day named by the calendar first). A
    countdown the label gives ('Doors in eighteen minutes') is held as an appointment. Returns what was set."""
    label_text = opening or game.scene.time
    reading, how = _read(game)
    c = SceneClock(
        opening=label_text,
        first_day=game.calendar_day,
        approximate=bool(how),
    )
    guess = reading.minute if reading is not None else EVENING
    if reading is not None and not how:  # the label's own time, at its precision
        c.start, c.precision, c.style = reading.minute, reading.precision, reading.style
        c.weekday, c.era = reading.weekday, reading.era
    elif not label_text.strip():
        # no label at all: the time the opening's words give, else the evening, as a part of the day
        c.start, c.precision = guess, Precision.PART
    else:
        # a label with no time in it ('Doors in eighteen minutes'): kept as written, with the time since
        c.start, c.precision, c.weekday = guess, Precision.NONE, T.weekday(label_text)
    c.scene_start = c.start
    c.shown = render(game, c)
    game.clock = c
    notes = [
        f"the clock opens at {T.digits(c.start, '24')}"
        + (" (approximate)" if c.approximate else "")
    ]
    if (mins := T.countdown(label_text)) is not None:
        notes.append(_appoint(game, c, label_text, c.start + mins))
    return notes


def ensure(game: GameState) -> None:
    """TASK-042.8: a save from before the clock gets one from its present label, and plays on."""
    if game.clock is not None:
        return
    start(game)
    c = game.clock
    if c is not None:
        c.shown = game.scene.time  # the label stands until the clock moves


# --- advancing ---------------------------------------------------------------------------------------------------


def advance(
    game: GameState, minutes: int, *, step: str, by: str, players: bool = False
) -> ClockStep:
    """Move the clock on by ``minutes`` (never back). Without the player's skip (``players``) a longer step goes no
    further than the end of the night (``hold``), but a beat's own time (up to ``BEAT``) always passes (TASK-046.1:
    The Orison's galley had stood at 04:59 for 16 turns, EXP-088.F2). Past dawn the night runs on and the day does not
    turn (``ClockStep.night``): a calendar keeps today until the player turns it (TASK-034.5), and a scene played
    through is not 'the next day' (the replay had told the writer so eleven minutes in). Only where the label names
    the weekday does the day turn with the clock, so it stays the true one. With the skip, on a card with a calendar,
    one day at most and never past its last day; otherwise ``LONGEST``. The step is logged with what the rules held
    back."""
    c = of(game)
    t = now(c)
    wanted = max(0, minutes)
    end = hold(c, t)
    calendar = cal.active(game)
    runs_on = calendar is not None or c.weekday < 0
    if not players:
        limit = end if wanted > BEAT else max(end, t + wanted)
    elif calendar is not None:
        days_left = len(calendar.days) - 1 - (c.first_day + day(c, t))
        limit = end + DAY * min(1, max(0, days_left))
    else:
        limit = t + LONGEST
    taken = max(0, min(wanted, limit - t))
    s = ClockStep(
        turn=game.turn,
        minutes=taken,
        step=step,
        by=by,
        held=wanted - taken,
        night=not players and runs_on and t + taken > end,
    )
    c.steps.append(s)
    return s


def _next_at(c: SceneClock, t: int, minute: int, days: int = 0) -> int:
    """The first clock minute after ``t`` at ``minute`` of the day, on a game day at least ``days`` after ``t``'s."""
    target_day = day(c, t) + days
    at = (t // DAY) * DAY + minute
    while at <= t or day(c, at) < target_day:
        at += DAY
    return at


def time_of(game: GameState, text: str, *, past: bool = False) -> int | None:
    """The clock minute ``text`` names: a time from now ('in twenty minutes', 'nine minutes left'), or a time of
    day ('dawn', 'the next morning', '6 p.m.', 'Friday at 6:20'): its next coming, on the day it names; a day alone
    ('Sunday', a day of the card's calendar) is that day's morning, where the clock knows the day. With ``past`` (a
    time set in the story), a time of day that names no day may be today's, gone by less than ``SHOWN_FOR`` ago ('the
    fan-sign began at two', said at twenty past)."""
    c = of(game)
    t = now(c)
    if (mins := T.countdown(text)) is not None:
        return t + mins
    if (r := T.read_time(text)) is None:
        if (mins := T.duration(text)) is not None:
            return t + mins
        if not _places_a_day(game, c, text):
            return None
        r = T.read_time(f"{text}, morning")
    if r is None:
        return None
    days = 0
    if (calendar := cal.active(game)) is not None and (
        named := cal.named_day(calendar, text)
    ) is not None:
        days = max(0, named - (c.first_day + day(c, t))) if named >= 0 else 0
    elif r.weekday >= 0 and c.weekday >= 0:
        days = (r.weekday - (c.weekday + day(c, t))) % 7
    if r.next_day and days == 0:
        return _next_morning(t, r.minute)
    at = _next_at(c, t, r.minute, days)
    if past and days == 0 and r.weekday < 0 and 0 < t - (at - DAY) <= SHOWN_FOR:
        return at - DAY
    return at


def _count(word: str) -> int:
    """A day's count in digits, in words or as an ordinal ('9', 'nine', 'ninth')."""
    w = word.lower()
    return int(w) if w.isdigit() else _DAY_COUNTS[w]


def _named_day(c: SceneClock, text: str) -> int | None:
    """TASK-090: the game day (0 for the opening's) ``text`` names by its number or by days from today, else None."""
    if (m := _GAME_DAY.search(text)) is not None:
        return _count(m["n"]) - 1
    if (m := _DAYS_ON.search(text)) is not None:
        return day(c) + _count(m["n"] or m["m"])
    if (m := _ORDINAL_DAY.search(text)) is not None:
        return _count(m["n"]) - 1
    return None


def set_time_of(game: GameState, text: str) -> int | None:
    """TASK-090: the clock minute of a time set in the story (``time_of`` with ``past``), or None where the clock
    cannot place it: a time tied to an event or a part of the day alone ('tonight, after the fan-sign'), or a time
    of day on a day the clock does not know ('the twenty-fifth, by five'). A day named by its number or by days from
    today ('07:30, day 3', 'the morning of the sixth day from today') places its time of day on that day, never on
    today's (SOLSTICE-086's close 4: three times set days ahead were put on today)."""
    c = of(game)
    if cal.active(game) is None and (d := _named_day(c, text)) is not None:
        r = T.read_time(text)
        today = day(c)
        if (
            r is not None and r.minute < DAWN
        ):  # '02:00, day 2': the night after day 1, the clock's day to dawn
            d -= 1
        if r is None or d < today:
            return None
        t = now(c)
        if (
            d == today
        ):  # today's, ahead or gone by: the one on today (from its first minute) nearest now
            starts, _ = _days(c)
            first = starts[today - 1] if 0 < today <= len(starts) else c.start
            on = [
                x
                for k in (-1, 0, 1)
                if (x := (t // DAY + k) * DAY + r.minute) >= first and day(c, x) == today
            ]
            return min(on, key=lambda x: abs(x - t)) if on else time_of(game, text, past=True)
        return _next_at(c, t, r.minute, d - today)
    if _UNPLACED_DAY.search(text):
        return None
    return time_of(game, text, past=True)


def until_of(game: GameState, text: str, setting: Sequence[TimeSet] = ()) -> tuple[int | None, str]:
    """TASK-108: the clock minute a skip goes to (``elapsed`` until, its label in ``text``), and what was read of the
    label beyond its time of day ('' when nothing). The label is read whole, in this order: a time from now; a game
    day named by its number or by days from today, as ``set_time_of`` places it (today's time just gone by is now,
    not tomorrow's); a span of days or weeks with a time of day ('9 a.m. three weeks later'), at that time on the day
    the span reaches; a time set in the story that the label names by its words ('the night before release'), open
    on the clock or set in the same answer (``setting``), on its day or the day before or after (the day before or
    after one is read before a span: TASK-110); else ``time_of``.
    A label whose day the clock cannot place (a date, a weekday it does not know, a numbered day gone by) goes to
    its time of day, and is said to be unread, so the step's log shows it (EXP-122.F3: SOLSTICE's release, 35 days
    out, never came; each skip to it moved the clock to the next 8 a.m.)."""
    c = of(game)
    t = now(c)
    if T.countdown(text) is not None:
        return time_of(game, text), ""
    r = T.read_time(text)
    if cal.active(game) is None and (d := _named_day(c, text)) is not None:
        at = set_time_of(game, text if r is not None else f"{text}, morning")
        if at is not None:
            return max(at, t), f"day {d + 1}"
        return time_of(game, text), "its day unread: gone by"
    # the day before or after a time set is read before a span beside it (TASK-110's fork 45c: 'the night before
    # release, five weeks from now' went by the span to the release's own night, a day late and past the release)
    if (
        _BEFORE_AFTER.search(text)
        and (found := _to_time_set(game, c, text, r, setting)) is not None
    ):
        return found
    if r is not None and (span := _span_on(text)) is not None:
        return _next_at(c, t, r.minute, day(c, t + span) - day(c, t)), T.span_words(span)
    if (found := _to_time_set(game, c, text, r, setting)) is not None:
        return found
    at = time_of(game, text)
    if at is not None and (
        _UNPLACED_DAY.search(text)
        or (T.weekday(text) >= 0 and not _places_a_day(game, c, text))
        or (
            _BEFORE_AFTER.search(text) and _what_words(text)
        )  # TASK-108 rung 3: an event with no time set
    ):
        return at, "its day unread"
    return at, ""


def _span_on(text: str) -> int | None:
    """TASK-108: the minutes of a span of a day or more that a skip's label goes on by ('three weeks later')."""
    for m in _SPAN_ON.finditer(text):
        if (span := T.duration(m["a"] or m["b"])) is not None and span >= DAY:
            return span
    return None


def _stem(word: str) -> str:
    w = word.lower().removesuffix("'s").strip("'-")
    return w[:-1] if len(w) > 4 and w.endswith("s") and not w.endswith("ss") else w  # noqa: PLR2004 - 'news', 'class'


def _what_words(text: str) -> set[str]:
    """The words of ``text`` that say what, not when (four letters or more)."""
    return {s for w in _WORD.findall(text.lower()) if (s := _stem(w)) not in _WHEN_WORDS}


def _to_time_set(
    game: GameState, c: SceneClock, text: str, r: T.Reading | None, setting: Sequence[TimeSet]
) -> tuple[int, str] | None:
    """TASK-108: a skip to a time set in the story that the label names by its words ('the night before release',
    'RELEASE, a Sunday five weeks out'): the label's time of day on that time's day, or on the day before or after
    it; with no time of day, the time set itself (or that day's morning). Only a time ahead on the clock is taken;
    of several, the one sharing the most words, then the soonest."""
    words = _what_words(text)
    if not words:
        return None
    t = now(c)
    times = [(a.id, a.what, a.at) for a in open_appointments(c) if not a.words and a.at > t]
    # set in the same answer: placed on the clock as it is before the step
    times += [
        ("", ts.what, at)
        for ts in setting
        if (at := set_time_of(game, ts.at)) is not None and at > t
    ]
    scored = [(len(words & _what_words(what)), at, aid, what) for aid, what, at in times]
    best = max((s for s in scored if s[0]), key=lambda s: (s[0], -s[1]), default=None)
    if best is None:
        return None
    _, at, aid, what = best
    m = _BEFORE_AFTER.search(text)
    rel = 0 if m is None else (-1 if m["rel"].lower() == "before" else 1)
    name = f"[{aid}]" if aid else f"'{what}'"
    how = f"{name}, the day {m['rel'].lower()}" if m else name
    if r is None and rel == 0:
        return at, how
    minute = (r or T.read_time(f"{text}, morning") or T.Reading(9 * HOUR, Precision.PART)).minute
    target = day(c, at) + rel
    return _next_at(c, t, minute, max(0, target - day(c, t))), how


def _places_a_day(game: GameState, c: SceneClock, text: str) -> bool:
    """``text`` names a day the clock can place: a day of the card's calendar, or a weekday when the clock knows
    today's."""
    if (calendar := cal.active(game)) is not None and (
        named := cal.named_day(calendar, text)
    ) is not None:
        return named >= 0
    return T.weekday(text) >= 0 and c.weekday >= 0


def players_skip(game: GameState, action: PlayerAction | None) -> bool:
    """The player chose to let the time pass (waits, rests, sleeps) or asked to skip ahead: the only ways a step of
    hours is taken and the day turns (TASK-034.5 for every card)."""
    return action is not None and cal.players_skip(game, action)


def journey(action: PlayerAction | None, moved: bool) -> bool:  # noqa: FBT001 - the turn's move
    """The player makes a journey of their own this turn: a step of hours may be the way's (never past the night)."""
    return moved and player_moves_on(action)


def turn_step(
    game: GameState, res: Adjudication, action: PlayerAction | None, *, moved: bool
) -> tuple[int, str, str, bool]:
    """(minutes, the step as labelled, by whom, the player's skip) for this turn: the adjudicator's label, the
    default of the player's input when it gives none. A wait the player chose is as long as they asked ("let a few
    minutes pass", "wait for dawn": EXP-080), so it has no hours by default."""
    su = res.scene_update
    skip = players_skip(game, action)
    own = skip or journey(action, moved)
    if "elapsed" not in su.model_fields_set:
        kind = action.materiality if action is not None else Materiality.MINOR
        if action is not None and action.lets_time_pass:
            return WAIT_MINUTES, "default (the player waits)", "player", skip
        return DEFAULT_MINUTES[kind], f"default ({kind})", "default", skip
    e = su.elapsed
    if e in PLAYERS and not own:
        return (
            STEP_MINUTES[LARGEST_OWN],
            f"{e}, held to {LARGEST_OWN}: not the player's choice",
            "adjudicator",
            False,
        )
    if e == Elapsed.UNTIL:
        c = of(game)
        at, read = until_of(game, su.until, res.times_set)
        if at is None:
            return (
                STEP_MINUTES[Elapsed.HOURS],
                f"until '{su.until}' (unread: hours)",
                "player",
                skip,
            )
        label_step = f"until '{su.until}'" + (f" ({read})" if read else "")
        return at - now(c), label_step, "player" if skip else "adjudicator", skip
    return STEP_MINUTES[e], str(e), "player" if (e in PLAYERS and skip) else "adjudicator", skip


def commit(
    game: GameState, res: Adjudication, action: PlayerAction | None, *, moved: bool
) -> tuple[ClockStep, int, list[str]]:
    """The turn's step on the clock, its appointments, and the label: (the step, the days it turned, what changed)."""
    c = of(game)
    before = day(c)
    minutes, label_step, by, skip = turn_step(game, res, action, moved=moved)
    # on the player's skip the times the answer sets are placed on the clock as it stands before the skip, as its own
    # until reads them (TASK-110's smoke: 'RELEASE, five weeks from now', set with the skip to the night before it,
    # was put five weeks after the skip's landing); on any other turn after the beat's step ('nine minutes left' is
    # said at its end)
    setting = [n for ts in res.times_set if (n := _set(game, c, ts))] if skip else []
    s = advance(game, minutes, step=label_step, by=by, players=skip)
    if not skip:
        setting = [n for ts in res.times_set if (n := _set(game, c, ts))]
    notes = [
        f"clock +{s.minutes} min ({s.step})"
        + (f", {s.held} min held: {_held_by(game, skip)}" if s.held else "")
    ]
    notes += _done(game, c, res.times_done)
    notes += setting
    notes += _passed(game, c)
    if text := _show(game, c):
        notes.append(f"time → {text}")
    return s, day(c) - before, notes


def _held_by(game: GameState, players: bool) -> str:  # noqa: FBT001 - the player's skip
    """Which rule of ``advance`` held a step back (TASK-108: a skip past ``LONGEST`` had been logged as the day's)."""
    if not players:
        return "the day turns only by the player"
    if cal.active(game) is not None:
        return "the calendar turns one day at most"
    return f"a skip goes {T.span_words(LONGEST)} at most"


def new_scene(game: GameState) -> None:
    """A scene begins now (its time is counted from here in the planners' view)."""
    c = of(game)
    c.scene_start = now(c)


def open_chapter(game: GameState, time_skip: str, time: str) -> list[str]:
    """A new chapter's step (TASK-042.2): to the time its opening scene names (``time``; on a card with a calendar on
    the day ``card_calendar.open_day`` chose), after the days ``time_skip`` names; a skip of hours with no time of day
    takes its length. Taking the chapter's end is the player's choice, so the day may turn."""
    c = of(game)
    t = now(c)
    skip_text = (time_skip or "").strip()
    days = 0
    worded = False  # the one day is only named in words ('the next morning', 'overnight')
    if cal.active(game) is not None:
        days = max(0, game.calendar_day - (c.first_day + day(c, t)))
    elif skip_text.lower() not in {"", "none", "no", "0"}:
        length = T.duration(skip_text) or 0
        days = length // DAY
        if days == 0 and _NAMES_A_DAY.search(skip_text):
            days, worded = 1, True
    reading = T.read_time(time)
    if reading is not None:
        if worded or (days == 0 and reading.next_day):
            at = _next_morning(t, reading.minute)  # TASK-046.2
        else:
            at = _next_at(c, t, reading.minute, max(days, 1 if reading.next_day else 0))
        if days == 0 and not reading.next_day and at - t > DAY - SHOWN_FOR:
            # the time named has just gone by ('nine in the morning', said at five past nine) and no day is skipped:
            # it is that time now, not tomorrow's (EXP-084: a chapter that took up 'a few minutes on' jumped a day)
            at = t + min(T.duration(skip_text) or 0, STEP_MINUTES[Elapsed.A_WHILE])
    else:
        length = T.duration(skip_text) or 0
        at = t + max(length, days * DAY)
    if cal.active(game) is not None and c.first_day + day(c, at) > game.calendar_day:
        # the calendar keeps today (its events are still due): the time it names is past on that day, and the clock
        # never goes back, so the chapter takes up where the last one left the time
        at = min(t + STEP_MINUTES[Elapsed.A_WHILE], hold(c, t))
    s = advance(
        game, at - t, step=f"chapter: '{skip_text or 'none'}', '{time}'", by="chapter", players=True
    )
    c.scene_start = now(c)
    notes = [f"clock +{s.minutes} min (the new chapter)"]
    if text := _show(game, c):
        notes.append(f"time → {text}")
    else:
        game.scene.time = c.shown
    return notes


# --- appointments (TASK-042.4) -----------------------------------------------------------------------------------


def _appoint(game: GameState, c: SceneClock, what: str, at: int, words: str = "") -> str:
    a = Appointment(
        id=f"a{len(c.appointments) + 1}", what=what.strip(), at=at, words=words, set_turn=game.turn
    )
    c.appointments.append(a)
    return f"time set: [{a.id}] {a.what}, {when_of(game, c, a)}"


def _set(game: GameState, c: SceneClock, ts: TimeSet) -> str:
    """A time set in the story, on the clock; one the clock cannot place is kept in the story's words (TASK-090: no
    clock time is given to a time the story did not state)."""
    what, said = ts.what.strip(), ts.at.strip()
    if not what or not said:
        return f"time set not taken: '{ts.what}' at '{ts.at}'" if what else ""
    at = set_time_of(game, said)
    words = "" if at is not None else said
    same = next((a for a in open_appointments(c) if a.what.lower() == what.lower()), None)
    if same is not None:
        if same.words == words and (words or same.at == at):
            return ""
        same.at, same.words = (now(c) if at is None else at), words
        return f"time moved: [{same.id}] {same.what}, {when_of(game, c, same)}"
    return _appoint(game, c, what, now(c) if at is None else at, words)


def _done(game: GameState, c: SceneClock, ids: list[str]) -> list[str]:
    done = []
    for raw in ids:
        aid = raw.strip().strip("[]").lower()
        a = next((a for a in c.appointments if a.id == aid and a.done_turn < 0), None)
        if a is not None:
            a.done_turn = game.turn
            done.append(f"time done: [{a.id}] {a.what}")
    return done


def _passed(game: GameState, c: SceneClock) -> list[str]:
    t = now(c)
    passed = []
    for a in open_appointments(c):
        if a.words:  # TASK-090: never due by the clock; it stands until ended, or for so long
            if game.turn - a.set_turn >= WORDS_TURNS or day(c, t) - day(c, a.at) >= WORDS_DAYS:
                a.done_turn = game.turn
                passed.append(f"time passed: [{a.id}] {a.what}")
            continue
        if a.at <= t and a.due_turn < 0:
            a.due_turn = game.turn
        if t - a.at > SHOWN_FOR or (a.due_turn >= 0 and game.turn - a.due_turn >= PAST_DUE_TURNS):
            a.done_turn = game.turn
            passed.append(f"time passed: [{a.id}] {a.what}")
    return passed


def open_appointments(c: SceneClock) -> list[Appointment]:
    return [a for a in c.appointments if a.done_turn < 0]


def shown_times(c: SceneClock) -> tuple[list[Appointment], list[Appointment]]:
    """TASK-065.1: (the times the planners see in full, in the order they were set; the rest, soonest first). The
    past-due ones and then the nearest ahead, ``TIMES_SHOWN`` in all; and the newest ``WORDS_SHOWN`` of the times in
    words (TASK-090), the older ones last in the rest."""
    t = now(c)
    times = open_appointments(c)
    placed = [a for a in times if not a.words]
    worded = [a for a in times if a.words]
    past = [a for a in placed if a.at <= t][-TIMES_SHOWN:]
    ahead = sorted((a for a in placed if a.at > t), key=lambda a: a.at)
    keep = {a.id for a in [*past, *ahead[: TIMES_SHOWN - len(past)], *worded[-WORDS_SHOWN:]]}
    rest = [a for a in ahead if a.id not in keep] + [a for a in worded if a.id not in keep]
    return [a for a in times if a.id in keep], rest


def when_of(game: GameState, c: SceneClock, a: Appointment) -> str:
    """When an appointment is: on the clock (``when``), or in the story's words with the time it was set
    ('tonight, after the fan-sign (no clock time; set at 15:52, 2 hours ago)')."""
    if not a.words:
        return when(game, c, a.at)
    return f"{a.words} (no clock time; set {when(game, c, a.at)})"


def when(game: GameState, c: SceneClock, at: int) -> str:
    """'at 2:00 PM, in 35 minutes'; 'at 2:00 PM, 20 minutes ago'; 'Friday, 6:20 a.m., in 2 days'."""
    t = now(c)
    if c.precision == Precision.HOUR:
        time = T.hour_words(at)
    else:  # the planners see the minute where the label shows only the part of the day
        time = T.digits(at, c.style if c.precision == Precision.MINUTE else "24")
    if (d := day(c, at)) != day(c, t):
        time = f"{day_name(game, c, d) or f'day {d + 1}'}, {time}"
    if at == t:
        return f"at {time}: now"
    return f"at {time}, " + (
        f"in {T.span_words(at - t)}" if at > t else f"{T.span_words(t - at)} ago"
    )


# --- what the planners see ---------------------------------------------------------------------------------------


def planner_lines(game: GameState, viewer: str | None = None) -> str:
    """The clock for the planners (no viewer): the day and the minute, the time since the scene began, the end of the
    night, and the times set. A character (a viewer) sees only the label (``label``)."""
    if viewer is not None or game.clock is None:
        return ""
    c = game.clock
    t = now(c)
    line = (
        f"The clock: day {day(c) + 1}, {T.digits(t, '24')}{' (approximate)' if c.approximate else ''}; "
        f"{T.span_words(t - c.scene_start)} since this scene began"
    )
    if night_ending(c):
        line += (
            ". The night is at its end: the day turns only when the player sleeps, rests or waits it out, so press "
            "toward an end of the day they can take"
        )
    times, rest = shown_times(c)
    if times:
        line += "\nTIMES SET (on the clock; ids for times_done):\n" + "\n".join(
            f"- [{a.id}] {a.what}: {when_of(game, c, a)}" for a in times
        )
        if later := [a for a in rest if not a.words]:  # TASK-065.1
            line += f"\n- …{len(later)} more times set later: " + ", ".join(
                f"[{a.id}]" for a in later
            )
        if older := [a for a in rest if a.words]:  # TASK-090
            line += f"\n- …{len(older)} older times set in words: " + ", ".join(
                f"[{a.id}]" for a in older
            )
    else:
        line += "\nTIMES SET: none"
    return line


# --- the adjudicator's checks ------------------------------------------------------------------------------------


def problems(game: GameState, res: Adjudication, action: PlayerAction | None) -> list[str]:
    """What the adjudicator's answer does with the time against the rules: a step of hours that is not the
    player's, an until that names no time or goes past the day the player may turn to, a skip's until a day or more
    short of the span the player asked for or on the day before or after an event with no time (TASK-109), an id in
    times_done that is none."""
    su = res.scene_update
    out = []
    given = "elapsed" in su.model_fields_set
    skip = players_skip(game, action)
    moved = bool(su.place_id.strip() or su.location.strip())
    if given and su.elapsed in PLAYERS and not (skip or journey(action, moved)):
        out.append(
            f"scene_update.elapsed is {su.elapsed}, but the player has not chosen to wait, rest or sleep, asked to "
            "skip ahead, or set out on a journey: hours pass only by their choice. Give the time this beat's "
            f"business takes ({', '.join(e for e in STEP_MINUTES if e not in PLAYERS)})"
        )
    if given and su.elapsed == Elapsed.HOURS and (skip or journey(action, moved)):
        out += _short_night(game, res)
    if given and su.elapsed == Elapsed.UNTIL and (skip or journey(action, moved)):
        at, read = until_of(game, su.until, res.times_set) if su.until.strip() else (None, "")
        if at is None:
            out.append(
                f"scene_update.elapsed is until, but until ('{su.until}') names no time: give the time the player "
                "waits for ('dawn', 'the next morning', '6 p.m.'), or elapsed hours"
            )
        elif (
            skip and cal.active(game) is None and (short := _short_of_asked(game, res, action, at))
        ):
            out.append(short)
        elif skip and cal.active(game) is None and (past := _past_unasked(game, res, action, at)):
            out.append(past)
        elif (
            read == "its day unread"
            and (rel := _BEFORE_AFTER.search(su.until))
            and _what_words(su.until)
        ):
            out.append(
                f"scene_update.until '{su.until}' lands on the {rel[0].lower()} an event the clock has no time for, "
                "so the skip goes only to its time of day: if the story has said when that event is, set it in "
                "times_set as the story states it ('five weeks from now, Sunday') and keep until; if it never said, "
                "make no time up and give the day in until as the span the player asked for ('three weeks later, "
                "10 p.m.')"
            )
        elif skip and (calendar := cal.active(game)) is not None:
            c = of(game)
            today = c.first_day + day(c)
            reached = c.first_day + day(c, at)
            if reached > today + 1 or reached >= len(calendar.days):
                last = reached >= len(calendar.days)
                out.append(
                    f"scene_update.until '{su.until}' goes "
                    + (
                        f"past {calendar.days[today].name}, the calendar's last day"
                        if last and today + 1 >= len(calendar.days)
                        else f"to {calendar.days[min(reached, len(calendar.days) - 1)].name}"
                    )
                    + f", but today is {cal.day_label(calendar, today)}: the day turns by one at most, and only when "
                    "the player lets the time pass"
                    + (f" (the card: {' '.join(calendar.rules)})" if calendar.rules else "")
                    + ". Give a time on "
                    + (
                        calendar.days[today + 1].name
                        if today + 1 < len(calendar.days)
                        else calendar.days[today].name
                    )
                )
    # TASK-090: a time set that names no clock time ('tonight, after the fan-sign') is not asked again: asked, the
    # model gave one the story never set (SOLSTICE-088's 5:52) or dropped the arrangement; it is kept in its words
    known = {a.id for a in open_appointments(of(game))}
    out += [
        f"times_done lists {raw}, which is no entry of TIMES SET: leave it out"
        for raw in res.times_done
        if raw.strip().strip("[]").lower() not in known
    ]
    return out


def _asked_to(c: SceneClock, request: str) -> tuple[int, str, str] | None:
    """TASK-109: where a player's request to skip ahead (their out-of-character words) reaches, when it names a span
    of a day or more ('skip three weeks ahead', 'skip two days') or a game day by its number ('skip to day 40'): (the
    clock minute, what was asked, an until that would say it); None when it names neither (a time today, an event, a
    date: the clock cannot tell how far those are)."""
    t = now(c)
    if (span := T.duration(request)) is not None and span >= DAY:
        words = T.span_words(span)
        return t + span, words, f"{words} later, 9 a.m."
    if (d := _named_day(c, request)) is not None and d > day(c):
        return _next_at(c, t, DAWN, d - day(c)), f"to day {d + 1}", f"8 a.m., day {d + 1}"
    return None


def _short_of_asked(
    game: GameState, res: Adjudication, action: PlayerAction | None, at: int
) -> str | None:
    """TASK-109: the skip's until lands a day or more short of where the player asked to skip to (TASK-108's fork
    34b: 'skip three weeks ahead', until '12:00', 110 minutes, the noon of a deadline of Bae's), unless until names
    the time set it stops at, due before then (The Orison T60, 'skip two days', stopped at the Magpie's fuel
    deadline): the skip passes a time the player need not meet, and the beat shows its result."""
    request = action.ooc_note.strip() if action is not None else ""
    c = of(game)
    if not request or (asked := _asked_to(c, request)) is None:
        return None
    goal, words, example = asked
    if at > goal - DAY:
        return None
    t = now(c)
    label = _what_words(res.scene_update.until)
    due = [(a.what, a.at) for a in open_appointments(c) if not a.words and t < a.at <= goal]
    due += [
        (ts.what, x)
        for ts in res.times_set
        if (x := set_time_of(game, ts.at)) is not None and t < x <= goal
    ]
    if any(abs(at - x) <= SHOWN_FOR and label & _what_words(what) for what, x in due):
        return None
    return (
        f"the player asked to skip {words} ('{request}'), but scene_update.until '{res.scene_update.until}' lands "
        f"{T.span_words(at - t)} on: give the day the skip lands on in until ('{example}'). A time set before then "
        "that the player need not meet has happened by then: show its result in the beat. Only if the player must "
        "meet it, land the skip at it and name it in until ('12:00, the landlord's deadline')"
    )


def _past_unasked(
    game: GameState, res: Adjudication, action: PlayerAction | None, at: int
) -> str | None:
    """TASK-113: a skip to a place or a moment (the player's words name no time) whose until lands a day or more on,
    at a time set that the player's words do not name: by its time (within ``SHOWN_FOR``) or by the words until shares
    with it. EXP-123's SOLSTICE T70: 'skip to arriving at the Haeundae care home', until '9:16 a.m., day thirteen',
    Dr. Lim's recheck three days off marked done, and the care home the chapter was about passed over. Also one at
    no time set, when until names nothing the player asked for (rung 1: 'skip to Haeundae', across the city, landed
    at '9 a.m. the next morning')."""
    request = action.ooc_note.strip() if action is not None else ""
    if not request or T.names_time(request) or at - now(of(game)) < DAY:
        return None
    t = now(of(game))
    asked = _what_words(request)
    label = _what_words(res.scene_update.until)
    before = [(a.what, a.at) for a in open_appointments(of(game)) if not a.words and t < a.at]
    # a time the answer sets and lands on names no arrangement of the story's: rung 1's SOLSTICE T97 set 'Haeundae
    # care home visit' at '9 a.m. the next morning' and landed there, a day past a short drive
    now_set = [
        (ts.what, x)
        for ts in res.times_set
        if (x := set_time_of(game, ts.at)) is not None and t < x
    ]

    def lands_at(what: str, x: int) -> bool:
        return abs(at - x) <= SHOWN_FOR or bool(label & _what_words(what))

    if any(lands_at(w, x) and asked & _what_words(w) for w, x in before):
        return None  # at a time set before that the player's words name ('skip to the recheck')
    hit = next(
        (w for w, x in [*before, *now_set] if lands_at(w, x) and not asked & _what_words(w)), None
    )
    if hit is None:
        if label & asked:
            return None  # until names where it lands: the way takes that long ('the Magpie docks, the second morning')
        # TASK-113's rung 1: SOLSTICE T97, 'skip to Haeundae' from a clinic across the city, '9 a.m. the next morning'
        return (
            f"the player asked to skip to a place or a moment ('{request}') and named no time, but scene_update.until "
            f"'{res.scene_update.until}' lands {T.span_words(at - t)} on and names nothing they asked for: land the "
            "skip where they asked, after the time the way or the wait takes. Only if the way itself takes a day or "
            "more, keep it and name in until where it lands ('the harbour at Kell, the second morning')"
        )
    return (
        f"the player asked to skip to a place or a moment ('{request}') and named no time, but scene_update.until "
        f"'{res.scene_update.until}' lands {T.span_words(at - t)} on, at a time set they did not name ('{hit}'): land "
        "the skip where they asked, after the time the way or the wait takes. A time set is where the skip lands only "
        "if the player's words name it; one not yet due stays ahead"
    )


def _beat_texts(res: Adjudication) -> list[str]:
    """What the answer says happens in the beat: the place's air, the events, the moments and the summaries."""
    return [
        res.scene_update.atmosphere,
        *(ev.description for ev in res.accepted_events),
        *(m.does for m in res.beat_sheet.moments),
        res.scene_summary,
        res.turn_summary,
    ]


def _short_night(game: GameState, res: Adjudication) -> list[str]:
    """TASK-054: a step of hours (three) whose beat goes on the next morning, when three hours from now is not the
    morning: the night the player sleeps is lost (a sleep at 22:32 put the next morning's beat at 1:32)."""
    t = now(of(game))
    lands = t + STEP_MINUTES[Elapsed.HOURS]
    if DAWN <= lands % DAY < MORNING_ENDS:
        return []
    found = next((m for text in _beat_texts(res) if (m := _NEXT_DAY_BEAT.search(text))), None)
    if found is None:
        return []
    span = f"from {T.digits(t, '24')} to {T.digits(lands, '24')}"
    problem = (
        f"scene_update.elapsed is hours, three hours ({span}), but the beat goes on the next day "
        f"('{found.group(0)}'): give elapsed until, with the time the beat goes on at in until ('the next "
        "morning', '8 a.m. the next morning')"
    )
    return [problem]


def fix(game: GameState, res: Adjudication) -> list[str]:
    """After the retries: drop the times set that give no time at all and the ids that are none (the steps' rules
    are held in ``advance`` and ``turn_step``; a time the clock cannot place is kept in its words, TASK-090)."""
    fixed = []
    kept = [ts for ts in res.times_set if not ts.what.strip() or ts.at.strip()]
    if len(kept) != len(res.times_set):
        fixed.append(f"times_set: dropped {len(res.times_set) - len(kept)} that give no time")
        res.times_set = kept
    known = {a.id for a in open_appointments(of(game))}
    ids = [i for i in res.times_done if i.strip().strip("[]").lower() in known]
    if len(ids) != len(res.times_done):
        fixed.append("times_done: dropped ids that are none")
        res.times_done = ids
    return fixed
