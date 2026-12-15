"""TASK-042: a time of day read from a label, and a label rendered from a time.

The engine holds the scene's time as minutes (``scene_clock``); the label the story shows is rendered from them at the
precision the game opened with. ``read_time`` takes the labels models and cards write ("Tuesday morning, a little past
ten", "9:40 p.m.", "roughly 14:26, Magpie standard clock", "The small hours of a wet autumn night, 1889") to a minute
of the day; a count ("T+0:22", "ten minutes left") is never a time of day: ``countdown`` reads those."""

import re

from .clock import NEXT_DAY

DAY = 24 * 60
HOUR = 60
NOON = 12
_PM_HOURS = (
    6  # with no words for the half of the day, 1 to 6 are the afternoon's and 7 to 11 the morning's
)


class Precision:
    """How precisely the game's label gives the time: a clock time in digits, an hour in words, a part of the day,
    or no time at all (the label the game opened with is kept, with the time since)."""

    MINUTE = "minute"
    HOUR = "hour"
    PART = "part"
    NONE = "none"


_UNITS = [
    "zero",
    "one",
    "two",
    "three",
    "four",
    "five",
    "six",
    "seven",
    "eight",
    "nine",
    "ten",
    "eleven",
    "twelve",
    "thirteen",
    "fourteen",
    "fifteen",
    "sixteen",
    "seventeen",
    "eighteen",
    "nineteen",
]
_WORD_NUMBERS = {w: n for n, w in enumerate(_UNITS)}
_TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50}
_NUMBER = (
    r"(?:\d{1,3}|(?:twenty|thirty|forty|fifty)(?:[- ](?:one|two|three|four|five|six|seven|eight|nine))?|"
    + "|".join(_UNITS[1:])
    + r"|a few|a couple of|an|a)"
)
_HOUR_WORDS = r"(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|noon|midnight)"


def number(text: str) -> int | None:
    """'42', 'forty-two', 'nine', 'a', 'a few' as a number; None if it is none."""
    t = re.sub(r"[\s-]+", " ", text.strip().lower())
    if t.isdigit():
        return int(t)
    special = {"a": 1, "an": 1, "a few": 3, "a couple of": 2}
    if t in special:
        return special[t]
    tens, _, unit = t.partition(" ")
    if tens in _TENS and (not unit or unit in _WORD_NUMBERS):
        return _TENS[tens] + _WORD_NUMBERS.get(unit, 0)
    return _WORD_NUMBERS.get(t)


