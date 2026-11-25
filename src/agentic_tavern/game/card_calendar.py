"""TASK-034: the card's calendar as engine state. A card that sets out its story day by day (Leo Marrin: six days,
each with its own events, and "never skip a day, and never reveal a later day's events early") is played that way:
the game knows which day it is, each day's events are due on that day, a later day's are kept out, and the day turns
only by the player, one day at a time.

The calendar is extracted at ingestion (``ingest``), kept in the game (``GameWorld.calendar``, ``calendar_day``,
``calendar_played``), shown to the director, the adjudicator and the planners that plan an arc (never to the writer
or the actors), and held in code: a milestone of a later day is never set active or reached before its day, the
finale does not stage a climax before its day, and a time that names another day than today's is refused unless the
player let the night pass. On a card without a calendar nothing here applies and no prompt changes.

Every function takes the game (or the calendar) and returns quietly when the game has no calendar."""

import re
from typing import TYPE_CHECKING

from agentic_tavern.models import CalendarEvent, CardCalendar

from .clock import NEXT_DAY, WEEKDAY, day_part, earlier_part
from .enums import MilestoneStatus, OOCRequest

if TYPE_CHECKING:
    from collections.abc import Sequence

    from agentic_tavern.models import Milestone

    from .llm_schemas import MilestoneUpdate, PlayerAction
    from .state import GameState

MOVED = (
    MilestoneStatus.ACTIVE,
    MilestoneStatus.REACHED,
)  # what a milestone may not become before its day
_SPACE = re.compile(r"\s+")


def active(game: GameState) -> CardCalendar | None:
    """The game's calendar, when it has one with days."""
    return game.calendar if game.calendar is not None and game.calendar.days else None


def event_id(day: int, n: int) -> str:
    """An event's id: its day and its place in the day, both from 1 ('d2e1': the second day's first event)."""
    return f"d{day + 1}e{n + 1}"


def events(cal: CardCalendar) -> list[tuple[str, int, CalendarEvent]]:
    """(id, day index, event) for every event of the calendar, in order."""
    return [
        (event_id(d, n), d, ev) for d, day in enumerate(cal.days) for n, ev in enumerate(day.events)
    ]


def day_label(cal: CardCalendar, day: int) -> str:
    """'Tuesday (day 2 of 6)'."""
    return f"{cal.days[day].name} (day {day + 1} of {len(cal.days)})"


def due(game: GameState) -> list[tuple[str, int, CalendarEvent]]:
    """The events of today and the days before that have not been played: today's, and what is still due from an
    earlier day (they stay due when the player ends a day before them, since later days build on them)."""
    cal = active(game)
    if cal is None:
        return []
    return [
        e for e in events(cal) if e[1] <= game.calendar_day and e[0] not in game.calendar_played
    ]


def later(game: GameState) -> list[tuple[str, int, CalendarEvent]]:
    """The events of the days after today."""
    cal = active(game)
    return [e for e in events(cal) if e[1] > game.calendar_day] if cal is not None else []


def not_yet(game: GameState, m: Milestone) -> bool:
    """``m`` belongs to a day after today: it cannot be set active, pressed or reached yet."""
    return active(game) is not None and m.day > game.calendar_day + 1


def players_skip(game: GameState, action: PlayerAction | None) -> bool:
    """The player chose to let time pass, or asked (out of character) to skip ahead, this turn or just before: the
    only ways a day turns."""
    return action is None or (
        action.lets_time_pass
        or action.ooc_request == OOCRequest.SKIP_TIME
        or bool(game.pending_ooc)
    )


# --- the day a time names ----------------------------------------------------------------------------------------


def named_day(cal: CardCalendar, text: str) -> int | None:
    """The calendar day ``text`` names by its name (an index), -1 when it names a weekday the calendar does not
    have, None when it names no day."""
    for i, day in enumerate(cal.days):
        if day.name.strip() and re.search(
            rf"\b{re.escape(day.name.strip())}\b", text, re.IGNORECASE
        ):
            return i
    return -1 if WEEKDAY.search(text) else None


