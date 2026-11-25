"""Reading what older versions saved.

A saved game (``state.json``, its turn snapshots and swipe variants) is read through ``load_game``, which brings the
raw JSON up to the current shape before validating it: each upgrade in ``UPGRADES`` runs for saves older than the
version it is listed under. Fields a version merely added need no upgrade, their defaults apply. The upgrades do not
change ``version``, which stays the version the game was last played with, so each one checks that its work is not
already done.

Step records (``StepInfo.data``) are upgraded apart: a game keeps the record every turn wrote, so one save holds the
records of each version it was played with, and its ``version`` says nothing about them. ``upgrade_step`` translates
a record by its shape when it is read (``steps.step_data``).

Left as they were saved, and read as they are:

- 0.1.0's ``narration`` and ``dialogue`` entries (the writer's history and the API read them as prose);
- an item the player carries saved as a bare string (0.3.0), which ``CarriedItem`` accepts anyway: terse LLM
  output looks the same.
"""

import copy
from typing import TYPE_CHECKING, Any

from pydantic import TypeAdapter, ValidationError

from agentic_tavern.llm.status import ModelsInfo

from .entities import ensure_places
from .places import ensure_things
from .state import GameState

if TYPE_CHECKING:
    from collections.abc import Callable

type Raw = dict[str, Any]


def _version(text: object) -> tuple[int, ...]:
    try:
        return tuple(int(part) for part in str(text).split("."))
    except ValueError:
        return (0,)


# --- saved games -------------------------------------------------------------------------------------------------


def _threads_in_the_world(data: Raw) -> None:
    """0.1.0 kept the threads only in the ingested base; the game now keeps (and adds to) its own."""
    base = data.get("base") or {}
    if not data.get("threads") and base.get("threads"):
        data["threads"] = copy.deepcopy(base["threads"])


def _arc_clock(data: Raw) -> None:
    """0.2.0 had one clock for progress (``last_advance_turn``); 0.3.0 keeps the arc's own (``last_arc_turn``)."""
    if not data.get("last_arc_turn"):
        data["last_arc_turn"] = data.get("last_advance_turn", 0)


def _last_action(data: Raw) -> None:
    """A swipe replays ``last_action`` (0.3.0); before, the latest turn's input is only in the transcript."""
    if data.get("last_action") is not None:
        return
    turn = data.get("turn", 0)
    typed = next(
        (
            e.get("text", "")
            for e in reversed(data.get("transcript") or [])
            if e.get("kind") == "player" and e.get("turn") == turn
        ),
        "",
    )
    if typed:
        data["last_action"] = {"kind": "turn", "text": typed}


def _item_ids(data: Raw) -> None:
    """0.4.1 gives each carried item an id ('i1', …) that the planner refers to it by. Items saved before keep their
    names, a momentary state included ('a phone, in hand'): the planner rewrites one by its id when it next changes."""
    items = [{"name": i} if isinstance(i, str) else i for i in data.get("inventory") or []]
    data["inventory"] = items
    taken = {i.get("id") for i in items}
    n = 0
    for item in items:
        if not item.get("id"):
            n += 1
            while f"i{n}" in taken:
                n += 1
            item["id"] = f"i{n}"


def _chapter_start(data: Raw) -> None:
    """0.4.2 counts a chapter's turn budget from ``chapter_start_turn``. Before, the turn a later chapter opened is
    the turn of its arc planner step in the transcript (chapter 1 opens at turn 0)."""
    if "chapter_start_turn" in data:
        return
    starts = [
        e.get("turn", 0)
        for e in data.get("transcript") or []
        if (e.get("step") or {}).get("name") == "arc_planner"
    ]
    data["chapter_start_turn"] = max(starts, default=0)


def _finale_staged(data: Raw) -> None:
    """Until 0.4.1 the director chose an ending when it staged the finale, and ``finale_ending`` being set meant
    "staged". 0.4.2 keeps that in ``finale_staged``; ``finale_ending`` is how the climax resolved, empty until it
    does."""
    if "finale_staged" in data:
        return
    data["finale_staged"] = data.get("arc_state") == "finale" and bool(data.get("finale_ending"))
    if data["finale_staged"]:
        data["finale_ending"] = ""