# a clock time in digits: "14:41", "09:20", "4:32 PM", "9:40 p.m.", "7 p.m."; never a count ("T+0:22", "0:07 left")
_DIGITS_12 = re.compile(r"(?<![+\d:.])\b(\d{1,2})(?::(\d{2}))?\s*([ap])\.?\s?m\b\.?", re.IGNORECASE)
_DIGITS_24 = re.compile(
    r"(?<![+\d:.])\b(\d{1,2}):(\d{2})\b(?!\s*(?:left|remaining|elapsed|to go|minutes?)\b)",
    re.IGNORECASE,
)
# an hour in words, with how near it the time is: "a little past ten", "near eleven", "quarter to six", "twenty to
# six", "well past two", "an hour or so short of midnight", "ten o'clock", "ten sharp", "ten a.m.", "two in the
# afternoon"
_NEAR = re.compile(
    r"\b(?:(?P<mins>"
    + _NUMBER
    + r"|quarter|half)[\s-]+(?:minutes?\s+)?(?P<rel>past|after|to|before)\s+"
    r"|(?P<qual>a\s+little\s+(?:past|after|before)|just\s+(?:past|after|before|gone)|well\s+(?:past|after)|"
    r"an\s+hour(?:\s+or\s+so)?\s+(?:short\s+of|before)|nearly|near|toward|towards|almost|around|about|close\s+to|"
    r"going\s+on|close\s+on|gone|past|after|before|by|at|till|until)\s+)?"
    r"(?P<hour>" + _HOUR_WORDS + r")(?P<oclock>\s+o'?clock)?"
    r"(?:\s+(?P<tail>(?:twenty|thirty|forty|fifty)(?:-five)?|fifteen|ten|five))?\b"
    r"(?P<mark>\s+(?:sharp\b|[ap]\.?m\b\.?|in\s+the\s+(?:morning|afternoon|evening)\b|at\s+night\b))?"
    r"(?!\s+(?:minutes?|mins?|hours?|seconds?|of them|of us|men|people)\b)",
    re.IGNORECASE,
)
_QUALIFIER_MINUTES = {
    "a little past": 10,
    "a little after": 10,
    "just past": 3,
    "just after": 3,
    "just gone": 3,
    "gone": 5,
    "well past": 30,
    "well after": 30,
    "past": 10,
    "after": 10,
    "a little before": -10,
    "just before": -3,
    "before": -10,
    "nearly": -5,
    "near": -5,
    "almost": -5,
    "toward": -15,
    "towards": -15,
    "close to": -5,
    "close on": -5,
    "going on": -10,
}
# a part of the day in words, as a minute (about the middle of what the words name); the first that matches is
# taken, so the qualified forms come before the plain ones
_PART_MINUTES = (
    (r"\bsmall hours\b", 2 * HOUR),
    (r"\b(?:deep|dead) of (?:the )?night\b|\bdeep night\b", 1 * HOUR),
    (r"\b(?:pre-?dawn|before dawn|before first light)\b", 4 * HOUR + 30),
    (r"\b(?:dawn|daybreak|sunrise|first light|cock-?crow)\b", 5 * HOUR + 30),
    (r"\bearly (?:in the )?morning\b|\bmorning,? early\b", 7 * HOUR),
    (r"\b(?:late|mid-?) ?morning\b|\bmorning,? late\b", 10 * HOUR + 30),
    (r"\b(?:noon|midday)\b", 12 * HOUR),
    (r"\bearly (?:in the )?afternoon\b", 13 * HOUR + 30),
    (r"\bmid-?afternoon\b", 15 * HOUR),
    (r"\blate (?:in the )?afternoon\b", 16 * HOUR + 30),
    (r"\bearly (?:in the )?evening\b", 18 * HOUR),
    (r"\b(?:dusk|sunset|twilight|nightfall|full dark|near(?:ly)? (?:full )?dark)\b", 19 * HOUR),
    (r"\blate (?:in the )?evening\b|\bevening,? late\b", 21 * HOUR + 30),
    (r"\b(?:late|later) (?:at )?night\b|\bnight,? late(?:r)?\b|\bwell into the night\b", 23 * HOUR),
    (r"\bmidnight\b", 0),
    (r"\bmorning\b", 9 * HOUR),
    (r"\bafternoon\b", 14 * HOUR + 30),
    (r"\bevening\b", 19 * HOUR + 30),
    (r"\bnight\b", 22 * HOUR + 45),
)
_PARTS = tuple((re.compile(p, re.IGNORECASE), m) for p, m in _PART_MINUTES)
_AM_WORDS = re.compile(
    r"\b(?:morning|dawn|first light|daybreak|a\.?m\b|small hours)", re.IGNORECASE
)
_PM_WORDS = re.compile(r"\b(?:afternoon|evening|dusk|p\.?m\b|tonight)", re.IGNORECASE)
_NIGHT_WORDS = re.compile(r"\bnight\b", re.IGNORECASE)
WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
_MONTHS = "January|February|March|April|May|June|July|August|September|October|November|December"
_ERA = re.compile(rf"\b(?:(?:{_MONTHS})\s+)?(?:1[0-9]{{3}}|20[0-9]{{2}})\b")


class Reading:
    """A time of day read from a label: its minute (0 to 1439), how precisely the label gave it, how a clock time
    in digits is written (``style``), and what else the label says that a rendered one keeps."""

    def __init__(
        self,
        minute: int,
        precision: str,
        *,
        style: str = "",
        weekday: int = -1,
        next_day: bool = False,
        era: str = "",
    ) -> None:
        self.minute, self.precision, self.style = minute % DAY, precision, style
        self.weekday, self.next_day, self.era = weekday, next_day, era

    def __repr__(self) -> str:
        return f"Reading({self.minute}, {self.precision!r}, style={self.style!r}, weekday={self.weekday})"