def day_of(game: GameState, new: str, now: str | None = None) -> int:
    """The day a new scene time names, read against today and the time it is now (``now``; default the scene's):
    a day by name, the next one by its words ('the next morning', 'tomorrow', 'as you wake') or by an earlier part of
    the day (night, then morning), else today. -1 for a day the calendar does not have."""
    cal = active(game)
    if cal is None:
        return 0
    now = game.scene.time if now is None else now
    named = named_day(cal, new)
    if named is not None:
        return named
    if (NEXT_DAY.search(new) and not NEXT_DAY.search(now)) or earlier_part(now, new):
        return game.calendar_day + 1
    return game.calendar_day


def with_day(cal: CardCalendar, day: int, time: str) -> str:
    """``time`` naming its day: 'late evening' on Monday is 'Monday, late evening'; a time that names one is kept."""
    time = time.strip()
    if not time or named_day(cal, time) is not None:
        return time
    return f"{cal.days[day].name}, {time}"


def time_problems(game: GameState, new: str, action: PlayerAction | None) -> list[str]:
    """A new scene time that leaves today: allowed only by one day, to the next, and only when the player lets the
    time pass (``players_skip``); never past the calendar's last day, never to a day it does not have."""
    cal = active(game)
    new = new.strip()
    if cal is None or not new or new == game.scene.time:
        return []
    day, today = day_of(game, new), game.calendar_day
    if day == today:
        return []
    rule = f" (the card: {' '.join(cal.rules)})" if cal.rules else ""
    if day == today + 1 and day < len(cal.days):
        if players_skip(game, action):
            return []
        return [
            (
                f"scene_update.time '{new}' turns the day to {cal.days[day].name}, but the player has not chosen "
                "to wait, rest or sleep, or asked to skip ahead: only they turn the day. Give a time still on "
                f"{cal.days[today].name}, or leave it unchanged"
            )
        ]
    if day == today + 1:
        return [
            (
                f"scene_update.time '{new}' goes past {cal.days[today].name}, the calendar's last day: give a "
                f"time still on {cal.days[today].name}, or leave it unchanged"
            )
        ]
    where = "a day the calendar does not have" if day < 0 else cal.days[day].name
    allowed = (
        f"on {cal.days[today].name}, or on {cal.days[today + 1].name} now that the player lets the time pass"
        if players_skip(game, action) and today + 1 < len(cal.days)
        else f"still on {cal.days[today].name}"
    )
    return [
        (
            f"scene_update.time '{new}' names {where}, but today is {day_label(cal, today)}: the day turns by one "
            f"at most, and only when the player lets the time pass{rule}. Give a time {allowed}"
        )
    ]


def fix_time(game: GameState, new: str, action: PlayerAction | None) -> tuple[str, list[str]]:
    """``new`` (an answer's new scene time) with what ``time_problems`` refuses dropped (the time stays as it was),
    and the day named in what is kept; returns (the time, what was fixed)."""
    cal = active(game)
    if cal is None or not new.strip() or new.strip() == game.scene.time:
        return new, []
    if time_problems(game, new, action):
        return "", [
            f"kept the time on {cal.days[game.calendar_day].name} (the answer gave '{new.strip()}')"
        ]
    day = day_of(game, new)
    named = with_day(cal, day, new)
    return named, [f"named the day in the time: '{named}'"] if named != new.strip() else []


