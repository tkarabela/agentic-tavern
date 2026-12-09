"""TASK-093: the card's unseen cast. The card's characters who have not yet entered the story: never present, never
acting, and named in the prose on fewer than ``NAMED_TURNS`` turns. A reading for the pilot's question whether a
card's cast enters (EXP-120, G2); no stage reads it. TASK-093's call that gave them a way in at a close was measured
and left out: 0.6.3's arc planner already plans them in, and in play it brought them in no more often."""

import re
from typing import TYPE_CHECKING

from .enums import PROSE_KINDS
from .ids import is_adhoc

if TYPE_CHECKING:
    from agentic_tavern.models import CharacterRecord

    from .state import GameState

NAME_WORD_MIN = 3  # a shorter word of a name ("Al", "Mr") finds too many lines
# a character the prose has named on this many turns is in the story already, by phone, radio or report (TASK-093
# rung 1a: Solstice's Bae on the phone from turn 0, Leo's Tommy the missing man of the case, Katya-088's Smirnov on
# the radio); a voice on a phone or a radio is in no entry's audience or speakers
NAMED_TURNS = 3


def name_words(name: str) -> list[str]:
    """The words of a name that find it in a text ('Lucille "Lou" Fontaine': Lucille, Lou, Fontaine)."""
    return [
        w
        for w in re.findall(r"[^\W\d_][\w'-]+", name)
        if len(w) >= NAME_WORD_MIN and w[0].isupper()
    ]


def names(text: str, name: str) -> bool:
    """``text`` names the character by a word of ``name``."""
    return any(re.search(rf"\b{re.escape(w)}\b", text) for w in name_words(name))


def entered(game: GameState) -> set[str]:
    """The ids of everyone who has been on stage: present in the scene now or when a scene was written (an entry's
    audience), named as speaking or acting in an entry, last seen in a place, or recorded as having spoken."""
    ids = set(game.scene.present_character_ids) | set(game.last_seen)
    for e in game.transcript:
        ids.update(e.audience)
        ids.update(e.speaker_ids)
        if e.speaker_id:
            ids.add(e.speaker_id)
    ids.update(
        cid for cid, rt in game.npc_state.items() if rt.last_spoke_turn >= 0 or rt.seen_turns
    )
    return ids


def named_turns(game: GameState, c: CharacterRecord) -> int:
    """The turns whose prose names ``c``."""
    return len(
        {
            e.turn
            for e in game.transcript
            if e.kind in PROSE_KINDS and e.text and names(e.text, c.name)
        }
    )


def unseen(game: GameState) -> list[CharacterRecord]:
    """The card's characters with a full record (not name-only) who have never acted, never been present and been
    named in the prose on fewer than ``NAMED_TURNS`` turns, in the card's order. People made in play are not the
    card's cast and are never listed."""
    on_stage = entered(game)
    return [
        c
        for c in game.base.characters
        if not is_adhoc(c) and c.id not in on_stage and named_turns(game, c) < NAMED_TURNS
    ]
