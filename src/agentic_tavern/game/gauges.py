"""TASK-036: the card's gauges as engine state. A card that keeps numbers in a status line (The Orison:
``[O₂: 00% | Hull: 00% | Location: deck, area]``, "Oxygen falls when MARGUERITE is displeased.") is played with
those numbers held by the engine: each changes only for a cause, by a labelled step, and means something at a
threshold; the engine writes the line on every reply.

- **Declared at ingestion** (``ingest._gauges``, cleaned by ``clean``): each gauge's label, range, what it measures,
  the card's rule word for word as its driver, and thresholds with what each changes; a card extension field
  (``extensions.agentic_tavern.gauges``) is taken first. Started from the chosen opening's own line (``start``).
- **One write path** (``write``), for the adjudicator's steps, the player's edit and the start: it clamps to the
  range and to the turn's cap, logs every change with its cause, and notes a threshold crossed. The value is a fold
  over the log (``value``), so undo, swipes and forks, which restore the state from before a turn, cut it there.
- **The adjudicator labels, the code decides** (``change_problems``, ``fix_changes``, ``apply``): a change names a
  gauge, a direction, a step and the accepted event of this beat that causes it; one with an unknown gauge, no
  cause, or a second change of the same gauge is refused and fed back to the retry, and left out after it.
- **Every view takes a viewer**: the director and the adjudicator see the values, the last changes and the
  thresholds (``planner_section``); an actor the values it can read and the conditions in force
  (``actor_section``); the writer the conditions and the readings, and is told not to write the line
  (``writer_note``, ``writer_rule``). The card's sentences about the line leave its style directives
  (``directives``).
- **The engine writes the line** (``render``): any line of the card's format in the prose is cut, the malformed ones
  included, and one from state is appended.
- **A floor is played** (TASK-045): a gauge at its floor is an obligation until an accepted event plays what the
  floor means (``open_floors``). Until then the director runs at least every ``FLOOR_DIRECTOR_PERIOD`` turns with
  the floor as a required beat, checked (``floor_beat_problems``), and the adjudicator names the event that plays it
  (``floor_played``, logged as a ``played`` entry by ``apply_played``); leaving the floor and coming back opens it
  again. While a gauge stands at its floor the writer and the continuity check are given it as a fact of the scene
  (``writer_note``, ``critic_section``): EXP-086's Orison, T60, the prose that played it was cut as invented.
  When the place registry shows the people are not in the place the gauge measures (``away``: The Orison's O₂ while
  the crew sit in their own tug), each viewer is told whose air the reading is, and the floor waits, not required of
  the director (``required_floors``), until they face it there (EXP-087.F5).

On a card without gauges every function returns quietly, and no prompt changes; nor does one change on a card whose
gauges are above their floors."""

import re
from typing import TYPE_CHECKING

from agentic_tavern.models import CardGauge, CardGauges, GaugeThreshold

from . import entities as E
from .enums import EntityKind, GaugeDirection, GaugeSource, GaugeStep
from .ids import resolve
from .state import Entity, GaugeChange, GaugeDef, Gauges

if TYPE_CHECKING:
    from collections.abc import Sequence

    from .llm_schemas import (
        AcceptedEvent,
        Adjudication,
        DirectorTurn,
        FloorPlayed,
        GaugeChangeRequest,
    )
    from .state import GameState

# the amount of each step, as a share of the gauge's range (O₂, 0-100: 3, 7 and 12 points; SillyTavern's large
# falls on The Orison were 5 to 13 points, EXP-066 as read for this task). The turn's cap is the major step.
STEP_SHARE = {GaugeStep.SMALL: 0.03, GaugeStep.MODERATE: 0.07, GaugeStep.MAJOR: 0.12}
RECENT_CHANGES = 3  # the last changes of a gauge the planners are shown, with their causes
MAX_THRESHOLDS = 3
FLOOR_DIRECTOR_PERIOD = (
    2  # at its floor a gauge's meaning is played: the director runs at least this often
)
MIN_CAUSE_MATCH = 12  # a cause quoted in part must be at least this long to match an accepted event
_PLACE_FIELDS = {"location", "place", "where", "area", "room", "position"}
_TIME_FIELDS = {"time", "date", "clock", "day"}
_SUBSCRIPTS = str.maketrans("₀₁₂₃₄₅₆₇₈₉", "0123456789")
_SPACE = re.compile(r"\s+")
_FALLS = re.compile(
    r"\b(?:falls?|drops?|decreases?|sinks?|goes down|lowers?|dwindles?)\b", re.IGNORECASE
)
_RISES = re.compile(r"\b(?:rises?|climbs?|increases?|grows?|goes up)\b", re.IGNORECASE)
_INDEX = re.compile(r"^\s*(?:accepted_events\s*\[\s*)?(\d+)\s*\]?\s*$")


# --- reading the state ----------------------------------------------------------------------------------------


def active(game: GameState) -> Gauges | None:
    """The game's gauges, when it keeps any that are not removed."""
    g = game.gauges
    return g if g is not None and any(not d.removed for d in g.defs) else None


def defs(game: GameState) -> list[GaugeDef]:
    """The gauges the game keeps, in the card's order (none removed)."""
    return [d for d in game.gauges.defs if not d.removed] if game.gauges is not None else []


def get(game: GameState, gid: str) -> GaugeDef | None:
    key = gid.strip().strip("[]").casefold()
    return next((d for d in defs(game) if d.id == key), None)


def value(game: GameState, gid: str) -> int | None:
    """The gauge's value: the fold over its log (the last absolute value, plus every change after it)."""
    v: int | None = None
    for c in game.gauge_log:
        if c.gauge_id != gid:
            continue
        if c.set_to is not None:
            v = c.set_to
        elif v is not None:
            v += c.delta
    return v


def amount(d: GaugeDef, step: GaugeStep) -> int:
    return max(1, round((d.maximum - d.minimum) * STEP_SHARE[step]))


def _shown(d: GaugeDef, v: int | None) -> str:
    return f"{'?' if v is None else v}{d.unit}"


