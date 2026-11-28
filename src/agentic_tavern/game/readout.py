"""TASK-051: what the engine reads from a staged game's world, for the side panel: the clock now, the times set, the
gauges with their thresholds and floors, the calendar's events, and the planners' sections they come from.

The world alone does not show these: the clock's day is a fold over its steps with the dawn rule, a gauge's value a
fold over its log. Every value here comes from the engine's own functions, so the panel shows what the planners
are told. Reading changes nothing in the game."""

from typing import TYPE_CHECKING, Literal

from agentic_tavern.models import BaseModel, GaugeThreshold

from . import card_calendar as cal
from . import gauges as G
from . import places as P
from . import scene_clock as SC
from . import time_labels as T

if TYPE_CHECKING:
    from .state import GameState


class ClockReadout(BaseModel):
    minute: int  # the clock's minute, since midnight of the day the game opened on
    day: int  # the game's day, from 0 (the opening's)
    day_name: str = (
        ""  # the calendar's day, the weekday, or 'the next day'; '' on the first day without one
    )
    time: str  # the time of day in digits, 24-hour ('14:05')
    label: str  # the time as the scene shows it, at the game's precision
    scene_minutes: int  # since the present scene began
    night_ending: bool  # between the night's end and dawn: only the player turns the day


class AppointmentReadout(BaseModel):
    id: str
    what: str
    when: str  # as the planners are told it: 'at 14:00, in 35 minutes'
    done_turn: int = -1  # the turn it was kept, called off or passed (-1: still ahead or running)


class GaugeReadout(BaseModel):
    id: str
    value: int | None  # None: no value yet
    shown: str  # the value with its unit, as the status line writes it ('62%')
    in_force: GaugeThreshold | None = None  # the threshold that holds at the value
    at_floor: bool = False
    floor_open: bool = False  # at the floor, and what it means not played yet (TASK-045)
    place_id: str = ""  # the place it measures, when its description names one
    away: str = ""  # where the people are when it is not inside that place ('' there, or not known)


class CalendarEventReadout(BaseModel):
    id: str  # 'd2e1'
    day: int  # an index into the calendar's days
    part: str = ""
    text: str
    state: Literal["played", "due", "later"]
    played_turn: int = -1


class CalendarReadout(BaseModel):
    today: int
    today_label: str  # 'Tuesday (day 2 of 6)'
    events: list[CalendarEventReadout] = []


class Briefing(BaseModel):
    """One section of the planners' prompts, as the director and the adjudicator are given it now."""

    key: Literal["clock", "place", "layout", "gauges", "calendar"]
    text: str


class Readout(BaseModel):
    clock: ClockReadout | None = None  # None: a game with no clock (a chat game)
    appointments: list[AppointmentReadout] = []
    gauges: list[GaugeReadout] = []
    calendar: CalendarReadout | None = None
    briefing: list[Briefing] = []  # only the sections that are not empty


def _clock(game: GameState) -> tuple[ClockReadout | None, list[AppointmentReadout]]:
    c = game.clock
    if c is None:
        return None, []
    t = SC.now(c)
    d = SC.day(c, t)
    clock = ClockReadout(
        minute=t,
        day=d,
        day_name=SC.day_name(game, c, d),
        time=T.digits(t, "24"),
        label=SC.render(game, c, t),
        scene_minutes=t - c.scene_start,
        night_ending=SC.night_ending(c),
    )
    times = [
        AppointmentReadout(id=a.id, what=a.what, when=SC.when(game, c, a.at), done_turn=a.done_turn)
        for a in c.appointments
    ]
    return clock, times


def _gauges(game: GameState) -> list[GaugeReadout]:
    out = []
    for d in G.defs(game):
        v = G.value(game, d.id)
        home = G.measured_place(game, d)
        out.append(
            GaugeReadout(
                id=d.id,
                value=v,
                shown=G.shown(d, v),
                in_force=G.in_force(d, v),
                at_floor=G.at_floor(d, v),
                floor_open=G.floor_open(game, d),
                place_id=home.id if home is not None else "",
                away=G.away(game, d),
            )
        )
    return out


def _calendar(game: GameState) -> CalendarReadout | None:
    c = cal.active(game)
    if c is None:
        return None
    due = {eid for eid, _, _ in cal.due(game)}
    events = [
        CalendarEventReadout(
            id=eid,
            day=day,
            part=ev.part,
            text=ev.text,
            state="played" if eid in game.calendar_played else "due" if eid in due else "later",
            played_turn=game.calendar_played.get(eid, -1),
        )
        for eid, day, ev in cal.events(c)
    ]
    today = min(game.calendar_day, len(c.days) - 1)
    return CalendarReadout(today=today, today_label=cal.day_label(c, today), events=events)


def _place(game: GameState) -> str:
    lines = [P.planner_place(game)]
    if left := P.left_here(game):
        lines.append("Left here: " + ", ".join(left))
    if away := P.elsewhere(game):
        lines.append("Elsewhere: " + "; ".join(away))
    return "\n".join(line for line in lines if line)


def of(game: GameState) -> Readout:
    """The readout of a staged game; empty for a chat game, which keeps none of this state."""
    if game.chat is not None:
        return Readout()
    clock, times = _clock(game)
    sections: list[tuple[Literal["clock", "place", "layout", "gauges", "calendar"], str]] = [
        ("clock", SC.planner_lines(game)),
        ("place", _place(game)),
        ("layout", P.layout_section(game)),
        ("gauges", G.planner_section(game, director=True)),
        ("calendar", cal.turn_section(game)),
    ]
    return Readout(
        clock=clock,
        appointments=times,
        gauges=_gauges(game),
        calendar=_calendar(game),
        briefing=[Briefing(key=k, text=text) for k, text in sections if text],
    )
