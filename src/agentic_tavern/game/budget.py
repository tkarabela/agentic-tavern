"""Token budgets for prompts (roadmap phase 0; devel/docs/long-horizon.md §6.2).

Two layers keep a prompt bounded however long the game runs:

- **Ceilings.** Sections that would otherwise grow with the game (the chapter history, the thread list, the people
  introduced in play, promoted newcomers' profiles) keep their newest items within a fixed number of tokens, and say
  how many older ones they leave out. They change only when a scene or chapter closes or a thread changes status, so
  a server's prompt cache keeps matching.
- **A per-role budget.** A prompt built from ``Section`` s is fitted to the role's budget (``[game]
  planner_prompt_tokens`` / ``writer_prompt_tokens``; by default the model's context less what the answer and a
  retry need). Over budget, the trimmable sections give up their oldest items, lowest priority first, each down to its
  minimum. Under budget the prompt is exactly what it would be without one.

Token counts are estimates: 4 characters per token (measured on the 0.4.2 games: 4.06 for DeepSeek, 4.16 for Gemma).
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING

from agentic_tavern.llm.client import JSON_NUDGE, schema_hint, structured_max_tokens
from agentic_tavern.llm.context import CHARS_PER_TOKEN

if TYPE_CHECKING:
    from pydantic import BaseModel

    from agentic_tavern.game.context import TurnContext
    from agentic_tavern.llm.client import LLMClient

# held back from an automatic budget for a retry, which shows the model its earlier answer and the problems found
RETRY_RESERVE = 2000
MIN_BUDGET = 2000  # an automatic budget never goes below this (a tiny context fails loudly instead)


def tokens(text: str) -> int:
    return -(-len(text) // CHARS_PER_TOKEN)


def drop_oldest(items: Sequence[str], ceiling: int, *, keep: int = 0, chunk: int = 1) -> int:
    """How many of ``items`` (oldest first) to leave out so the rest fit ``ceiling`` tokens: whole chunks of
    ``chunk``, never below ``keep`` items (which may then exceed the ceiling)."""
    sizes = [tokens(i) + 1 for i in items]  # + the line break
    total, dropped = sum(sizes), 0
    while total > ceiling and len(items) - dropped > keep:
        step = min(chunk, len(items) - dropped - keep)
        total -= sum(sizes[dropped : dropped + step])
        dropped += step
    return dropped


@dataclass
class Section:
    """A part of a prompt: ``head``, then ``items`` one per line (oldest first), then ``tail``.

    A section with ``priority`` 0 is never trimmed. Trimming leaves out the oldest items not ``pinned``, ``chunk`` at
    a time, keeping at least ``keep`` of them; ``omitted(n)`` is the line that then stands first."""

    head: str
    items: Sequence[str] = ()
    tail: str = ""
    priority: int = 0  # 0: fixed; among trimmable sections the lowest number gives way first
    keep: int = 0
    chunk: int = 1
    omitted: Callable[[int], str] | None = None
    left_out: int = 0  # items already left out before any trimming (counted in ``omitted``)
    empty: str = ""  # the body when there are no items
    vanish: bool = False  # with no items left, the whole section (head and tail) is left out
    pinned: Sequence[bool] = ()  # per item: never left out (default: none is)
    dropped: int = 0  # how many of the droppable items, oldest first, are left out

    def _droppable(self) -> list[int]:
        return [i for i in range(len(self.items)) if not (i < len(self.pinned) and self.pinned[i])]

    def render(self) -> str:
        gone = set(self._droppable()[: self.dropped])
        lines = [x for i, x in enumerate(self.items) if i not in gone]
        if self.vanish and not lines:
            return ""
        if (n := len(gone) + self.left_out) and self.omitted:
            lines.insert(0, self.omitted(n))
        body = "\n".join(lines) or self.empty
        return f"{self.head}{body}{self.tail}"

    def room(self) -> int:
        """How many more items trimming may leave out."""
        return max(0, len(self._droppable()) - self.dropped - self.keep) if self.priority else 0


def fit(sections: Sequence[Section], budget: int = 0) -> str:
    """The sections joined, trimmed to ``budget`` tokens (0: no budget). What cannot be trimmed stays: a prompt whose
    fixed part alone is over budget is sent as small as it gets."""
    if budget > 0:
        over = sum(tokens(s.render()) for s in sections) - budget
        for s in sorted((s for s in sections if s.priority), key=lambda s: s.priority):
            while over > 0 and (room := s.room()):
                before = tokens(s.render())
                s.dropped += min(s.chunk, room)
                over -= before - tokens(s.render())
            if over <= 0:
                break
    return "".join(s.render() for s in sections)


def role_budget(
    client: LLMClient,
    stage: str,
    setting: int,
    *,
    max_tokens: int,
    fixed: str = "",
    reserve: int = RETRY_RESERVE,
) -> int:
    """The tokens ``stage``'s fitted part may take: ``setting`` (``[game] *_prompt_tokens``) when positive, no
    budget (0) when negative, and by default (0) the model's context less the answer's ``max_tokens`` (after the
    per-role overrides) and ``reserve``, or no budget when the context is unknown. ``fixed``: the part of the prompt
    that is not fitted (the system prompt), which comes off the budget."""
    if setting < 0:
        return 0
    if setting > 0:
        total = setting
    else:
        ctx = getattr(client, "context", None)  # test doubles have none
        if ctx is None or ctx.tokens <= 0:
            return 0
        answer = client.params(stage, 0.0, max_tokens)["max_tokens"]
        total = max(MIN_BUDGET, ctx.tokens - answer - reserve)
    return max(1, total - tokens(fixed))


def planner_budget(ctx: TurnContext, stage: str, system: str, output: type[BaseModel]) -> int:
    """The token budget of a structured planner call's user message: ``role_budget`` less the system prompt, the
    schema and the closing nudge the client adds (``LLMClient.structured``)."""
    context = getattr(ctx.planner, "context", None)  # test doubles have none
    return role_budget(
        ctx.planner,
        stage,
        ctx.game.planner_prompt_tokens,
        max_tokens=structured_max_tokens(context.tokens if context else None),
        fixed=f"{system}{schema_hint(output)}{JSON_NUDGE}",
    )
