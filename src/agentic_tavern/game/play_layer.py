"""TASK-092: the play layer over the card's goals and secrets.

The card layer (``CharacterRecord.goals``, ``secrets``) is written at ingestion, or once at a promotion, and never
again (RES-015.F6), so each item keeps its place in the record and an id by that place: '<character id>.G<n>' for the
goals, the immediate ones first and then the long-term ones, and '<character id>.S<n>' for the secrets. At each close
one call (``story.marked_play_layer``) marks the secrets the chapter let out, with who knows them, and the goals it
met or made impossible; ``apply`` keeps those marks in ``GameWorld.play_layer``. A mark is never taken back.

Its readers are the arc planner (CHARACTERS NOW), the director (NPC PROFILES) and the continuity check (CHARACTER
SECRETS): ``view`` and ``kept_secrets``. The actor reads the card's record as it is (RES-016, Scope)."""

from typing import TYPE_CHECKING

from agentic_tavern.models import PLAYER_ID

from . import knowledge as K
from .ids import cast, is_adhoc, resolve_one
from .state import GoalMark, PlayLayer, SecretMark

if TYPE_CHECKING:
    from agentic_tavern.models import CharacterRecord

    from .llm_schemas import PlayLayerMarks
    from .state import GameState

ITEM_KINDS = ("immediate goal", "long-term goal", "secret")
GOAL_KINDS = ITEM_KINDS[:2]


def goal_items(c: CharacterRecord) -> list[tuple[str, str, str]]:
    """(id, kind, text) of each of ``c``'s card goals, the immediate ones first."""
    goals = [
        *((GOAL_KINDS[0], g) for g in c.goals.immediate),
        *((GOAL_KINDS[1], g) for g in c.goals.long_term),
    ]
    return [(f"{c.id}.G{i}", kind, text) for i, (kind, text) in enumerate(goals, 1)]


def secret_items(c: CharacterRecord) -> list[tuple[str, str, str]]:
    """(id, kind, text) of each of ``c``'s card secrets."""
    return [(f"{c.id}.S{i}", ITEM_KINDS[2], s) for i, s in enumerate(c.secrets, 1)]


def is_secret(item_id: str) -> bool:
    """Whether ``item_id`` ('<character id>.S<n>' or '.G<n>') names a secret."""
    return item_id.rpartition(".")[2].startswith("S")


def principals(game: GameState) -> list[CharacterRecord]:
    """The characters whose items the close's call reads: of the card's characters and the people promoted to actors,
    those with a goal or a secret who acted in the ended chapter or are named in one of its turn summaries."""
    start = game.chapter_start_turn
    told = "\n".join(s for t, s in game.turn_summaries.items() if t >= start)
    out = []
    for c in cast(game):
        if is_adhoc(c) or not (goal_items(c) or secret_items(c)):
            continue
        rt = game.npc_state.get(c.id)
        if (rt is not None and rt.last_spoke_turn >= start) or K.name_pattern(c.name).search(told):
            out.append(c)
    return out


def listed_ids(game: GameState) -> set[str]:
    """The ids the call may mark: the principals' goals not over yet, and their secrets."""
    layer = game.play_layer
    return {
        *(i for c in principals(game) for i, _, _ in goal_items(c) if i not in layer.goals),
        *(i for c in principals(game) for i, _, _ in secret_items(c)),
    }


def apply(game: GameState, marks: PlayLayerMarks) -> PlayLayer:
    """The play layer with ``marks`` added: an id the call was not shown is dropped, a goal already over keeps its
    first mark, a secret adds only who did not know it yet, a turn is held within the game's turns, and a name the
    cast has no id for is kept as written. Nothing is taken back."""
    shown = listed_ids(game)
    layer = game.play_layer.model_copy(deep=True)
    for g in marks.goals_over:
        if g.id in shown and g.id not in layer.goals:
            layer.goals[g.id] = GoalMark(how=g.how, turn=_turn(game, g.turn))
    for s in marks.secrets_out:
        if s.id not in shown:
            continue
        keeper = s.id.rsplit(".", 1)[0]
        who = [k for name in s.known_by if (k := _knower(game, name)) and k != keeper]
        if not who:
            continue
        mark = layer.secrets.setdefault(s.id, SecretMark())
        for k in who:
            mark.known_by.setdefault(k, _turn(game, s.turn))
    return layer


def _turn(game: GameState, turn: int) -> int:
    return min(max(turn, 0), game.turn)


def _knower(game: GameState, name: str) -> str:
    """A character id or ``PLAYER_ID`` for ``name`` (the player by their first name too), or the name as written (a
    group: 'the crew')."""
    if found := resolve_one(game, name):
        return found
    key = name.strip().lower()
    first = (game.player.name.strip().lower().split() or [""])[0]
    if key and key in (first, f"{first} (the player)", "the player"):
        return PLAYER_ID
    return name.strip()


def knower_name(game: GameState, key: str) -> str:
    if key == PLAYER_ID:
        return f"{game.player.name} (the player)"
    return next((c.name for c in cast(game) if c.id == key), key)


def known_note(game: GameState, mark: SecretMark) -> str:
    """'[known to Ines (the player) from turn 21; Ivo Lenz from turn 30]'."""
    who = sorted(mark.known_by.items(), key=lambda kv: (kv[1], kv[0] != PLAYER_ID))
    return "[known to " + "; ".join(f"{knower_name(game, k)} from turn {t}" for k, t in who) + "]"


def player_knows(game: GameState, item: str) -> bool:
    mark = game.play_layer.secrets.get(item)
    return mark is not None and PLAYER_ID in mark.known_by


def marked(game: GameState) -> bool:
    return bool(game.play_layer.goals or game.play_layer.secrets)


def view(game: GameState, c: CharacterRecord) -> dict:
    """``c``'s id, name, goals, secrets and fears as the planners see them: a goal over is left out and a secret out
    carries who knows it. With nothing marked, the record's own dump."""
    d = c.model_dump(include={"id", "name", "goals", "secrets", "fears"})
    layer = game.play_layer
    if not layer.goals and not layer.secrets:
        return d
    live = [(kind, text) for i, kind, text in goal_items(c) if i not in layer.goals]
    d["goals"] = {
        "immediate": [t for k, t in live if k == GOAL_KINDS[0]],
        "long_term": [t for k, t in live if k == GOAL_KINDS[1]],
    }
    d["secrets"] = [
        f"{text} {known_note(game, mark)}" if (mark := layer.secrets.get(i)) else text
        for i, _, text in secret_items(c)
    ]
    return d


def kept_secrets(game: GameState, c: CharacterRecord) -> list[str]:
    """``c``'s secrets the player does not know (another character may)."""
    return [text for i, _, text in secret_items(c) if not player_knows(game, i)]


def items_section(game: GameState, character_id: str | None = None) -> str:
    """The call's list: each principal's goals not over yet and secrets, by id; a secret out with who knows it.
    TASK-102: ``character_id`` lists that principal's alone."""
    blocks = []
    for c in principals(game):
        if character_id is not None and c.id != character_id:
            continue
        lines = [
            f"- {i} ({kind}): {text}"
            for i, kind, text in goal_items(c)
            if i not in game.play_layer.goals
        ] + [
            f"- {i} ({kind}): {text}"
            + (f" {known_note(game, mark)}" if (mark := game.play_layer.secrets.get(i)) else "")
            for i, kind, text in secret_items(c)
        ]
        if lines:
            blocks.append(f"{c.name} ({c.id}):\n" + "\n".join(lines))
    return "\n\n".join(blocks)
