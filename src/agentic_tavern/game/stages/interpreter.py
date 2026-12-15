"""Interpreter: what the player's input means in the story (speech, actions, proposed events, OOC requests) and what
each present NPC perceives of it."""

from typing import TYPE_CHECKING

from agentic_tavern.game import prompts as P
from agentic_tavern.game import time_labels as T
from agentic_tavern.game import writer as W
from agentic_tavern.game.enums import Feasibility, OOCRequest, StepKind
from agentic_tavern.game.ids import register_all, resolve
from agentic_tavern.game.knowledge import perceived_by
from agentic_tavern.game.llm_schemas import PlayerAction
from agentic_tavern.game.transcript import step, touch
from agentic_tavern.game.world import releases_hold, set_pending
from agentic_tavern.models import PLAYER_ID

if TYPE_CHECKING:
    from agentic_tavern.game.context import TurnContext
    from agentic_tavern.game.state import Entry, GameState

    from . import Turn

OOC_NOTES_LIMIT = 5
# TASK-110: the requests a remark that asks to skip to a later time is filed under in its place
SKIP_FILED_AS = (OOCRequest.END_SCENE, OOCRequest.STEER)


def refile_skip(action: PlayerAction) -> str:
    """TASK-110: a remark the interpreter filed as the scene's end or a steer that asks to skip ahead to a later time
    ('((end the scene, skip to the night before release))') is the player's skip: it is filed so, and the skip closes
    the scene as the skip's own note says. Filed as end_scene, the turn was no skip: the clock held its step to an
    hour and the adjudicator was never asked for the skip (12 such remarks in the archive; SOLSTICE T44, T49, T96 and
    both of TASK-109's T45 forks lost it). The chapter's end keeps its own: the chapter's skip is the arc planner's
    time_skip. What the remark was filed as, else ''.

    TASK-113: so is a skip to a place or a moment, which names no time ('skip to the loading stone', 'skip along the
    trail until we find where it ends'). Filed as a steer it was a 4-minute step in the scene as it stood; filed as
    the scene's end, the scene closed where it was: 12 of the 23 such remarks in EXP-123's three games were lost so,
    while the same words filed as the skip landed. A skip that goes nowhere ('skip the small talk') stays a steer."""
    if action.ooc_request in SKIP_FILED_AS and (
        T.asks_skip(action.ooc_note) or T.asks_skip_to(action.ooc_note)
    ):
        filed = str(action.ooc_request)
        action.ooc_request = OOCRequest.SKIP_TIME
        return filed
    return ""


def _npcs_present(game: GameState) -> list[str]:
    chars = P.characters(game)
    return [c for c in game.scene.present_character_ids if c in chars]


def _record_perceptions(game: GameState, entry: Entry, action: PlayerAction) -> None:
    """What each present NPC perceived of the player's input; the raw text stays for the player and omniscient roles."""
    entry.perceived = {
        cid: seen for cid in _npcs_present(game) if (seen := perceived_by(action, cid))
    }
    entry.audience = [*entry.perceived, PLAYER_ID]
    touch(game, entry)


async def run(game: GameState, ctx: TurnContext, turn: Turn) -> None:
    async with step(game, StepKind.INTERPRETER) as st:
        action = await ctx.planner.structured(
            stage="interpreter",
            label="interpret player input",
            system=P.system(game, P.INTERPRETER_SYSTEM),
            user=P.interpreter_user(game, turn.text),
            output=PlayerAction,
            trace=st.calls,
            temperature=0.3,
            require=("summary",),
            session=game.game_id,
        )
        introduced = register_all(game, action.new_people)
        action.addressed_character_ids = resolve(
            game, action.addressed_character_ids, allow_player=False
        )
        action.target_ids = resolve(game, action.target_ids, allow_player=False)
        action.private_to_ids = resolve(game, action.private_to_ids, allow_player=False)
        _record_perceptions(game, turn.player_entry, action)
        if action.ooc_request != OOCRequest.NONE and not action.ooc_note:
            action.ooc_note = (
                " ".join(m.group(0) for m in W.OOC_PATTERN.finditer(turn.text)) or turn.text
            )
        refiled = refile_skip(action)
        set_pending(game, action)  # TASK-004: the player's open acts
        released = releases_hold(game, action)
        if released:
            game.ooc_hold, game.ooc_hold_turn = "", 0
        if action.ooc_request == OOCRequest.STEER and action.ooc_note and action.ooc_hold:
            # a held moment lasts until the player moves on, not until the scene ends (TASK-020)
            game.ooc_hold, game.ooc_hold_turn = action.ooc_note.strip(), game.turn
        elif action.ooc_request == OOCRequest.STEER and action.ooc_note:
            if action.ooc_for_now:
                game.ooc_scene_notes = [*game.ooc_scene_notes, action.ooc_note.strip()][
                    -OOC_NOTES_LIMIT:
                ]
            else:
                game.ooc_notes = [*game.ooc_notes, action.ooc_note.strip()][-OOC_NOTES_LIMIT:]
        flagged = [e for e in action.proposed_events if e.feasibility != Feasibility.OK]
        st.summary = f"{action.materiality} · {action.summary}" + (
            f" · {len(flagged)} questionable/impossible" if flagged else ""
        )
        if action.ooc_request != OOCRequest.NONE:
            st.summary += f" · OOC {action.ooc_request}: {action.ooc_note}"
            if refiled:
                st.summary += f" (read as a skip in code; the model filed {refiled})"
        if game.ooc_hold and game.ooc_hold_turn == game.turn:
            st.summary += " · the moment is held"
        elif released:
            st.summary += " · the held moment is released"
        if game.pending_acts:
            st.summary += f" · open acts: {len(game.pending_acts)}"
        if introduced:
            st.summary += f" · introduced: {', '.join(P.name_of(game, c) for c in introduced)}"
        st.data = action.model_dump()
    turn.action = action
