"""The record lane (TASK-055.1, RES-006 §4.2): record work that no prose waits for, run off the turn's critical path.

When a commit closes a scene with ``[memory] consolidation`` on, the scene is queued in ``game.record_due``. After the
turn is over (its prose shown, the game no longer busy) ``sessions`` runs the queue in the background, while the
player reads; the next action waits for it (``GameSessions._spawn``), so the next turn's first call never runs
beside it. An engine replay runs it at the same point, after each action. Its calls are traced in steps of the
closing turn, like any call, and what it writes is a log in the save keyed by the scene and its events, so undo,
swipes and forks, which restore whole states, cut it at their turn with no code of their own. A queue left by a
stopped server, or copied into a fork, runs before that game's next action.

A failed call shows in its step and leaves today's behaviour (RES-006 rule 8). TASK-056 adds its chronicler here.
"""

from typing import TYPE_CHECKING

from . import memory as M

if TYPE_CHECKING:
    from .context import TurnContext
    from .state import GameState


def queue_scene(game: GameState, ctx: TurnContext, scene: int) -> None:
    """At the commit that closes ``scene``: queue its record work, if there is any to do."""
    if ctx.memory.consolidation and scene not in game.record_due:
        game.record_due.append(scene)


def pending(game: GameState) -> bool:
    return bool(game.record_due)


async def run_pending(game: GameState, ctx: TurnContext) -> None:
    """Run the queued record work, oldest scene first. Never raises: each scene's calls record their own failures."""
    while game.record_due:
        scene = game.record_due[0]
        if ctx.memory.consolidation:
            await M.consolidate_scene(game, ctx, scene)
        game.record_due.pop(0)
        game.current_step = ""
        game.touch()