def floor_value(d: GaugeDef) -> int:
    """The end of its range its driver moves it toward (the minimum for one that falls)."""
    return d.maximum if d.direction == GaugeDirection.UP else d.minimum


def in_force(d: GaugeDef, v: int | None) -> GaugeThreshold | None:
    """The threshold that holds at ``v``: the deepest one reached in the driver's direction (None: none)."""
    if v is None or d.direction is None:
        return None
    if d.direction == GaugeDirection.DOWN:
        held = [t for t in d.thresholds if v <= t.at]
        return min(held, key=lambda t: t.at) if held else None
    held = [t for t in d.thresholds if v >= t.at]
    return max(held, key=lambda t: t.at) if held else None


def at_floor(d: GaugeDef, v: int | None) -> bool:
    return v is not None and d.direction is not None and v == floor_value(d)


def conditions(game: GameState) -> list[tuple[GaugeDef, GaugeThreshold]]:
    """The thresholds in force now, one per gauge at most."""
    found = [(d, in_force(d, value(game, d.id))) for d in defs(game)]
    return [(d, t) for d, t in found if t is not None]


def floors(game: GameState) -> list[tuple[GaugeDef, GaugeThreshold]]:
    """TASK-045: the gauges at their floor now, each with the floor's threshold (what it means)."""
    return [(d, t) for d, t in conditions(game) if at_floor(d, value(game, d.id))]


def floor_open(game: GameState, d: GaugeDef) -> bool:
    """TASK-045: the gauge is at its floor and no accepted event has played what it means since it came there (a
    ``played`` entry after the change that brought it; one that leaves the floor and comes back is open again)."""
    v: int | None = None
    is_open = False
    for c in game.gauge_log:
        if c.gauge_id != d.id:
            continue
        if c.source == GaugeSource.PLAYED:
            is_open = False
            continue
        before = v
        if c.set_to is not None:
            v = c.set_to
        elif v is not None:
            v += c.delta
        if not at_floor(d, v):
            is_open = False
        elif not at_floor(d, before):
            is_open = True
    return is_open and at_floor(d, v)


def open_floors(game: GameState) -> list[tuple[GaugeDef, GaugeThreshold]]:
    """TASK-045: the gauges at their floor whose meaning has not been played yet."""
    return [(d, t) for d, t in floors(game) if floor_open(game, d)]


def required_floors(game: GameState) -> list[tuple[GaugeDef, GaugeThreshold]]:
    """TASK-045: the open floors the director must stage now: those where the people are. A floor of a place they
    are not in waits until they face it there (``away``)."""
    return [(d, t) for d, t in open_floors(game) if not away(game, d)]


def _names(key: str, text: str) -> int:
    """Where in ``text`` (a key) the name ``key`` stands as words, its possessive too ('orisons'); -1 for nowhere."""
    found = [
        m.start()
        for k in (key, key + "s")
        if (m := re.search(rf"(?:^| ){re.escape(k)}(?: |$)", text))
    ]
    return min(found) if found else -1


def measured_place(game: GameState, d: GaugeDef) -> Entity | None:
    """The place a gauge measures: the known place its ``measures`` names first ("the breathable air aboard the
    Orison": the Orison); None when it names none."""
    text = E.key(d.measures)
    if not text:
        return None
    best: tuple[int, int, Entity] | None = None
    for p in E.of_kind(game, EntityKind.PLACE):
        k = E.key(p.name)
        if k and (at := _names(k, text)) >= 0 and (best is None or (at, -len(k)) < best[:2]):
            best = (at, -len(k), p)
    return best[2] if best else None


def _chain(game: GameState, eid: str) -> list[str]:
    """``eid`` and the places it is in, inmost first."""
    out: list[str] = []
    e = E.get(game, eid)
    while e is not None and e.id not in out:
        out.append(e.id)
        e = E.get(game, e.parent_id) if e.parent_id else None
    return out


def _outside(game: GameState, d: GaugeDef, home: Entity) -> set[str]:
    """The places the card's thresholds name that are not the measured place nor in it (The Orison's floor: "crawl
    back to the Magpie")."""
    text = E.key(" ".join(t.direction for t in d.thresholds))
    return {
        p.id
        for p in E.of_kind(game, EntityKind.PLACE)
        if (k := E.key(p.name))
        and k not in E.key(home.name)
        and home.id not in _chain(game, p.id)
        and _names(k, text) >= 0
    }


def away(game: GameState, d: GaugeDef) -> str:
    """TASK-045 (EXP-087.F5): where the people are, when the registry shows it is not inside the place the gauge
    measures (The Orison's O₂ while the crew sit in their own tug); '' when they are there, or when it is not known
    (the prompts are then as before). Known when the scene's place is in another place, or is, is in or by the name
    before its first comma names a place the card's thresholds send the people to (the Magpie; ``The Magpie's cabin,
    clamped to the Orison``)."""
    home = measured_place(game, d)
    here = E.get(game, game.scene.place_id) if game.scene.place_id else None
    if home is None or here is None:
        return ""
    chain = _chain(game, here.id)
    if home.id in chain:
        return ""
    outside = _outside(game, d, home)
    head = E.key(re.split(r",| — | - ", here.name, maxsplit=1)[0])
    if (
        len(chain) > 1
        or outside & set(chain)
        or any(_names(E.key(p.name), head) >= 0 for p in (E.get(game, i) for i in outside) if p)
    ):
        return _location(game)
    return ""


# --- the one write path ---------------------------------------------------------------------------------------


def _alert(game: GameState, d: GaugeDef, before: int | None, after: int | None) -> str:
    """A threshold crossed by this change, for the director (``gauge_alerts``); '' for none."""
    was, now = in_force(d, before), in_force(d, after)
    if was == now:
        return ""
    if now is None:
        assert was is not None  # noqa: S101 - they differ, so one of them is set
        note = f"{d.label} is back to {_shown(d, after)}: '{was.direction}' no longer holds"
    elif at_floor(d, after) and (where := away(game, d)):  # TASK-045: not where the people are
        note = (
            f"{d.label} is at its floor ({_shown(d, after)}){_of(d)}: {now.direction}. The people are in {where}, "
            f"whose air it does not measure: it is played when they face it there"
        )
    elif at_floor(d, after):
        note = (
            f"{d.label} is at its floor ({_shown(d, after)}): {now.direction}. What it means must be played now; "
            "the story cannot go on as before"
        )
    else:
        note = f"{d.label} is at {_shown(d, after)}: {now.direction}"
    game.gauge_alerts.append(note)
    return note