def _on_24h(hour: int, text: str) -> int:
    """A 12-hour clock's hour (1 to 12) on the 24-hour clock, by the words around it ('ten in the morning', 'two of a
    wet autumn night', 'eleven' at night)."""
    if hour == NOON:
        return 0 if _NIGHT_WORDS.search(text) and not _PM_WORDS.search(text) else NOON
    hour %= NOON
    if _PM_WORDS.search(text):
        return hour + NOON
    if _AM_WORDS.search(text):
        return hour
    if _NIGHT_WORDS.search(text):
        return hour + NOON if hour > _PM_HOURS else hour  # 'eleven at night'; 'two of the night'
    return hour + NOON if 1 <= hour <= _PM_HOURS else hour


def _style_12(m: re.Match[str]) -> str:
    """How a 12-hour suffix was written: 'p.m.', 'PM', 'pm'."""
    suffix = m.group(0)[len(m[1]) + (len(m[2]) + 1 if m[2] else 0) :].strip()
    dotted = "." in suffix
    upper = suffix[:1].isupper()
    base = "p.m." if dotted else "pm"
    return base.upper() if upper else base


def weekday(text: str) -> int:
    """The weekday ``text`` names (0 = Monday), else -1."""
    lowered = text.lower()
    return next((i for i, d in enumerate(WEEKDAYS) if re.search(rf"\b{d.lower()}\b", lowered)), -1)


def read_time(text: str) -> Reading | None:
    """The time of day ``text`` names, or None when it names none (a duration, a countdown, an event)."""
    if not text or not text.strip():
        return None
    kw = {
        "weekday": weekday(text),
        "next_day": bool(NEXT_DAY.search(text)),
        "era": m[0] if (m := _ERA.search(text)) else "",
    }
    if (m := _DIGITS_12.search(text)) is not None and int(m[1]) <= NOON:
        hour = int(m[1]) % NOON + (NOON if m[3].lower() == "p" else 0)
        return Reading(hour * HOUR + int(m[2] or 0), Precision.MINUTE, style=_style_12(m), **kw)
    if (m := _DIGITS_24.search(text)) is not None and int(m[1]) < 24 and int(m[2]) < HOUR:  # noqa: PLR2004 - a valid clock time
        hour = int(m[1])
        if hour < NOON and _PM_WORDS.search(text):  # '4:41 in the afternoon'
            hour += NOON
        return Reading(
            hour * HOUR + int(m[2]),
            Precision.MINUTE,
            style="024" if m[1].startswith("0") else "24",
            **kw,
        )
    for m in _NEAR.finditer(text):
        word = m["hour"].lower()
        qual = re.sub(r"\s+", " ", (m["qual"] or "").lower())
        if not (m["mins"] or qual or m["oclock"] or m["mark"] or word in {"noon", "midnight"}):
            continue  # a bare number word is no time ('two of them')
        if (
            qual in {"by", "at", "till", "until"}
            and not (m["oclock"] or m["mark"])
            and word not in {"noon", "midnight"}
        ):
            continue  # 'at one', 'by two' are seldom times without o'clock
        hour = {"noon": NOON, "midnight": 0}.get(word)
        if hour is None:
            hour = _on_24h(_WORD_NUMBERS[word], text)
        offset = 0
        if m["tail"] and not m["mins"]:  # 'nine forty'
            offset = number(m["tail"]) or 0
        elif m["mins"]:
            mins = {"quarter": 15, "half": 30}.get(m["mins"].lower()) or number(m["mins"]) or 0
            offset = mins if m["rel"].lower() in {"past", "after"} else -mins
        elif qual.startswith("an hour"):
            offset = -HOUR
        else:
            offset = _QUALIFIER_MINUTES.get(qual, 0)
        return Reading(hour * HOUR + offset, Precision.HOUR, **kw)
    # the part the label names first ("Morning; ... the day already shortening toward dusk" is morning); where two
    # start at the same place, the qualified words before the plain ones
    found = [
        (m.start(), i, minute)
        for i, (words, minute) in enumerate(_PARTS)
        if (m := words.search(text)) is not None
    ]
    return Reading(min(found)[2], Precision.PART, **kw) if found else None


# --- durations: 'in twenty minutes', 'two hours', 'just under nine minutes left' ----------------------------------