def _clock(data: Raw) -> None:
    """The clock (``time_set_turn``, ``time_places``): the last turn a commit or a new chapter set the time, and the
    places visited since, from the commit records ("time → …", "location → …")."""
    if "time_set_turn" in data:
        return
    loc = (((data.get("base") or {}).get("scene")) or {}).get("location") or ""
    since, places = 0, [loc]
    for e in data.get("transcript") or []:
        step = e.get("step") or {}
        if step.get("name") == "arc_planner":
            loc = ((step.get("data") or {}).get("scene") or {}).get("location") or loc
            since, places = e.get("turn", 0), [loc]
        if step.get("name") != "commit":
            continue
        for change in (step.get("data") or {}).get(
            "scene"
        ) or []:  # a commit lists location before time
            if change.startswith("location → "):
                loc = change.removeprefix("location → ")
                places.append(loc)
            elif change.startswith("time → "):
                since, places = e.get("turn", 0), [loc]
    data["time_set_turn"] = since
    data["time_places"] = list(dict.fromkeys(p for p in places if p))


UPGRADES: list[tuple[str, Callable[[Raw], None]]] = [
    ("0.2.0", _threads_in_the_world),
    ("0.3.0", _arc_clock),
    ("0.3.0", _last_action),
    ("0.4.1", _item_ids),
    ("0.4.2", _chapter_start),
    ("0.4.2", _finale_staged),
    ("0.4.2", _clock),
]


def upgrade_game(data: Raw) -> Raw:
    """A saved game's raw JSON in the current shape (modified in place)."""
    data.setdefault("version", "0.1.0")  # 0.1.0 saved none
    saved = _version(data["version"])
    for version, upgrade in UPGRADES:
        if saved < _version(version):
            upgrade(data)
    return data


def load_game(data: Raw) -> GameState:
    """A saved game, whatever version saved it. A save from before the entity registry gets its places
    (``entities.ensure_places``: needs no version, it does nothing for a game that has them)."""
    game = GameState.model_validate(upgrade_game(data))
    ensure_places(game)
    ensure_things(game)  # TASK-037: the scene's objects become its place's things
    return game


# --- step records ------------------------------------------------------------------------------------------------

# steps since renamed: 0.1.0's game master did the adjudicator's job
STEP_RENAMES = {"gm": "adjudicator"}

_OLD_MODEL = {
    "model": "",
    "source": "",
    "context": None,
    "context_source": "",
    "context_low": False,
    "recommended_context": 0,
}


def _seed(data: Raw) -> Raw:
    """Before 0.3.0 the models the game started with had no context sizes; one that still does not fit is dropped."""
    old = data.get("models")
    if not isinstance(old, dict):
        return data
    models = {
        "single_model": old.get("single_model", False),
        **{
            role: _OLD_MODEL | old[role]
            for role in ("planner", "writer")
            if isinstance(old.get(role), dict)
        },
    }
    try:
        TypeAdapter(ModelsInfo).validate_python(models)
    except ValidationError:
        return {k: v for k, v in data.items() if k != "models"}
    return data | {"models": models}


def _actor(data: Raw) -> Raw:
    """0.1.0 actors wrote their lines themselves (``dialogue``); now they give the gist (``speech_intent``)."""
    if data.get("dialogue") and not data.get("speech_intent"):
        return data | {"speech_intent": data["dialogue"]}
    return data


def _adjudicator(data: Raw) -> Raw:
    """Before 0.3.0 the adjudicator did not judge ``story_moved``; 0.2.0 added and removed scene objects one by one."""
    old: Raw = {}
    if "story_moved" not in data:
        old["story_moved_recorded"] = False
    su = data.get("scene_update")
    if isinstance(su, dict):
        old["objects_added"] = su.get("add_objects") or []
        old["objects_removed"] = su.get("remove_objects") or []
    return data | old


_STEP_UPGRADES: dict[str, Callable[[Raw], Raw]] = {
    "seed": _seed,
    "actor": _actor,
    "adjudicator": _adjudicator,
}


def upgrade_step(kind: str, data: Raw) -> Raw:
    """A stored step record of ``kind`` (see ``steps.step_kind``) in the current shape (a new dict)."""
    upgrade = _STEP_UPGRADES.get(kind)
    return upgrade(data) if upgrade else data