def write(
    game: GameState,
    gid: str,
    *,
    source: GaugeSource,
    set_to: int | None = None,
    delta: int = 0,
    step: GaugeStep | None = None,
    event_id: str = "",
    cause: str = "",
) -> GaugeChange | None:
    """Change a gauge: the only way any value changes. ``set_to``: an absolute value (the start, the player's edit),
    else ``delta`` is added; the adjudicator's change is capped at the major step. The value is clamped to the
    gauge's range, and every clamp is logged (``clamped``). Returns the logged change (None: no such gauge)."""
    d = get(game, gid)
    if d is None:
        return None
    before = value(game, d.id)
    if source == GaugeSource.REMOVED:
        change = GaugeChange(gauge_id=d.id, turn=game.turn, source=source, cause=cause)
        game.gauge_log.append(change)
        d.removed = True
        return change
    if set_to is not None:
        new = min(d.maximum, max(d.minimum, set_to))
        change = GaugeChange(
            gauge_id=d.id,
            turn=game.turn,
            source=source,
            set_to=new,
            cause=cause,
            clamped=new != set_to,
        )
    else:
        cap = amount(d, GaugeStep.MAJOR) if source == GaugeSource.ADJUDICATOR else abs(delta)
        wanted = max(-cap, min(cap, delta))
        base = before if before is not None else d.maximum
        new = min(d.maximum, max(d.minimum, base + wanted))
        change = GaugeChange(
            gauge_id=d.id,
            turn=game.turn,
            source=source,
            delta=new - base,
            step=step,
            event_id=event_id,
            cause=cause,
            clamped=new - base != delta,
        )
    game.gauge_log.append(change)
    _alert(game, d, before, value(game, d.id))
    return change


def edit(game: GameState, gid: str, new: int | None, note: str = "") -> str:
    """The player's edit: set a gauge to ``new`` or (None) remove it. Returns what changed, '' for no such gauge."""
    d = get(game, gid)
    if d is None:
        return ""
    if new is None:
        write(game, d.id, source=GaugeSource.REMOVED, cause=note or "removed by the player")
        return f"{d.label} removed"
    change = write(
        game, d.id, source=GaugeSource.PLAYER, set_to=new, cause=note or "set by the player"
    )
    assert change is not None  # noqa: S101 - the gauge exists
    return f"{d.label} set to {_shown(d, change.set_to)}" + (" (clamped)" if change.clamped else "")


# --- starting a game ------------------------------------------------------------------------------------------


def _norm(text: str) -> str:
    return _SPACE.sub(" ", re.sub(r"[\"'“”‘’`*_]", "", text)).strip().casefold()  # noqa: RUF001 - quotes to drop


def _label_key(label: str) -> str:
    return _norm(label.translate(_SUBSCRIPTS))


def gauge_id(label: str, taken: set[str]) -> str:
    """'O₂' -> 'o2', 'Hull' -> 'hull'; unique among ``taken``."""
    base = re.sub(r"[^a-z0-9]+", "_", label.translate(_SUBSCRIPTS).casefold()).strip("_") or "g"
    gid, n = base, 1
    while gid in taken:
        n += 1
        gid = f"{base}{n}"
    taken.add(gid)
    return gid


def fields(fmt: str) -> list[tuple[str, str]]:
    """The status line's fields as (label, placeholder): '[O₂: 00% | Hull: 00%]' -> [('O₂', '00%'), ...]."""
    inner = fmt.strip().strip("[](){}").strip()
    out = []
    for part in inner.split("|"):
        label, sep, rest = part.partition(":")
        if sep and label.strip():
            out.append((label.strip(), rest.strip()))
    return out


def _labels(gauges: Gauges) -> list[str]:
    """Every label a status line of this card may carry: the format's fields and the gauges'."""
    return list(
        dict.fromkeys([*(lab for lab, _ in fields(gauges.format)), *(d.label for d in gauges.defs)])
    )


def _label_pattern(label: str) -> str:
    """A label as the prose may write it: 'O₂' also as 'O2', any case."""
    out = []
    for ch in label.strip():
        digit = ch.translate(_SUBSCRIPTS)
        if digit != ch:
            out.append(f"[{re.escape(ch)}{digit}]")
        elif ch.isspace():
            out.append(r"\s*")
        else:
            out.append(re.escape(ch))
    return "".join(out)


def _line_pattern(gauges: Gauges) -> re.Pattern[str] | None:
    labels = _labels(gauges)
    if not labels:
        return None
    alt = "|".join(_label_pattern(lab) for lab in sorted(labels, key=len, reverse=True))
    return re.compile(rf"(?<![\w])(?:{alt})\s*\**\s*:", re.IGNORECASE)


def _is_line(pattern: re.Pattern[str], line: str) -> bool:
    """A status line: one that opens with a label (after any bracket or emphasis), or carries two labels."""
    s = line.strip()
    if not s:
        return False
    head = re.sub(r"^[\s>*_`~\[(【]+", "", s)
    found = list(pattern.finditer(s))
    if not found:
        return False
    return pattern.match(head) is not None or len({m.group(0).casefold() for m in found}) >= 2  # noqa: PLR2004


def line_values(gauges: Gauges, text: str) -> dict[str, int]:
    """The values a status line in ``text`` gives each gauge, by gauge id (the last line wins)."""
    pattern = _line_pattern(gauges)
    out: dict[str, int] = {}
    if pattern is None:
        return out
    for line in text.splitlines():
        if not _is_line(pattern, line):
            continue
        for d in gauges.defs:
            if m := re.search(
                rf"(?<![\w]){_label_pattern(d.label)}\s*\**\s*:\s*\**\s*(-?\d+)",
                line,
                re.IGNORECASE,
            ):
                out[d.id] = int(m.group(1))
    return out


