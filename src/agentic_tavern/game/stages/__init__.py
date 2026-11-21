"""The stages of a player turn, in order: interpreter, director, scheduler, actors, adjudicator, commit, (writer,)
validate, promote, asks. Each is ``run(game, ctx, turn)``: it reads what the earlier stages put in ``turn``, records its step, and
fills its own fields. ``game.turn.run_turn`` runs them."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from agentic_tavern.game.llm_schemas import ActorProposal, Adjudication, PlayerAction
from agentic_tavern.game.state import Entry, GameState

if TYPE_CHECKING:
    from agentic_tavern.game.context import TurnContext


@dataclass
class Turn:
    """One player turn as the stages work it out; each field names the stage that fills it."""

    text: str  # what the player typed
    first: int  # where the turn starts in the transcript (for Validate's prompt-cut report)
    player_entry: Entry
    action: PlayerAction = field(default_factory=PlayerAction)  # interpreter
    urgent: set[str] = field(default_factory=set)  # director: NPCs it wants to act now
    exits: list[str] = field(default_factory=list)  # director: NPCs it wants to leave
    picked: list[str] = field(default_factory=list)  # scheduler
    proposals: dict[str, ActorProposal] = field(default_factory=dict)  # actors
    res: Adjudication = field(default_factory=Adjudication)  # adjudicator
    warnings: list[str] = field(default_factory=list)  # writer: for Validate


Stage = Callable[[GameState, "TurnContext", Turn], Awaitable[None]]