def turn_day(game: GameState, before: str) -> str:
    """After the scene's time changed from ``before``: today becomes the day it names, when that is the next one
    (the adjudicator's check and ``fix_time`` have held it to today or, on the player's skip, the next). Returns what
    changed ("" for nothing)."""
    cal = active(game)
    if cal is None:
        return ""
    day = day_of(game, game.scene.time, before)
    game.scene.time = with_day(
        cal, max(game.calendar_day, min(day, len(cal.days) - 1)), game.scene.time
    )
    if day != game.calendar_day + 1 or day >= len(cal.days):
        return ""
    # the player's skip passes over the rest of the day: an event of it marked on this same turn was skipped, not
    # played (EXP-067 Result 9: the adjudicator marks what the night passes over), so it stays due
    for eid, _, _ in events(cal):
        if game.calendar_played.get(eid) == game.turn:
            del game.calendar_played[eid]
    left = [eid for eid, _, _ in due(game)]
    game.calendar_day = day
    return f"the day turns: {day_label(cal, day)}" + (
        f"; still due from before: {', '.join(left)}" if left else ""
    )


def start(game: GameState, cal: CardCalendar | None) -> None:
    """A new game's calendar (the ingested one; None or no days: none) and its first day: the one the opening scene's
    time names, else the calendar's first, named in the scene's time."""
    game.calendar = cal.model_copy(deep=True) if cal is not None and cal.days else None
    game.calendar_day, game.calendar_played = 0, {}
    if game.calendar is None:
        return
    named = named_day(game.calendar, game.scene.time)
    game.calendar_day = named if named is not None and named >= 0 else 0
    game.scene.time = (
        with_day(game.calendar, game.calendar_day, game.scene.time)
        or game.calendar.days[game.calendar_day].name
    )


def opening_day(game: GameState) -> int:
    """The day the next chapter opens on: the next day when today's events (and those still due) have all been
    played and the calendar goes on, else today. A chapter's end is not the player's skip, so it never leaves an
    event behind."""
    cal = active(game)
    if cal is None:
        return 0
    if not due(game) and game.calendar_day + 1 < len(cal.days):
        return game.calendar_day + 1
    return game.calendar_day


def open_day(game: GameState) -> str:
    """Open a new chapter on ``opening_day``, its day named in the scene's time (a time that names another day keeps
    only its part of the day). Returns what changed ("" for nothing)."""
    cal = active(game)
    if cal is None:
        return ""
    day = opening_day(game)
    time = game.scene.time.strip()
    if named_day(cal, time) not in (day, None):
        time = " ".join(p for p in (cal.days[day].name, day_part(time)) if p)
    game.scene.time = with_day(cal, day, time) or cal.days[day].name
    if day == game.calendar_day:
        return ""
    game.calendar_day = day
    return f"the chapter opens on {day_label(cal, day)}"


# --- milestones and the events played ----------------------------------------------------------------------------


def later_updates(game: GameState, updates: Sequence[MilestoneUpdate]) -> list[MilestoneUpdate]:
    """The updates that would set a milestone of a later day active or reached."""
    if active(game) is None:
        return []
    by_id = {m.id: m for m in game.arc.milestones}
    return [
        u
        for u in updates
        if u.status in MOVED and (m := by_id.get(u.milestone_id)) is not None and not_yet(game, m)
    ]


def update_problems(game: GameState, updates: Sequence[MilestoneUpdate]) -> list[str]:
    cal = active(game)
    if cal is None:
        return []
    by_id = {m.id: m for m in game.arc.milestones}
    return [
        f"milestone_updates sets {u.milestone_id} {u.status}, but it belongs to "
        f"{cal.days[min(by_id[u.milestone_id].day, len(cal.days)) - 1].name} and today is "
        f"{cal.days[game.calendar_day].name}: a later day's milestone does not become active or reached before its "
        "day. Leave it pending"
        for u in later_updates(game, updates)
    ]


def fix_updates(game: GameState, updates: list[MilestoneUpdate]) -> list[str]:
    """Drop the updates ``later_updates`` finds (in place); returns what was dropped."""
    dropped = later_updates(game, updates)
    for u in dropped:
        updates.remove(u)
    return [f"kept {u.milestone_id} pending: not before its day" for u in dropped]