def start(game: GameState, card: CardGauges | None) -> None:
    """A new game's gauges (the ingested ones; None or none: none), each started at the chosen opening's own value
    (``card_first_mes``), else at the card's first message's, through the write path."""
    game.gauges, game.gauge_log, game.gauge_alerts = None, [], []
    if card is None or not card.gauges:
        return
    taken: set[str] = set()
    made = [
        GaugeDef(
            id=gauge_id(g.label, taken),
            label=g.label.strip(),
            unit=g.unit.strip(),
            minimum=g.minimum,
            maximum=g.maximum,
            measures=g.measures.strip(),
            driver=g.driver.strip(),
            direction=_direction(g),
            thresholds=list(g.thresholds) if _direction(g) is not None else [],
            perceived_by=resolve(game, g.perceived_by, allow_player=True) if g.perceived_by else [],
        )
        for g in card.gauges
    ]
    game.gauges = Gauges(
        format=card.format.strip(), defs=made, card_sentences=list(card.card_sentences)
    )
    seen = line_values(game.gauges, game.card_first_mes)
    for d, g in zip(made, card.gauges, strict=True):
        opening = d.id in seen
        write(
            game,
            d.id,
            source=GaugeSource.START,
            set_to=seen.get(d.id, g.start),
            cause="the opening's status line" if opening else "the card's first status line",
        )
    game.gauge_alerts = []  # a threshold the opening already holds is in force, not crossed


def _direction(g: CardGauge) -> GaugeDirection | None:
    if not g.driver.strip():
        return None
    word = g.driver_direction.strip().casefold()
    if word in {"down", "up"}:
        return GaugeDirection(word)
    if _FALLS.search(g.driver):
        return GaugeDirection.DOWN
    if _RISES.search(g.driver):
        return GaugeDirection.UP
    return None


# --- extraction at ingestion ----------------------------------------------------------------------------------


def _not_a_gauge(label: str) -> bool:
    return _label_key(label) in _PLACE_FIELDS | _TIME_FIELDS


def extraction_problems(card: CardGauges, card_text: str) -> list[str]:
    """An extracted set of gauges: the format, each driver and each sentence word for word from the card, each
    label in the format, a driver with its direction, and thresholds in range ending at the floor."""
    text = _norm(card_text)
    problems = []
    if card.gauges and card.format.strip() and _norm(card.format) not in text:
        problems.append(
            "the format is not word for word from the card: copy the card's own status line format"
        )
    in_format = {_label_key(lab) for lab, _ in fields(card.format)}
    for i, g in enumerate(card.gauges):
        name = g.label.strip() or f"gauges[{i}]"
        if not g.label.strip():
            problems.append(
                f"gauges[{i}] has no label: give the label as the status line writes it"
            )
        elif _not_a_gauge(g.label):
            problems.append(
                f"'{name}' is a {g.label.strip().lower()}, not a number: leave it out of gauges"
            )
        elif in_format and _label_key(g.label) not in in_format:
            problems.append(
                f"'{name}' is not a field of the format: use the label exactly as the format writes it"
            )
        if g.maximum <= g.minimum:
            problems.append(f"{name}: maximum must be above minimum")
        if g.driver.strip() and _norm(g.driver) not in text:
            problems.append(
                f"{name}: the driver is not word for word from the card: copy the card's own sentence"
            )
        if g.driver.strip() and g.driver_direction.strip().casefold() not in {"down", "up"}:
            problems.append(f"{name}: give driver_direction, down or up")
        if g.driver.strip() and g.maximum > g.minimum:
            floor = g.maximum if g.driver_direction.strip().casefold() == "up" else g.minimum
            if not g.thresholds:
                problems.append(f"{name}: give 2 or 3 thresholds, the last at its floor ({floor})")
            elif all(t.at != floor for t in g.thresholds):
                problems.append(
                    f"{name}: the last threshold must be at its floor ({floor}), with what it means"
                )
            problems += [
                f"{name}: threshold {t.at} is outside its range ({g.minimum} to {g.maximum})"
                for t in g.thresholds
                if not g.minimum <= t.at <= g.maximum
            ]
            problems += [
                f"{name}: threshold {t.at} has no direction line"
                for t in g.thresholds
                if not t.direction.strip()
            ]
    problems += [  # without gauges the sentences are not kept (``clean``), so they need no retry
        f"the sentence '{s[:80]}' is not word for word from the card: copy the card's own sentence"
        for s in (card.card_sentences if card.gauges else [])
        if s.strip() and _norm(s) not in text
    ]
    return problems


def _thresholds(g: CardGauge, direction: GaugeDirection) -> list[GaugeThreshold]:
    """In range, one per value, deepest last, at most ``MAX_THRESHOLDS``, the last at the floor."""
    floor = g.maximum if direction == GaugeDirection.UP else g.minimum
    kept: dict[int, GaugeThreshold] = {}
    for t in g.thresholds:
        if g.minimum <= t.at <= g.maximum and t.direction.strip() and t.at not in kept:
            kept[t.at] = GaugeThreshold(at=t.at, direction=t.direction.strip())
    order = sorted(kept.values(), key=lambda t: t.at, reverse=direction == GaugeDirection.DOWN)
    if order and order[-1].at != floor:  # the deepest one stands for the floor
        order[-1] = GaugeThreshold(at=floor, direction=order[-1].direction)
    return order[-MAX_THRESHOLDS:]


def clean(card: CardGauges, card_text: str) -> CardGauges:
    """The extracted gauges with what ``extraction_problems`` still finds after the retry left out or settled: a
    format, driver or sentence not in the card, a gauge that is a place or a time or not in the format, a range the
    wrong way round; thresholds sorted, in range, the deepest at the floor. No gauges left: none."""
    text = _norm(card_text)
    fmt = card.format.strip() if _norm(card.format) in text else ""
    in_format = {_label_key(lab) for lab, _ in fields(fmt)}
    kept = []
    for g in card.gauges:
        if not g.label.strip() or _not_a_gauge(g.label):
            continue
        if in_format and _label_key(g.label) not in in_format:
            continue
        lo, hi = (g.minimum, g.maximum) if g.maximum > g.minimum else (0, 100)
        driver = g.driver.strip() if g.driver.strip() and _norm(g.driver) in text else ""
        g2 = g.model_copy(
            update={
                "minimum": lo,
                "maximum": hi,
                "start": min(hi, max(lo, g.start)),
                "driver": driver,
            }
        )
        direction = _direction(g2)
        g2.driver_direction = direction.value if direction is not None else ""
        g2.thresholds = _thresholds(g2, direction) if direction is not None else []
        kept.append(g2)
    if not kept:
        return CardGauges()
    sentences = [s.strip() for s in card.card_sentences if s.strip() and _norm(s) in text]
    return CardGauges(format=fmt, gauges=kept, card_sentences=sentences)


