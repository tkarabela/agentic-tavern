"""Asks (TASK-022): the list of what each NPC has asked for, demanded or offered, and what came of it.

NPCs in short games kept putting demands that had already been answered or refused; telling the director not to did
nothing. Shown its own list and ``prompts.ACTOR_NO_REPEAT`` on every turn, an actor repeated about half as often in
an offline replay (EXP-045); the director is shown every character's list too.

One planner call every ``ASKS_EVERY`` turns brings the lists up to date, after the turn's prose, so it never delays
it. Since TASK-084 the turn only queues it (``queue``, ``game.asks_due``) and the record lane makes it
(``run_queued``), beside the chronicler: its inputs are the turn as committed, as before, and the next action waits
for the lane, so the next turn reads the same list. A failed build shows in its step, as before. It is given the lists as last built and the turn log (the player's inputs and the ledger's events) of the turns
since, so its prompt does not grow with the game (TASK-064); the first build reads the whole log. A failed call shows in its step, keeps the list there is and
never fails the turn; the next try waits ``RETRY_AFTER`` turns."""

import contextlib
from typing import TYPE_CHECKING

from agentic_tavern.game import prompts as P
from agentic_tavern.game.budget import planner_budget
from agentic_tavern.game.enums import StepKind
from agentic_tavern.game.ids import cast, resolve_one
from agentic_tavern.game.llm_schemas import AsksList
from agentic_tavern.game.state import AskItem
from agentic_tavern.game.steps import AsksStep
from agentic_tavern.game.transcript import step

if TYPE_CHECKING:
    from agentic_tavern.game.context import TurnContext
    from agentic_tavern.game.state import GameState

    from . import Turn

ASKS_EVERY = 4  # turns between builds of the list
RETRY_AFTER = 2  # turns to wait after a failed build
MAX_ITEMS = 6  # items kept per character


def due(game: GameState) -> bool:
    """A list never built is due on the first turn there is a character to keep it for; then every ``ASKS_EVERY``
    turns, and not within ``RETRY_AFTER`` turns of a failed build."""
    if not cast(game):
        return False
    if game.asks_failed_turn >= 0 and game.turn - game.asks_failed_turn < RETRY_AFTER:
        return False
    return game.asks_turn < 0 or game.turn - game.asks_turn >= ASKS_EVERY


def kept(game: GameState, res: AsksList) -> tuple[dict[str, list[AskItem]], list[str]]:
    """The answer's lists of known characters (never the player), at most ``MAX_ITEMS`` each, and the ids it gave
    that are nobody in the cast."""
    out: dict[str, list[AskItem]] = {}
    dropped = []
    for ch in res.characters:
        cid = resolve_one(game, ch.id, allow_player=False)
        if cid is None:
            dropped.append(ch.id)
            continue
        items = out.setdefault(cid, [])
        items += [AskItem(**i.model_dump()) for i in ch.items if i.what.strip()]
        del items[MAX_ITEMS:]
    return {cid: items for cid, items in out.items() if items}, dropped


async def build(game: GameState, ctx: TurnContext) -> None:
    """Bring ``game.asks`` up to date from the lists and the turns since ``game.asks_turn``. Raises if the call fails
    (after recording it in the step); a failed build leaves ``asks_turn``, so its turns are read at the next one."""
    async with step(game, StepKind.ASKS) as st:
        data = AsksStep(upto=game.turn, since=game.asks_turn)
        st.data = data.model_dump()
        system = P.system(game, P.ASKS_SYSTEM)
        try:
            res = await ctx.planner.structured(
                stage="asks",
                label="asks list",
                system=system,
                user=P.asks_user(game, planner_budget(ctx, "asks", system, AsksList)),
                output=AsksList,
                trace=st.calls,
                temperature=0.2,
                session=game.game_id,
            )
        except Exception as exc:
            game.asks_failed_turn = game.turn
            data.error = f"{type(exc).__name__}: {exc}"[:500]
            st.data = data.model_dump()
            raise
        game.asks, data.dropped_ids = kept(game, res)
        game.asks_turn = game.turn
        data.asks = game.asks
        st.data = data.model_dump()
        n = sum(len(items) for items in game.asks.values())
        st.summary = f"{n} point(s) for {len(game.asks)} character(s)" + (
            f" · left out unknown id(s): {', '.join(data.dropped_ids)}" if data.dropped_ids else ""
        )
    game.touch()


async def queue(game: GameState, ctx: TurnContext, turn: Turn) -> None:  # noqa: ARG001 - a stage
    """TASK-084: the turn's stage: when a build is due, queue it for the record lane."""
    if due(game):
        game.asks_due = True


async def run_queued(game: GameState, ctx: TurnContext) -> None:
    """TASK-084: the record lane's part: the queued build, as ``run`` makes it. Never raises."""
    if not game.asks_due:
        return
    try:
        with contextlib.suppress(Exception):  # recorded in the step; the list built before stays
            await build(game, ctx)
    finally:
        game.asks_due = False


async def run(game: GameState, ctx: TurnContext, turn: Turn) -> None:  # noqa: ARG001 - the uniform stage signature
    """A failed build shows in its step and never fails the turn."""
    if due(game):
        # recorded in the step; the list built before stays
        with contextlib.suppress(Exception):
            await build(game, ctx)