_DURATION = re.compile(
    r"\b(?P<n>"
    + _NUMBER
    + r"|half an?|a quarter of an?)(?P<half>\s+and\s+a\s+half)?[- ](?P<unit>minutes?|mins?|hours?|days?|weeks?|nights?)\b",
    re.IGNORECASE,
)
_UNIT_MINUTES = {"min": 1, "hou": HOUR, "day": DAY, "wee": 7 * DAY, "nig": DAY}


def duration(text: str) -> int | None:
    """The minutes a duration names ('twenty minutes', 'two days', 'half an hour', 'a few hours', 'two and a half
    hours'), else None."""
    if (m := _DURATION.search(text or "")) is None:
        return None
    n_text = m["n"].lower()
    n = (
        0.5
        if n_text.startswith("half")
        else 0.25
        if n_text.startswith("a quarter")
        else number(n_text)
    )
    if n is None:
        return None
    if m["half"]:
        n += 0.5
    return round(n * _UNIT_MINUTES[m["unit"].lower()[:3]])


# a countdown's length is a number and its qualifier, never other words before it (TASK-043.4: in 'Late afternoon,
# thirty-eight minutes before …' the words 'afternoon, thirty-eight' were taken as the number, and the recount lost
# 'afternoon,')
_SPAN = (
    r"(?<![\w-])(?:(?:just\s+)?(?:under|over|about|some|roughly)\s+)?(?:"
    + _NUMBER
    + r"|half an?)(?:\s+and\s+a\s+half)?[- ](?:minutes?|hours?)\b"
)
_COUNTDOWN = re.compile(
    rf"\b(?:in|within)\s+(?P<a>{_SPAN})|(?P<b>{_SPAN})\s+(?:left|remaining|to go|off|away|before|until|till)\b",
    re.IGNORECASE,
)


def countdown(text: str) -> int | None:
    """The minutes a label counts down to something ('Doors in eighteen minutes', 'just under nine minutes left',
    'thirty-eight minutes before the fan-sign'), else None."""
    for m in _COUNTDOWN.finditer(text or ""):
        if (mins := duration(m["a"] or m["b"])) is not None:
            return mins
    return None


_QUALIFIER = re.compile(r"(?:just\s+)?(?:under|over|about|some|roughly)\s+", re.IGNORECASE)