# --- the adjudicator's changes --------------------------------------------------------------------------------


def _cause(text: str, events: Sequence[AcceptedEvent]) -> int | None:
    """The index of the accepted event a change names as its cause (word for word, or a part of one at least
    ``MIN_CAUSE_MATCH`` long, or its index); None: none of them."""
    if (m := _INDEX.match(text)) and int(m.group(1)) < len(events):
        return int(m.group(1))
    want = _norm(text)
    if not want:
        return None
    norms = [_norm(e.description) for e in events]
    if want in norms:
        return norms.index(want)
    for i, have in enumerate(norms):
        short, long_ = sorted((want, have), key=len)
        if have and len(short) >= MIN_CAUSE_MATCH and short in long_:
            return i
    return None


def _refusals(game: GameState, res: Adjudication) -> list[tuple[int, str]]:
    """The changes refused, by index, with why."""
    out: list[tuple[int, str]] = []
    if active(game) is None:
        return [
            (i, "this card keeps no gauges: leave gauge_changes empty")
            for i in range(len(res.gauge_changes))
        ]
    seen: set[str] = set()
    ids = ", ".join(d.id for d in defs(game))
    for i, c in enumerate(res.gauge_changes):
        d = get(game, c.id)
        if d is None:
            out.append((i, f"'{c.id}' is no gauge: use one of {ids}"))
            continue
        if d.id in seen:
            out.append((i, f"{d.id} changes twice: give one change per gauge a beat, the net one"))
            continue
        seen.add(d.id)
        if _cause(c.event, res.accepted_events) is None:
            out.append(
                (
                    i,
                    (
                        f"{d.id} has no cause: its event must be one of this beat's accepted_events, copied word for "
                        "word. A gauge never moves without an accepted event that moves it: record the event, or "
                        "leave the change out"
                    ),
                )
            )
    return out


def _rule_refusals(game: GameState, res: Adjudication) -> tuple[list[tuple[int, str]], list[str]]:
    """EXP-079: the verdicts on the rules refused, by index, with why; and the ruled gauges with no verdict."""
    out: list[tuple[int, str]] = []
    if active(game) is None:
        return [
            (i, "this card keeps no gauges: leave gauge_rules empty")
            for i in range(len(res.gauge_rules))
        ], []
    ruled = [d for d in defs(game) if d.driver and d.direction is not None]
    seen: set[str] = set()
    for i, c in enumerate(res.gauge_rules):
        d = get(game, c.id)
        if d is None or d not in ruled:
            out.append(
                (
                    i,
                    f"'{c.id}' has no rule: give a verdict for {', '.join(r.id for r in ruled)} only",
                )
            )
            continue
        if d.id in seen:
            out.append((i, f"{d.id} has two verdicts: give one"))
            continue
        seen.add(d.id)
        if c.happened and _cause(c.event, res.accepted_events) is None:
            out.append(
                (
                    i,
                    (
                        f"{d.id}: the rule's cause happened, but its event is none of this beat's accepted_events: "
                        "copy the event that shows it word for word (record it first if it is missing)"
                    ),
                )
            )
    missing = [d.id for d in ruled if d.id not in seen]
    return out, missing


def _played_refusals(game: GameState, res: Adjudication) -> list[tuple[int, str]]:
    """TASK-045: the floors named as played that are refused, by index, with why: a gauge not at an open floor, one
    whose floor is where the people are not (EXP-087: the crew in their own tug "played" the Orison's floor by saying
    the zero was the Orison's), a second entry for one gauge, or an event that is none of this beat's accepted
    events."""
    out: list[tuple[int, str]] = []
    waiting = {d.id for d, _ in required_floors(game)}
    seen: set[str] = set()
    for i, p in enumerate(res.floor_played):
        d = get(game, p.id)
        if d is not None and d.id not in waiting and (where := away(game, d)):
            out.append(
                (
                    i,
                    (
                        f"{d.id}: the people are in {where}, not where it measures: its floor is played when they "
                        "face it there; leave it out of floor_played until then"
                    ),
                )
            )
            continue
        if d is None or d.id not in waiting:
            ids = ", ".join(sorted(waiting)) or "none"
            out.append(
                (i, f"'{p.id}' is no gauge at its floor still to be played (those are: {ids})")
            )
            continue
        if d.id in seen:
            out.append((i, f"{d.id} is named twice: give the one event that plays its floor"))
            continue
        seen.add(d.id)
        if _cause(p.event, res.accepted_events) is None:
            out.append(
                (
                    i,
                    (
                        f"{d.id}: the event that plays its floor must be one of this beat's accepted_events, copied "
                        "word for word: record it first, or leave floor_played empty if nothing in this beat plays it"
                    ),
                )
            )
    return out


def change_problems(game: GameState, res: Adjudication) -> list[str]:
    """For the adjudicator's retry: the verdicts and changes of gauges that are refused, and why."""
    refused, missing = _rule_refusals(game, res)
    out = [f"gauge_rules[{i}]: {why}" for i, why in refused]
    out += [
        f"gauge_rules: no verdict for {gid}: say whether its rule's cause happens in this beat"
        for gid in missing
    ]
    out += [f"floor_played[{i}]: {why}" for i, why in _played_refusals(game, res)]
    return out + [f"gauge_changes[{i}]: {why}" for i, why in _refusals(game, res)]