def beat_problems(game: GameState, milestone_id: str) -> list[str]:
    """The chosen beat moves toward a milestone of a later day."""
    cal = active(game)
    m = next((m for m in game.arc.milestones if m.id == milestone_id), None) if cal else None
    if cal is None or m is None or not not_yet(game, m):
        return []
    return [
        (
            f"the chosen beat moves toward {m.id} ('{m.title}'), which belongs to "
            f"{cal.days[min(m.day, len(cal.days)) - 1].name}; today is {cal.days[game.calendar_day].name}. A later "
            "day's events are not staged, revealed or pressed before their day: choose a beat on today's events "
            "(THE CARD'S CALENDAR) or on what the player is doing"
        )
    ]


def played_problems(game: GameState, ids: Sequence[str]) -> list[str]:
    """Events the answer says it played that belong to a later day."""
    cal = active(game)
    if cal is None:
        return []
    days = {eid: d for eid, d, _ in later(game)}
    return [
        f"calendar_played lists {eid}, an event of {cal.days[days[eid]].name}; today is "
        f"{cal.days[game.calendar_day].name}. A later day's event is never played or revealed before its day: take it "
        "out of this beat and of calendar_played"
        for eid in dict.fromkeys(i.strip() for i in ids)
        if eid in days
    ]


def fix_played(game: GameState, ids: list[str]) -> list[str]:
    """Keep only the ids of events that are due (in place); returns what was dropped."""
    if active(game) is None:
        return []
    due_ids = {eid for eid, _, _ in due(game)}
    dropped = [i for i in ids if i.strip() not in due_ids]
    ids[:] = [i.strip() for i in ids if i.strip() in due_ids]
    return [f"calendar_played: dropped {', '.join(dropped)} (not due today)"] if dropped else []


def mark_played(game: GameState, ids: Sequence[str]) -> list[str]:
    """Record the due events this turn played; returns their ids."""
    due_ids = {eid for eid, _, _ in due(game)}
    marked = [i for i in dict.fromkeys(i.strip() for i in ids) if i in due_ids]
    for eid in marked:
        game.calendar_played[eid] = game.turn
    return marked


def waits_for_day(game: GameState, climax: Milestone | None) -> bool:
    """The chapter's climax belongs to a later day: the finale waits for it (no catch-up, and no climax before its
    day), whatever the turn budget says."""
    return climax is not None and not_yet(game, climax)


def due_milestones(game: GameState, milestones: Sequence[Milestone]) -> list[Milestone]:
    """``milestones`` without those of a later day: what may be pressed today."""
    return [m for m in milestones if not not_yet(game, m)]


def plan_problems(
    cal: CardCalendar | None, today: int, milestones: Sequence[Milestone]
) -> list[str]:
    """A planned arc on a card with a calendar: each milestone dated by a day of the calendar, none before today, and
    the climax (the last) on the last day the chapter covers."""
    if cal is None or not cal.days:
        return []
    n = len(cal.days)
    problems = [
        f"milestone {m.id} ('{m.title}') has no calendar day: set day to the number of the day whose events it plays "
        f"(THE CARD'S CALENDAR, 1 to {n})"
        for m in milestones
        if not 1 <= m.day <= n
    ]
    problems += [
        f"milestone {m.id} ('{m.title}') is dated {cal.days[m.day - 1].name}, a day already past: today is "
        f"{cal.days[today].name} (day {today + 1}); date it today or later"
        for m in milestones
        if 1 <= m.day <= today
    ]
    dated = [m.day for m in milestones if 1 <= m.day <= n]
    if len(milestones) > 1 and 1 <= milestones[-1].day <= n and milestones[-1].day < max(dated):
        problems.append(
            f"the climax ({milestones[-1].id}, the last milestone) is dated day {milestones[-1].day}, before other "
            "milestones of this chapter: the climax is on the last day the chapter covers"
        )
    return problems


