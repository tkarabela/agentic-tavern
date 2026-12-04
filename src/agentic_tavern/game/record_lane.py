"""The record lane (TASK-055.1, RES-006 §4.2): record work that no prose waits for, run off the turn's critical path.

When a commit closes a scene with ``[memory] consolidation`` on (or ``[facts]`` on at scene cadence), the scene is
queued in ``game.record_due``; with ``[facts]`` on at turn cadence, every commit queues its turn in
``game.facts_due`` (TASK-056), and with ``[facts]`` on the opening and each promotion queue their seed events there
(TASK-062). After the turn is over (its prose shown, the continuity review's strikes made, the game
no longer busy) ``sessions`` runs the queues in the background, while the player reads; the next action waits for
them (``GameSessions._spawn``), so the next turn's first call never runs beside them. An engine replay runs them at
the same point, after each action. Their calls are traced in steps of the turn, like any call, and what they write is
a log in the save keyed by the scene or the turn and its events, so undo, swipes and forks, which restore whole
states, cut it at their turn with no code of their own. A queue left by a stopped server, or copied into a fork, runs
before that game's next action.

TASK-072: with ``[facts] close = "scene"``, each closed scene's facts that ended are asked for after its facts are
read: at turn cadence as a ``c<scene>`` key in ``game.facts_due``, after the closing turn's; at scene cadence after
the scene's own call, in the scene queue.

A failed call shows in its step and leaves today's behaviour (RES-006 rule 8). The queues are independent and run
side by side: the memories of each closed scene (``memory``), the facts of each turn or scene, in order (``facts``),
and since TASK-084 the asks list when a build is due (``stages.asks``), which ran after the prose before.
"""

import asyncio
import contextlib
from typing import TYPE_CHECKING

from . import facts as F
from . import memory as M
from .stages import asks as A

if TYPE_CHECKING:
    from collections.abc import Awaitable

    from .context import TurnContext
    from .state import GameState


def _scene_facts(ctx: TurnContext) -> bool:
    return ctx.facts.enabled and ctx.facts.cadence == "scene"


def _closes(ctx: TurnContext) -> bool:
    return ctx.facts.enabled and ctx.facts.close == "scene"


def queue_scene(game: GameState, ctx: TurnContext, scene: int) -> None:
    """At the commit that closes ``scene``, after its turn's facts were queued: queue its record work, if there is any
    to do."""
    if (ctx.memory.consolidation or _scene_facts(ctx)) and scene not in game.record_due:
        game.record_due.append(scene)
    if _closes(ctx) and not _scene_facts(ctx) and (key := f"c{scene}") not in game.facts_due:
        game.facts_due.append(key)


def queue_turn(game: GameState, ctx: TurnContext) -> None:
    """At a turn's commit: queue its facts (``[facts] cadence = "turn"``), ahead of the backstory of a character
    promoted during the turn, whose seed events the ledger has after the turn's. A game whose seed events were never
    queued (a save from before TASK-062, or one played with facts off until now) gets them first, once."""
    if not ctx.facts.enabled:
        return
    due = game.facts_due
    key = f"t{game.turn}"
    if ctx.facts.cadence == "turn" and key not in due:
        at = len(due)
        while at and due[at - 1].startswith("b:"):
            at -= 1
        due.insert(at, key)
    if not game.seed_facts_queued:
        due[:0] = [k for k in (F.OPENING, *(f"b:{c}" for c in F.promoted(game))) if k not in due]
        game.seed_facts_queued = True


def queue_seed(game: GameState, ctx: TurnContext, key: str) -> None:
    """At the opening (``facts.OPENING``) or a promotion (``b:<cid>``): queue the seed events' facts (TASK-062)."""
    if not ctx.facts.enabled:
        return
    if key not in game.facts_due:
        game.facts_due.append(key)
    if key == F.OPENING:
        game.seed_facts_queued = True


def pending(game: GameState) -> bool:
    return bool(game.record_due or game.facts_due or game.asks_due)


async def _quiet(work: Awaitable[None]) -> None:
    """Await ``work``; a failure is already recorded in its step."""
    with contextlib.suppress(Exception):
        await work


async def _turns(game: GameState, ctx: TurnContext) -> None:
    while game.facts_due:
        key = game.facts_due[0]
        if key.startswith("c"):
            if _closes(ctx):
                await _quiet(F.close(game, ctx, int(key[1:])))
        elif ctx.facts.enabled:
            await _quiet(F.chronicle(game, ctx, F.unit_for(game, key)))
        game.facts_due.pop(0)


async def _scene_facts_then_close(game: GameState, ctx: TurnContext, scene: int) -> None:
    await _quiet(F.chronicle(game, ctx, F.scene_unit(game, scene)))
    if _closes(ctx):
        await _quiet(F.close(game, ctx, scene))


async def _scenes(game: GameState, ctx: TurnContext) -> None:
    while game.record_due:
        scene = game.record_due[0]
        work = []
        if ctx.memory.consolidation:
            work.append(M.consolidate_scene(game, ctx, scene))
        if _scene_facts(ctx):
            work.append(_scene_facts_then_close(game, ctx, scene))
        await asyncio.gather(*work)
        game.record_due.pop(0)
        game.current_step = ""
        game.touch()


async def run_pending(game: GameState, ctx: TurnContext) -> None:
    """Run the queued record work, oldest first in each queue. Never raises: each call records its own failure."""
    if not pending(game):
        return
    await asyncio.gather(_turns(game, ctx), _scenes(game, ctx), A.run_queued(game, ctx))
    game.current_step = ""
    game.touch()