def fix_changes(game: GameState, res: Adjudication) -> list[str]:
    """What ``change_problems`` still finds after the retry is left out, and said; then each verdict that its rule's
    cause happened becomes the gauge's change in the rule's direction (EXP-079), unless gauge_changes already moves
    that gauge."""
    from .llm_schemas import GaugeChangeRequest  # noqa: PLC0415 - llm_schemas imports this module's types

    notes: list[str] = []
    played_refused = _played_refusals(game, res)  # TASK-045
    if played_refused:
        drop = {i for i, _ in played_refused}
        notes += [
            f"floor played refused ({res.floor_played[i].id}): {why}" for i, why in played_refused
        ]
        res.floor_played = [p for i, p in enumerate(res.floor_played) if i not in drop]
    refused = _refusals(game, res)
    if refused:
        drop = {i for i, _ in refused}
        notes += [
            f"gauge change refused ({res.gauge_changes[i].id} {res.gauge_changes[i].direction}): {why}"
            for i, why in refused
        ]
        res.gauge_changes = [c for i, c in enumerate(res.gauge_changes) if i not in drop]
    rule_refused, missing = _rule_refusals(game, res)
    notes += [f"gauge verdict refused ({res.gauge_rules[i].id}): {why}" for i, why in rule_refused]
    notes += [f"gauge verdict missing ({gid}): the gauge holds" for gid in missing]
    drop = {i for i, _ in rule_refused}
    res.gauge_rules = [c for i, c in enumerate(res.gauge_rules) if i not in drop]
    moved = {d.id for c in res.gauge_changes if (d := get(game, c.id)) is not None}
    for c in res.gauge_rules:
        d = get(game, c.id)
        if c.happened and d is not None and d.direction is not None and d.id not in moved:
            res.gauge_changes.append(
                GaugeChangeRequest(id=d.id, direction=d.direction, step=c.step, event=c.event)
            )
            moved.add(d.id)
    return notes


def apply(
    game: GameState, changes: Sequence[GaugeChangeRequest], events: Sequence[AcceptedEvent]
) -> list[str]:
    """Commit this beat's changes (checked already), each with its cause: the accepted event's ledger id, which
    ``commit`` gives the accepted events in their order (T<turn>.<n>). Returns what changed, and the crossings."""
    out = []
    for c in changes:
        d = get(game, c.id)
        i = _cause(c.event, events)
        if d is None or i is None:
            continue
        sign = -1 if c.direction == GaugeDirection.DOWN else 1
        alerts = len(game.gauge_alerts)
        change = write(
            game,
            d.id,
            source=GaugeSource.ADJUDICATOR,
            delta=sign * amount(d, c.step),
            step=c.step,
            event_id=f"T{game.turn}.{i + 1}",
            cause=events[i].description,
        )
        if change is None:
            continue
        out.append(
            f"{d.label} {c.direction} {c.step}: {change.delta:+d} → {_shown(d, value(game, d.id))} "
            f"(T{game.turn}.{i + 1})" + (" (clamped)" if change.clamped else "")
        )
        out += [f"crossed: {a}" for a in game.gauge_alerts[alerts:]]
    return out


def apply_played(
    game: GameState, played: Sequence[FloorPlayed], events: Sequence[AcceptedEvent]
) -> list[str]:
    """TASK-045: log each floor this beat played (checked already, before this beat's changes), with its cause: a
    ``played`` entry that changes nothing. Returns what was logged."""
    out = []
    for p in played:
        d = get(game, p.id)
        i = _cause(p.event, events)
        if d is None or i is None:
            continue
        game.gauge_log.append(
            GaugeChange(
                gauge_id=d.id,
                turn=game.turn,
                source=GaugeSource.PLAYED,
                event_id=f"T{game.turn}.{i + 1}",
                cause=events[i].description,
            )
        )
        out.append(f"{d.label}'s floor played (T{game.turn}.{i + 1})")
    return out


# --- the director ---------------------------------------------------------------------------------------------


def director_reason(game: GameState) -> str:
    """Why the director runs for a gauge ('' for no reason): a threshold crossed since it last ran, or a gauge at its
    floor, its meaning not played yet (TASK-045), that the director has not looked at for ``FLOOR_DIRECTOR_PERIOD``
    turns."""
    if active(game) is None:
        return ""
    if game.gauge_alerts:
        return "a gauge crossed a threshold: " + "; ".join(game.gauge_alerts)
    if game.turn - game.last_director_turn >= FLOOR_DIRECTOR_PERIOD:
        for d, t in required_floors(game):
            return f"{d.label} is at its floor: {t.direction}"
    return ""


def floor_beat_problems(game: GameState, d: DirectorTurn) -> list[str]:
    """TASK-045, for the director's retry: with a floor still to be played, the chosen beat must stage it, and
    ``floor_beat`` quotes the words of the chosen beat's description that do (as a gauge change quotes its cause)."""
    waiting = required_floors(game)
    if not waiting or not d.candidates:
        return []
    chosen = d.candidates[max(0, min(d.chosen_index, len(d.candidates) - 1))]
    names = "; ".join(f"{g.label} at its floor: {t.direction}" for g, t in waiting)
    quote, beat = _norm(d.floor_beat), _norm(chosen.description)
    if not quote:
        return [
            (
                f"floor_beat is empty: the chosen beat must stage what the floor means now ({names}); write it into "
                "the chosen beat's description and copy those words into floor_beat"
            )
        ]
    if quote not in beat or (len(quote) < MIN_CAUSE_MATCH and quote != beat):
        return [
            (
                "floor_beat is not words of the chosen beat's description: stage the floor in the chosen beat "
                f"({names}) and copy the words that stage it, word for word"
            )
        ]
    return []


def director_ran(game: GameState) -> None:
    """The director has seen the crossings."""
    game.gauge_alerts = []


# --- the views ------------------------------------------------------------------------------------------------


