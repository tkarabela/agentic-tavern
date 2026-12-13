"""Character ids from what the models write: an id, a full or first name, or the player under any of their names.

The cast is the card's characters (``base.characters``) followed by the people the story introduced
(``GameWorld.extras``, 0.4.1): a named newcomer is registered with an id of their own rather than filed under a card
character's."""

import re
from typing import TYPE_CHECKING

from agentic_tavern.models import PLAYER_ID, CastRole, CharacterRecord
from agentic_tavern.util import unique_id

from .state import NPCRuntime

if TYPE_CHECKING:
    from collections.abc import Sequence

    from .llm_schemas import NewPerson
    from .state import GameState

# "a guard", "the archivist": a passer-by stays a label in the beat sheet, never a registered person
_LABEL = re.compile(r"^(a|an|the|some|someone|somebody|one)\b", re.IGNORECASE)


def cast(game: GameState) -> list[CharacterRecord]:
    """Everyone with a character id but the player: the card's characters, then the people introduced in play."""
    return [*game.base.characters, *game.extras]


def is_adhoc(c: CharacterRecord) -> bool:
    """Introduced in play and not (yet) an actor: the adjudicator voices them."""
    return c.role == CastRole.MENTIONED


# a promoted newcomer who has not acted since this many turns before the chapter began leaves the profiles
PROFILE_ACTIVE_TURNS = 20


def waiting_ids(game: GameState) -> set[str]:
    """TASK-116.3: the people the player added (``/add-character``) who have not entered the story yet: never
    present, never seen anywhere, never in an entry's audience or speakers, never acting or speaking."""
    added = {
        cid
        for cid, rt in game.npc_state.items()
        if rt.added_turn >= 0 and rt.last_spoke_turn < 0 and not rt.seen_turns
    }
    if not added:
        return added
    added -= {*game.scene.present_character_ids, *game.last_seen}
    for e in game.transcript:
        if not added:
            break
        added -= {*e.audience, *e.speaker_ids, e.speaker_id}
    return added


def profiled(game: GameState) -> list[CharacterRecord]:
    """The characters whose full profiles the director and the writer are shown: the card's (but name-only ones),
    and the people promoted to actors who are present or acted since ``PROFILE_ACTIVE_TURNS`` before the chapter
    began. The set is fixed for a chapter but for someone who acts or enters again, so the prompts stay cacheable
    while a long game's list of promoted people stops growing."""
    since = game.chapter_start_turn - PROFILE_ACTIVE_TURNS
    present = set(game.scene.present_character_ids)
    waiting = waiting_ids(
        game
    )  # TASK-116.3: the director sees them apart; the writer not until they enter
    return [
        *(c for c in game.base.characters if not is_adhoc(c)),
        *(
            c
            for c in game.extras
            if not is_adhoc(c)
            and c.id not in waiting
            and (
                c.id in present
                or ((rt := game.npc_state.get(c.id)) is not None and rt.last_spoke_turn >= since)
            )
        ),
    ]


def _player(game: GameState, key: str) -> bool:
    return key in (PLAYER_ID, game.player.name.lower(), "user", "{{user}}")


def _exact(game: GameState, key: str) -> str | None:
    """The id of the character whose id or full name is ``key`` (lowercase)."""
    for c in cast(game):
        if key in (c.id, c.name.strip().lower()):
            return c.id
    return None


def resolve_one(game: GameState, raw: str, *, allow_player: bool = True) -> str | None:
    key = (raw or "").strip().lower()
    if not key:
        return None
    if _player(game, key):
        return PLAYER_ID if allow_player else None
    if cid := _exact(game, key):
        return cid
    # a first name only when nobody else in the cast shares it ("Tommy" is not Tommy Doyle once a Tommy Pruett exists)
    by_first = [
        c.id for c in cast(game) if c.name.strip() and c.name.strip().lower().split()[0] == key
    ]
    return by_first[0] if len(by_first) == 1 else None


def resolve(game: GameState, ids: list[str], *, allow_player: bool = True) -> list[str]:
    out = []
    for raw in ids:
        cid = resolve_one(game, raw, allow_player=allow_player)
        if cid and cid not in out:
            out.append(cid)
    return out


def register(game: GameState, name: str, note: str = "") -> str | None:
    """The id of ``name``, a person the story introduced: theirs if they have one (by id or full name, never by a
    shared first name), else a new ad-hoc character's. None for the player, an empty name or an unnamed label."""
    name = " ".join((name or "").split())
    key = name.lower()
    if not name or _player(game, key) or _LABEL.match(name):
        return None
    if cid := _exact(game, key):
        return cid
    cid = unique_id(name, {c.id for c in cast(game)}, fallback="npc")
    game.extras.append(
        CharacterRecord(
            id=cid,
            name=name,
            summary=note.strip(),
            source_card_id=game.card_id,
            role=CastRole.MENTIONED,
        )
    )
    game.npc_state.setdefault(cid, NPCRuntime())
    game.knowledge.setdefault(cid, [])
    return cid


def register_all(game: GameState, people: Sequence[NewPerson]) -> list[str]:
    """Register the ``new_people`` a model listed; the ids of those who were not in the cast before."""
    known = {c.id for c in cast(game)}
    out = []
    for p in people:
        cid = register(game, p.name, p.note)
        if cid and cid not in known and cid not in out:
            out.append(cid)
    return out
