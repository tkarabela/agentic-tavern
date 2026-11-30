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
from .scene_clock import ensure as ensure_clock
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


UPGRADES: list[tuple[str, Callable[[Raw], None]]] = [
    ("0.2.0", _threads_in_the_world),
    ("0.3.0", _arc_clock),
    ("0.3.0", _last_action),
    ("0.4.1", _item_ids),
    ("0.4.2", _chapter_start),
    ("0.4.2", _finale_staged),
]


def _facts_due_keys(data: Raw) -> None:
    """TASK-056 queued turn numbers; TASK-062 queues unit keys, a turn's being 't<n>'. Needs no version: a key that
    is already a string is left as it is."""
    data["facts_due"] = [f"t{k}" if isinstance(k, int) else k for k in data.get("facts_due") or []]


def _event_scopes(data: Raw) -> None:
    """TASK-058: events saved before have no scope (physical by default). The player's whispers are found again from
    the turn's interpreter step: a player event known only to the player and those the whisper was for is
    confidential. The others stay physical, so an older save is under-labelled: its NPCs' confidences, which only the
    adjudicator could label, read as physical. Needs no version: an event with a scope is left as it is."""
    events = [e for e in data.get("ledger") or [] if isinstance(e, dict) and "scope" not in e]
    if not events:
        return
    hearers: dict[int, set[str]] = {}
    for entry in data.get("transcript") or []:
        step = (entry or {}).get("step") or {}
        sd = step.get("data") or {}
        if step.get("name") == "interpreter" and str(sd.get("private_speech") or "").strip():
            hearers[entry.get("turn", 0)] = {*(sd.get("private_to_ids") or []), "player"}
    for e in events:
        heard = hearers.get(e.get("turn", 0))
        knowers = {*(e.get("actor_ids") or []), *(e.get("witness_ids") or [])}
        mine = e.get("source") == "player" and not e.get("public", True)
        e["scope"] = "confidential" if mine and heard and knowers <= heard else "physical"


def upgrade_game(data: Raw) -> Raw:
    """A saved game's raw JSON in the current shape (modified in place)."""
    data.setdefault("version", "0.1.0")  # 0.1.0 saved none
    saved = _version(data["version"])
    for version, upgrade in UPGRADES:
        if saved < _version(version):
            upgrade(data)
    _facts_due_keys(data)
    _event_scopes(data)
    return data


def load_game(data: Raw) -> GameState:
    """A saved game, whatever version saved it. A save from before the entity registry gets its places
    (``entities.ensure_places``: needs no version, it does nothing for a game that has them)."""
    game = GameState.model_validate(upgrade_game(data))
    if game.chat is not None:  # TASK-047: a chat game keeps no world state
        return game
    ensure_places(game)
    ensure_things(game)  # TASK-037: the scene's objects become its place's things
    ensure_clock(
        game
    )  # TASK-042.8: the clock, from the present label; ``time_set_turn`` and the rest are dropped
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