def _gauge_line(game: GameState, d: GaugeDef) -> str:
    v = value(game, d.id)
    head = f"- [{d.id}] {d.label}: {_shown(d, v)} ({d.minimum} to {d.maximum}{d.unit})"
    head += f" — {d.measures}" if d.measures else ""
    if d.driver:
        steps = ", ".join(f"{s} {amount(d, s)}" for s in GaugeStep)
        head += f'. The card\'s rule: "{d.driver}" Steps: {steps}.'
    else:
        head += ". No rule of its own: it moves only when an accepted event damages or restores what it measures."
    lines = [head]
    recent = [c for c in game.gauge_log if c.gauge_id == d.id and c.source != GaugeSource.START][
        -RECENT_CHANGES:
    ]
    if recent:
        lines.append(
            "  Last changes: "
            + "; ".join(
                f"turn {c.turn} "
                + (
                    "its floor played"  # TASK-045
                    if c.source == GaugeSource.PLAYED
                    else f"set to {_shown(d, c.set_to)}"
                    if c.set_to is not None
                    else f"{c.delta:+d}"
                )
                + (
                    f" ({c.event_id}: {c.cause})"
                    if c.event_id
                    else f" ({c.cause})"
                    if c.cause
                    else ""
                )
                for c in recent
            )
        )
    if (t := in_force(d, v)) is not None:
        lines.append(f"  In force (at {_shown(d, t.at)}): {t.direction}")
    if d.direction is not None:
        ahead = [
            t
            for t in d.thresholds
            if t != in_force(d, v)
            and (v is None or ((t.at < v) if d.direction == GaugeDirection.DOWN else (t.at > v)))
        ]
        if ahead:
            lines.append(
                "  Ahead: " + "; ".join(f"at {_shown(d, t.at)}: {t.direction}" for t in ahead)
            )
    return "\n".join(lines)


ADJUDICATOR_RULES = (
    "Each beat, for each gauge with a rule, give your verdict in gauge_rules: does the rule's cause happen in this "
    "beat? Judge it as the rule's subject would take what is said and done in the beat (what crosses them, what they "
    "would mind), not by whether the prose already shows the gauge move. When it happens, record what it does as an "
    "accepted event and name that event; the engine moves the gauge by the rule, by the step you give. When it does "
    "not, the gauge stays. In gauge_changes, only what the rules do not make, each with one of your accepted_events "
    "copied word for word: a change against a rule's direction needs a cause of its own in this beat (the cause "
    "relents, what the gauge measures is restored); a gauge with no rule moves only when an accepted event damages "
    "or restores what it measures. While a threshold is in force, this beat plays what it changes. The engine writes "
    "the status line: never put it, or the numbers, in the beat sheet."
)


def planner_section(game: GameState, *, adjudicator: bool = False, director: bool = False) -> str:
    """The gauges for the director and the adjudicator: each value with its range, rule and steps, its last changes
    with their causes, the threshold in force and those ahead ("" on a card without gauges)."""
    if active(game) is None:
        return ""
    lines = [
        "GAUGES (the engine keeps these numbers and writes the card's status line; nobody writes it):"
    ]
    lines += [_gauge_line(game, d) for d in defs(game)]
    if director and game.gauge_alerts:
        lines.append(
            "JUST CROSSED (play it in the beat you choose): " + "; ".join(game.gauge_alerts)
        )
    if director:
        lines.append(
            "A threshold in force shapes the beats; at a floor, the beat you choose stages what the floor means. A gauge "
            "moves only by the adjudicator, for a cause in its beat."
        )
    waiting, required = open_floors(game), required_floors(game)  # TASK-045
    if director and required:
        lines += [
            f"REQUIRED BEAT — {d.label} is at its floor ({_shown(d, value(game, d.id))}) and what it means has not been "
            f"played yet: {t.direction}. The beat you choose stages it now, {_where(d)}. The reading is true: no beat "
            "doubts it, explains it away or lets the scene go on as before. In floor_beat, copy the words of the "
            "chosen beat's description that stage it."
            for d, t in required
        ]
    if director:
        lines += [_away_line(game, d, t) for d, t in waiting if (d, t) not in required]
    if adjudicator:
        lines.append(ADJUDICATOR_RULES)
    if adjudicator and waiting:
        lines += [
            _away_line(game, d, t) + " Leave it out of floor_played until then."
            if (d, t) not in required
            else f"AT ITS FLOOR, NOT PLAYED YET — {d.label} ({_shown(d, value(game, d.id))}){_of(d)}: {t.direction}. When "
            "this beat "
            "plays what that means (in what is done, said or suffered), record it as an accepted event and name it in "
            "floor_played, copied word for word; the floor is required until it is played."
            for d, t in waiting
        ]
    return "\n".join(lines)


def critic_section(game: GameState) -> str:
    """TASK-045: for the continuity check, the gauges at their floor as facts of the scene ('' for none: the
    prompt is as before). EXP-086's Orison T60: the prose that played the floor was flagged as invented and cut."""
    found = floors(game)
    if not found:
        return ""
    lines = [
        f"- {d.label} {_shown(d, value(game, d.id))}{_of(d)}, at its floor: {t.direction}"
        + (
            f" The people are in {where}, whose air it does not measure: prose that puts the reading on the air "
            "there is an invented fact"
            if (where := away(game, d))
            else ""
        )
        for d, t in found
    ]
    return (
        "IN FORCE (the engine's gauges, facts of this scene: prose that shows them where the gauge measures is not an "
        "invented fact; prose that denies them or doubts the reading is a contradiction):\n"
        + "\n".join(lines)
    )


def _of(d: GaugeDef) -> str:
    """' (what it measures)', so a floor is played where the gauge measures (EXP-087: at T60 The Orison's O₂ reached
    its floor while the crew sat in their own tug, and the writer emptied the tug's air)."""
    return f" ({d.measures})" if d.measures else ""


def _where(d: GaugeDef) -> str:
    """Where a floor is staged: where the gauge measures, which may not be where the people are (EXP-087's forks: told
    to stage the Orison's O₂ "for the people here", in the Magpie's cabin, the story put the zero on the crew's own
    suit gauges while they breathed, and then called the gauges lying)."""
    if not d.measures:
        return "for the people here"
    return (
        f"where the gauge measures ({d.measures}), not where it does not; when the people are elsewhere, what it "
        "means for them from there"
    )


