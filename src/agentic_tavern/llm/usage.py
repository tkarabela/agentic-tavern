"""A game's token usage, totalled per stage and per model from its LLM calls (TASK-050).

Every attempt counts, failed ones too: a provider bills the tokens of an answer the engine refused. Calls answered
from a recording (``replayed``: a fork's earlier turns) were not made by this game and are counted apart. A call whose
server reported no usage adds to ``unreported`` and to no token total.
"""

from typing import TYPE_CHECKING

from pydantic import BaseModel, ConfigDict

if TYPE_CHECKING:
    from collections.abc import Iterable

    from .trace import LLMCall


class UsageRow(BaseModel):
    """The totals of a set of calls: one stage, one model, or the whole game."""

    model_config = ConfigDict(json_schema_serialization_defaults_required=True)

    key: str  # the stage, or "<model> @ <host>"
    calls: int = 0  # attempts, retries included
    failed: int = 0  # attempts that did not give the answer used (retried, or the step failed)
    unreported: int = 0  # calls whose server reported no token counts
    prompt_tokens: int = 0
    cached_tokens: int = 0  # part of prompt_tokens, served from the provider's prefix cache
    completion_tokens: int = 0
    reasoning_tokens: int = 0  # part of completion_tokens
    reasoning_estimated: int = 0  # calls whose reasoning count was estimated from its text
    latency_s: float = 0.0
    models: list[str] = []  # per stage: the models that served it; per model: the stages it served


class GameUsage(BaseModel):
    model_config = ConfigDict(json_schema_serialization_defaults_required=True)

    total: UsageRow
    stages: list[UsageRow]  # in the order the stages first ran
    models: list[UsageRow]  # in the order the models were first used
    replayed: int = 0  # calls answered from a recording, in none of the totals


def model_key(call: LLMCall) -> str:
    """The model a call asked for, and where: two endpoints serving one name are two models."""
    return f"{call.model or '?'} @ {call.host}" if call.host else call.model or "?"


def _add(row: UsageRow, call: LLMCall, other: str) -> None:
    row.calls += 1
    row.failed += 0 if call.ok else 1
    if call.prompt_tokens is None and call.completion_tokens is None:
        row.unreported += 1
    row.prompt_tokens += call.prompt_tokens or 0
    row.cached_tokens += call.cached_tokens or 0
    row.completion_tokens += call.completion_tokens or 0
    row.reasoning_tokens += call.reasoning_tokens or 0
    row.reasoning_estimated += 1 if call.reasoning_estimated else 0
    row.latency_s = round(row.latency_s + call.latency_s, 2)
    if other not in row.models:
        row.models.append(other)


def tally(calls: Iterable[LLMCall]) -> GameUsage:
    total = UsageRow(key="total")
    stages: dict[str, UsageRow] = {}
    models: dict[str, UsageRow] = {}
    replayed = 0
    for call in calls:
        if call.replayed:
            replayed += 1
            continue
        model = model_key(call)
        _add(total, call, model)
        _add(stages.setdefault(call.stage, UsageRow(key=call.stage)), call, model)
        _add(models.setdefault(model, UsageRow(key=model)), call, call.stage)
    total.models = []
    return GameUsage(
        total=total, stages=list(stages.values()), models=list(models.values()), replayed=replayed
    )