def fix_plan(cal: CardCalendar | None, today: int, milestones: Sequence[Milestone]) -> list[str]:
    """Date what ``plan_problems`` still finds after the retry: a milestone with no day or a day past takes today
    (the climax, the last day of the others). Returns what was dated."""
    if cal is None or not cal.days:
        return []
    fixed = []
    for m in milestones:
        if not today + 1 <= m.day <= len(cal.days):
            m.day = today + 1
            fixed.append(m.id)
    if len(milestones) > 1:
        top = milestones[-1]
        last = max(m.day for m in milestones)
        if top.day < last:
            top.day = last
            fixed.append(top.id)
    return [f"dated {', '.join(dict.fromkeys(fixed))} (the calendar)"] if fixed else []


# --- what the planners are shown ----------------------------------------------------------------------------------


def _event_line(
    cal: CardCalendar, eid: str, day: int, ev: CalendarEvent, *, with_day: bool = False
) -> str:
    when = ", ".join(
        p for p in ([cal.days[day].name] if with_day else []) + ([ev.part] if ev.part else []) if p
    )
    return f"- [{eid}]{f' ({when})' if when else ''} {_SPACE.sub(' ', ev.text).strip()}"


def _head(cal: CardCalendar) -> str:
    rules = " ".join(f'"{r.strip()}"' for r in cal.rules if r.strip())
    return "THE CARD'S CALENDAR: the story is played day by day." + (
        f" The card's rules: {rules}" if rules else ""
    )


def _parts(cal: CardCalendar) -> str:
    return f"; each day has: {', '.join(cal.parts)}" if cal.parts else ""


def turn_section(game: GameState, *, adjudicator: bool = False) -> str:
    """The calendar for the director and the adjudicator: today, what is due, what is played, and what may not come
    before its day ("" on a card without a calendar)."""
    cal = active(game)
    if cal is None:
        return ""
    today = game.calendar_day
    pending = due(game)
    earlier = [e for e in pending if e[1] < today]
    todays = [e for e in pending if e[1] == today]
    lines = [_head(cal), f"TODAY: {day_label(cal, today)}{_parts(cal)}."]
    if earlier:
        lines.append(
            "STILL DUE FROM AN EARLIER DAY (the player ended that day before them; play them first):"
        )
        lines += [_event_line(cal, *e, with_day=True) for e in earlier]
    if todays:
        lines.append(
            "DUE TODAY (play each on this day, adapted to what the player has done so far, through what they are "
            "doing; never by moving them):"
        )
        lines += [_event_line(cal, *e) for e in todays]
    played = [eid for eid, _, _ in events(cal) if eid in game.calendar_played]
    if played:
        lines.append(f"PLAYED: {', '.join(played)}")
    if not pending:
        lines.append(
            "THE CALENDAR'S LAST DAY: its events have all been played."
            if today + 1 >= len(cal.days)
            else "TODAY'S EVENTS HAVE ALL BEEN PLAYED: steer toward an end of the day the player can take (night "
            f"falls, someone sends them home or sets a time for tomorrow), without ending it for them. "
            f"{cal.days[today + 1].name} begins when they wait, sleep or ask to skip ahead."
        )
    upcoming = later(game)
    if upcoming:
        lines.append(
            "NOT BEFORE THEIR DAY: never stage, reveal, hint at or press any of these before its day, and no milestone "
            "of a later day becomes active or reached before it:"
        )
        for d in range(today + 1, len(cal.days)):
            texts = [_event_line(cal, eid, day, ev)[2:] for eid, day, ev in upcoming if day == d]
            if texts:
                lines.append(f"- {cal.days[d].name} (day {d + 1}): " + " ".join(texts))
    if today + 1 < len(cal.days):
        lines.append(
            "The day turns only when the player waits, rests, sleeps or asks to skip ahead, and then by one day, to "
            f"{cal.days[today + 1].name}; never further."
        )
    if adjudicator:
        lines.append(
            "In calendar_played, list the ids of the due events this beat plays out on the page (what happens in "
            "it, or what someone says or does in it). An event the beat passes over, in time skipped or off the "
            "page, is not played: leave it out, and it stays due. Name the day in scene_update.time when you give one ('{cal.days[today].name}, late "
            "morning')."
        )
    return "\n".join(lines)