def number_words(n: int) -> str:
    """0 to 99 in words: 'seven', 'twenty-one'."""
    if n < len(_UNITS):
        return _UNITS[n]
    tens = {v: k for k, v in _TENS.items()}.get(n // 10 * 10, str(n // 10 * 10))
    return tens + (f"-{_UNITS[n % 10]}" if n % 10 else "")


def recount(text: str, remaining: int) -> str | None:
    """``text`` with its countdown set to ``remaining`` minutes ('roughly thirty-eight minutes before the fan-sign'
    to 'roughly twenty-one minutes before the fan-sign'), its qualifier kept; None when it has no countdown or the
    time has come."""
    if remaining <= 0:
        return None
    for m in _COUNTDOWN.finditer(text or ""):
        group = "a" if m["a"] else "b"
        if duration(m[group]) is None:
            continue
        q = _QUALIFIER.match(m[group])
        qual = q[0] if q else ""
        if remaining < HOUR:
            words = f"{number_words(remaining)} minute{'s' if remaining != 1 else ''}"
        else:
            words = span_words(remaining).removeprefix("about ")
            qual = qual or "about "
        new = f"{qual}{words}"
        if m[group][:1].isupper():
            new = new[:1].upper() + new[1:]
        return f"{text[: m.start(group)]}{new}{text[m.end(group) :]}"
    return None


# --- rendering ---------------------------------------------------------------------------------------------------

# a part of the day by the minute it starts at; the words hold until the next part starts
PART_WORDS = (
    (0, "around midnight"),
    (30, "the small hours"),
    (4 * HOUR, "the small hours, before dawn"),
    (5 * HOUR, "dawn"),
    (6 * HOUR + 30, "early morning"),
    (8 * HOUR + 30, "morning"),
    (10 * HOUR + 30, "late morning"),
    (11 * HOUR + 45, "midday"),
    (12 * HOUR + 45, "early afternoon"),
    (14 * HOUR + 30, "mid-afternoon"),
    (16 * HOUR, "late afternoon"),
    (17 * HOUR + 30, "early evening"),
    (19 * HOUR, "evening"),
    (21 * HOUR, "late evening"),
    (22 * HOUR + 30, "night"),
    (23 * HOUR + 30, "around midnight"),
)
_HOUR_NAMES = ["midnight", *_UNITS[1:12], "noon", *_UNITS[1:12]]
_NIGHT_ENDS, _AFTERNOON_ENDS, _NIGHT_STARTS = 5, 17, 21
_NEARLY, _QUARTER_TO, _HALF_PAST, _PAST, _JUST = 53, 38, 23, 8, 3


def part_words(minute: int) -> str:
    """The part of the day ``minute`` is in, in words ('late morning')."""
    minute %= DAY
    return next(words for start, words in reversed(PART_WORDS) if minute >= start)


def _of_day(hour: int) -> str:
    """How an hour in words says its half of the day: 'in the morning', 'in the afternoon', 'at night'."""
    if hour in {0, NOON}:
        return ""
    if hour < _NIGHT_ENDS or hour >= _NIGHT_STARTS:
        return " at night"
    if hour < NOON:
        return " in the morning"
    return " in the afternoon" if hour < _AFTERNOON_ENDS else " in the evening"


def hour_words(minute: int) -> str:
    """'a little past ten in the morning', 'half past eleven at night', 'nearly noon'."""
    hour, m = divmod(minute % DAY, HOUR)
    nxt = (hour + 1) % 24
    if m >= _NEARLY:
        return f"nearly {_HOUR_NAMES[nxt]}{_of_day(nxt)}"
    if m >= _QUARTER_TO:
        return f"a quarter to {_HOUR_NAMES[nxt]}{_of_day(nxt)}"
    if m >= _HALF_PAST:
        return f"half past {_HOUR_NAMES[hour]}{_of_day(hour)}"
    if m >= _PAST:
        return f"a little past {_HOUR_NAMES[hour]}{_of_day(hour)}"
    if m >= _JUST:
        return f"just after {_HOUR_NAMES[hour]}{_of_day(hour)}"
    if hour in {0, NOON}:
        return _HOUR_NAMES[hour]
    return f"{_HOUR_NAMES[hour]} o'clock{_of_day(hour)}"


def digits(minute: int, style: str) -> str:
    """'14:41' (style '24'), '09:20' ('024'), '4:32 PM' or '9:40 p.m.' (a 12-hour style: 'PM', 'p.m.', 'pm')."""
    hour, m = divmod(minute % DAY, HOUR)
    if style in {"24", "024", ""}:
        return f"{hour:02d}:{m:02d}" if style == "024" else f"{hour}:{m:02d}"
    pm = hour >= NOON
    suffix = ("p.m." if pm else "a.m.") if "." in style else ("pm" if pm else "am")
    return f"{hour % NOON or NOON}:{m:02d} {suffix.upper() if style[:1].isupper() else suffix}"


def render(minute: int, precision: str, style: str = "") -> str:
    """The time of day ``minute`` at a precision (``Precision``; NONE renders as a part of the day)."""
    if precision == Precision.MINUTE:
        return digits(minute, style)
    if precision == Precision.HOUR:
        return hour_words(minute)
    return part_words(minute)


_SPANS = (
    (10, "a few minutes"),
    (23, "a quarter of an hour"),
    (45, "half an hour"),
    (90, "about an hour"),
)


def span_words(minutes: int) -> str:
    """'a few minutes', 'a quarter of an hour', 'half an hour', 'about an hour', 'about three hours', '2 days'."""
    for below, words in _SPANS:
        if minutes < below:
            return words
    if (hours := round(minutes / HOUR)) < 24:  # noqa: PLR2004 - a day
        return f"about {_UNITS[hours] if hours < len(_UNITS) else hours} hours"
    days = round(minutes / DAY)
    return "a day" if days == 1 else f"{days} days"


# --- a skip the player asks for out of character (TASK-110) -------------------------------------------------------

# a word of skipping, and the words after it up to the end of its clause ('end the scene; skip to noon', 'end the
# scene after this, then skip to the release day')
_SKIP_ASK = re.compile(
    r"\b(?:skip(?:ping)?|jump(?:ing)?\s+(?:ahead|forward|to)|fast[- ]?forward(?:ing)?|time[- ]?skip)\b"
    r"(?P<to>[^;.!?()\[\]]*)",
    re.IGNORECASE,
)
# a skip the remark asks not to take ('don't skip ahead', 'no time skip')
_SKIP_DENIED = re.compile(
    r"\b(?:don'?t|do\s+not|no|not|never|without)\s+(?:\w+\s+){0,2}$", re.IGNORECASE
)
# a later time a skip goes to that ``read_time`` and ``duration`` do not read: hours ('several hours', 'when the
# hour runs out'), a day ('the release day', 'the next day', 'day 40', 'tomorrow'), a span of weeks, months or years,
# a date ('the fifteenth', 'March')
_LATER_DAY = re.compile(
    r"\b(?:hours?|days?|weeks?|months?|years?|tomorrow|tonight|weekend)\b"
    r"|\b\d{1,2}(?:st|nd|rd|th)\b"
    r"|\b(?:eleventh|twelfth|thirteenth|fourteenth|fifteenth|sixteenth|seventeenth|eighteenth|nineteenth"
    r"|twentieth|thirtieth)\b"
    rf"|\b(?:{_MONTHS})\b",
    re.IGNORECASE,
)


# TASK-113: a skip that goes somewhere: the words after a plain "skip" name a way on ('to', 'back to', 'ahead',
# 'along', 'past', 'until', 'through', 'across', 'skip ahead: ...') or the way itself ('skip the walk to the marsh
# edge', 'skip the drive'). "skip the small talk" goes nowhere and is a wish about the telling
_SKIP_GOES = re.compile(
    r"^\s*(?:[:\-–—]"  # noqa: RUF001 - the dashes a remark may use
    r"|(?:(?:straight|right|ahead|forward|on|back|down|over|up|out)\s+)?(?:to|till|until|unto)\b"
    r"|(?:ahead|forward|onward|along|past|through|across|back)\b"
    r"|the\s+(?:\w+\s+)?(?:walk|drive|ride|trip|journey|climb|crossing|flight|wait|travel|voyage|march|hike|way)\b)",
    re.IGNORECASE,
)


def names_time(note: str) -> bool:
    """TASK-113: an out-of-character remark names a time anywhere in it: a time the clock's readers take, a span, a
    weekday, or a day, hours, weeks, months or a date ('before the 8pm ward call', 'skip to the release day')."""
    return bool(note) and (
        read_time(note) is not None
        or duration(note) is not None
        or weekday(note) >= 0
        or bool(_LATER_DAY.search(note))
    )


def asks_skip_to(note: str) -> bool:
    """TASK-113: an out-of-character remark asks to skip on to somewhere or some moment, whether or not it names a
    time: 'skip to the loading stone', 'skip back to the inn', 'skip along the trail until we find where it ends',
    'skip ahead to the end of rehearsal', 'skip until I find a house', 'skip the walk to the marsh edge', 'jump to
    the ruling'. Not a skip that goes nowhere ('skip the small talk'), and not one the remark asks not to take."""
    for m in _SKIP_ASK.finditer(note or ""):
        if _SKIP_DENIED.search(note[: m.start()]):
            continue
        if not m[0].lower().startswith("skip") or _SKIP_GOES.match(m["to"]):
            return True
    return False


def asks_skip(note: str) -> bool:
    """TASK-110: an out-of-character remark asks to skip ahead to a later time: a word of skipping ('skip', 'jump
    ahead', 'fast-forward') with a time after it in its clause, one the clock's readers take or a day, a weekday, a
    span or a date ('skip to the night before release', 'skip to noon', 'skip two days', 'skip to the next day'). A skip to a
    place, a person or a moment of the scene ('skip to the count', 'skip back to the inn', 'skip the walk') names no
    time and is none."""
    for m in _SKIP_ASK.finditer(note or ""):
        if _SKIP_DENIED.search(note[: m.start()]):
            continue
        to = m["to"]
        if (
            read_time(to) is not None
            or duration(to) is not None
            or weekday(to) >= 0
            or _LATER_DAY.search(to)
        ):
            return True
    return False