def _away_line(game: GameState, d: GaugeDef, t: GaugeThreshold) -> str:
    """TASK-045 (EXP-087.F5): a floor that waits where the people are not, for the director and the adjudicator."""
    home = measured_place(game, d)
    there = home.name if home is not None else "where it measures"
    return (
        f"AT ITS FLOOR, WHERE THE PEOPLE ARE NOT — {d.label} ({_shown(d, value(game, d.id))}){_of(d)}: {t.direction}. "
        f"The people are in {away(game, d)}, whose air it does not measure: the reading is true of {there}, not of "
        f"their air here. It is played when they go into {there} and face it there, never from here, and never by "
        "putting it on the air here."
    )


def actor_section(game: GameState, cid: str) -> str:
    """What an actor perceives of the gauges: the numbers it can read, and the conditions in force ("" for none)."""
    if active(game) is None:
        return ""
    lines = []
    readable = [d for d in defs(game) if not d.perceived_by or cid in d.perceived_by]
    if readable:
        lines.append(
            "Readings: " + "; ".join(f"{d.label} {_shown(d, value(game, d.id))}" for d in readable)
        )
    lines += [
        f"Now{_of(d)}, a true reading of {home.name}, not of the air where you are ({where}): {t.direction}"
        if at_floor(d, value(game, d.id))
        and (where := away(game, d))
        and (home := measured_place(game, d))
        else f"Now{_of(d)}, a true reading: {t.direction}"
        if at_floor(d, value(game, d.id))
        else f"Now: {t.direction}"
        for d, t in conditions(game)
    ]  # TASK-045: at a floor the actors know where it holds, and that the gauge does not lie (EXP-087's forks)
    return "\n".join(lines)


def writer_note(game: GameState) -> list[str]:
    """The writer's note lines: the conditions in force, and the readings, which the engine's line shows."""
    if active(game) is None:
        return []
    lines = [
        f"{d.label} at its floor{_of(d)}, a true reading — the people are in {where}, whose air it does not "
        "measure: their air here is not this reading, never put it on that air; show what it means for them from "
        f"here, and never doubt the reading: {t.direction}"  # TASK-045 (EXP-087.F5)
        if at_floor(d, value(game, d.id)) and (where := away(game, d))
        else f"{d.label} at its floor, a fact of this scene — show it {_where(d)}; never deny it or doubt the reading: "
        f"{t.direction}"  # TASK-045
        if at_floor(d, value(game, d.id))
        else f"In force now — show it in the prose: {t.direction}"
        for d, t in conditions(game)
    ]
    readings = ", ".join(f"{d.label} {_shown(d, value(game, d.id))}" for d in defs(game))
    lines.append(
        f"Readings now: {readings}. The engine adds the status line after your text: never write it; a reading the "
        "prose names is one of these."
    )
    return lines


def writer_rule(game: GameState) -> str:
    """The writer's standing rule ('' on a card without gauges)."""
    g = active(game)
    if g is None:
        return ""
    fmt = f" ({g.format})" if g.format else ""
    return f"- The engine writes the status line{fmt} after every reply: never write it yourself."


def directives(game: GameState, style: Sequence[str]) -> list[str]:
    """The card's style directives as the prompts show them: on a card with gauges, without the card's sentences
    about its status line (the engine writes the line), with a line that says so; else as they are."""
    g = active(game)
    if g is None:
        return list(style)
    drop = [_norm(s) for s in g.card_sentences if s.strip()]
    if g.format.strip():
        drop.append(_norm(g.format))
    out = []
    for d in style:
        kept = [
            s
            for s in re.split(r"(?<=[.!?])\s+", d.strip())
            if s.strip() and not any(x and (x in _norm(s) or _norm(s) in x) for x in drop)
        ]
        if kept:
            out.append(" ".join(kept))
    out.append(
        "The engine keeps the card's gauges and writes its status line itself: nobody writes it."
    )
    return out


# --- the status line ------------------------------------------------------------------------------------------


def strip(game: GameState, text: str) -> str:
    """``text`` without any line of the card's status line format (malformed ones included); as it is on a card
    without gauges."""
    g = game.gauges
    pattern = _line_pattern(g) if g is not None else None
    if pattern is None:
        return text
    lines = text.splitlines()
    kept = [line for line in lines if not _is_line(pattern, line)]
    if len(kept) == len(lines):
        return text
    while kept and not kept[-1].strip(" \t-*_—"):  # a rule or blank line left at the end
        kept.pop()
    return "\n".join(kept).rstrip()


def _location(game: GameState) -> str:
    """The line's place: "parent, place" ("Deck 2, galley"), or the place's name alone when it already names where
    it is (a comma in it, as old saves' and some new names have: "the Deck 7 run, deck 1"), so two qualified names
    are never joined (EXP-082)."""
    e = E.get(game, game.scene.place_id) if game.scene.place_id else None
    if e is None:
        return game.scene.location
    up = E.get(game, e.parent_id) if e.parent_id else None
    if up is not None and "," not in e.name and E.key(up.name) not in E.key(e.name):
        return f"{up.name}, {e.name}"
    return e.name


def line(game: GameState) -> str:
    """The status line from state, in the card's format ('' on a card without gauges)."""
    g = active(game)
    if g is None:
        return ""
    by_label = {_label_key(d.label): d for d in defs(game)}
    parts = []
    shape = fields(g.format) or [(d.label, "") for d in defs(game)]
    for label, _ in shape:
        k = _label_key(label)
        if (d := by_label.get(k)) is not None:
            parts.append(f"{label}: {_shown(d, value(game, d.id))}")
        elif k in _PLACE_FIELDS:
            parts.append(f"{label}: {_location(game) or '?'}")
        elif k in _TIME_FIELDS:
            parts.append(f"{label}: {game.scene.time or '?'}")
    open_, close = ("[", "]") if not g.format or g.format.strip().startswith("[") else ("", "")
    return f"{open_}{' | '.join(parts)}{close}"


def render(game: GameState, text: str) -> str:
    """A reply as the player reads it: the prose without any status line of its own, and the engine's line at the end
    (as it is on a card without gauges)."""
    status = line(game)
    if not status:
        return text
    body = strip(game, text)
    return f"{body}\n\n{status}" if body else status