def plan_section(cal: CardCalendar | None, today: int, played: Sequence[str] = ()) -> str:
    """The calendar for a planner that plans an arc (the ingestion's director, the arc planner, and an arc revision):
    every day with its events, today, and how milestones are dated ("" on a card without a calendar)."""
    if cal is None or not cal.days:
        return ""
    lines = [_head(cal), f"TODAY: {day_label(cal, today)}{_parts(cal)}."]
    for d, day in enumerate(cal.days):
        state = "past" if d < today else "today" if d == today else "later"
        lines.append(f"{day.name} (day {d + 1}, {state}):")
        lines += [
            _event_line(cal, event_id(d, n), d, ev)
            + (" (played)" if event_id(d, n) in played else "")
            for n, ev in enumerate(day.events)
        ]
    nxt = (
        f" and, if the chapter reaches it, {cal.days[today + 1].name}'s"
        if today + 1 < len(cal.days)
        else ""
    )
    lines.append(
        f"Plan this chapter from the events still due (not played) up to today, today's{nxt}: each milestone plays "
        "one or more of them and carries the number of its day (day), none before today, and the climax is on the "
        "last day the chapter covers. Later days' events stay out of this chapter: out of its milestones, surprises, "
        "threads and scene, and out of what anyone knows or says before their day. The day turns only when the "
        "player lets the time pass, by one day."
    )
    return "\n".join(lines)


def milestone_day(game: GameState, m: Milestone) -> str:
    """A milestone's day for the planners' milestone lists ('2 (Tuesday)', with 'not before its day' for a later
    one); "" without a calendar or a day."""
    cal = active(game)
    if cal is None or not 1 <= m.day <= len(cal.days):
        return ""
    return f"{m.day} ({cal.days[m.day - 1].name})" + (
        ", not before its day" if not_yet(game, m) else ""
    )


# --- extraction at ingestion --------------------------------------------------------------------------------------


def _norm(text: str) -> str:
    return _SPACE.sub(" ", re.sub(r"[\"'“”‘’`*_]", "", text)).strip().casefold()  # noqa: RUF001 - quotes to drop


def extraction_problems(cal: CardCalendar, card_text: str) -> list[str]:
    """An extracted calendar: every event and rule word for word from the card (quotes, emphasis and spacing aside),
    every day with its name and at least one event."""
    text = _norm(card_text)
    problems = [
        f"day {i + 1} has no name or no events: give the day's name as the card writes it and its events"
        for i, day in enumerate(cal.days)
        if not day.name.strip() or not day.events
    ]
    problems += [
        f"event {eid} is not word for word from the card: copy the card's own sentences ('{ev.text[:80]}')"
        for eid, _, ev in events(cal)
        if _norm(ev.text) not in text
    ]
    problems += [
        f"the rule '{r[:80]}' is not word for word from the card: copy the card's own sentence"
        for r in cal.rules
        if _norm(r) not in text
    ]
    return problems


def clean(cal: CardCalendar, card_text: str) -> CardCalendar:
    """The extracted calendar with what ``extraction_problems`` still finds after the retry left out: events and rules
    not in the card, days left with no events. A calendar of one day is none (a story set on one day is not played
    day by day)."""
    text = _norm(card_text)
    days = []
    for day in cal.days:
        kept = [ev for ev in day.events if ev.text.strip() and _norm(ev.text) in text]
        if day.name.strip() and kept:
            days.append(day.model_copy(update={"events": kept}))
    if len(days) < 2:  # noqa: PLR2004 - a calendar has at least two days
        return CardCalendar()
    rules = [r for r in cal.rules if r.strip() and _norm(r) in text]
    return CardCalendar(days=days, parts=[p for p in cal.parts if p.strip()], rules=rules)
