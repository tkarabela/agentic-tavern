"""TASK-122: a voice on the line is not in the room.

A person heard in the scene through a call, a hail, a comm, a message read out or a screen is present to the engine
(they act, speak and hear, as anyone present does) and is marked as on the line (``GameWorld.on_line``: id -> how).
Every role's scene block shows them apart (``scene_lines``): the planners and the writer as a voice, not a body, and
the person's own actor as not here at all.

- **Set** (TASK-122.1) by the director (``DirectorTurn.on_line``: one brought in that way, or a present one who goes
  elsewhere and stays on the line) or by the adjudicator's scene update (``SceneUpdate.on_line``).
- **Turned into an arrival** when the director enters them (``enter_character_ids``) or the adjudicator adds them
  (``scene_update.add_present_ids``): from then on they are here in body.
- **Ended** (TASK-122.3) when they leave the scene (an exit, ``remove_present_ids``) or the chapter's scene replaces
  this one. Their whereabouts are not changed by the line: where they were last seen stays as it was.

TASK-122's count (879 turns of archived games): 30 people listed as present while heard through a device, 0.64 a
chapter; the prose then put 9 of them in the room with no arrival, Teodor at The Orison's airlock panel among them."""

from typing import TYPE_CHECKING

from .ids import PLAYER_ID, resolve_one

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable

    from .llm_schemas import OnLine
    from .state import GameState

ON_THE_LINE = "on the line"  # the mark's wording when the answer gives no how


def ids(game: GameState) -> list[str]:
    """The present people on the line, in the order they are present."""
    return [c for c in game.scene.present_character_ids if c in game.on_line]


def in_body(game: GameState) -> list[str]:
    """The present people who are here in body (the player among them)."""
    return [c for c in game.scene.present_character_ids if c not in game.on_line]


def resolved(game: GameState, items: Iterable[OnLine]) -> dict[str, str]:
    """The answer's people on the line by id (unknown ids and the player left out), with how they are heard."""
    out: dict[str, str] = {}
    for item in items:
        cid = resolve_one(game, item.character_id, allow_player=False)
        if cid and cid != PLAYER_ID:
            out[cid] = " ".join(item.how.split()) or ON_THE_LINE
    return out


def mark(game: GameState, items: Iterable[OnLine]) -> list[str]:
    """Put the answer's people on the line: present if they were not, and marked. Returns who was newly brought in."""
    brought = []
    for cid, how in resolved(game, items).items():
        if cid not in game.scene.present_character_ids:
            game.scene.present_character_ids.append(cid)
            brought.append(cid)
        game.on_line[cid] = how
    return brought


def arrive(game: GameState, cids: Iterable[str]) -> list[str]:
    """Those of ``cids`` who were on the line are here in body now. Returns them."""
    return [c for c in cids if game.on_line.pop(c, None) is not None]


def prune(game: GameState) -> None:
    """A person who has left the scene is off the line (TASK-122.3)."""
    present = set(game.scene.present_character_ids)
    game.on_line = {c: how for c, how in game.on_line.items() if c in present}


def scene_lines(game: GameState, viewer: str | None, who: Callable[[str], str]) -> str:
    """The scene block's lines for the people on the line (empty when nobody is). ``viewer``: as in
    ``prompts.public_scene``; a viewer on the line is told they are not here. ``who`` gives a person's label."""
    if viewer and viewer in game.on_line:
        return (
            f"\nYOU ARE NOT HERE in body: you are {game.on_line[viewer]}. You hear what is said here and speak through "
            "it; you are where you were, and nothing you do there reaches this place, nor does anything here reach "
            "you but what the line carries."
        )
    people = ids(game)
    if not people:
        return ""
    listed = "; ".join(f"{who(c)}, {game.on_line[c]}" for c in people)
    return (
        f"\nOn the line, not here in body: {listed}. They are heard through it (seen, on a screen) and nothing they "
        "do reaches this place; they come here only by an arrival the story shows."
    )
