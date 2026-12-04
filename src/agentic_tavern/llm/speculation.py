"""Calls made ahead (TASK-084): the next turn's first calls, sent while the record lane still runs.

A new action waits for the record lane of the turn before it (``game.sessions``), because the lane writes what the
next turn reads (facts, memories, the asks list). Its first stages (the interpreter, the director) may not read any of
it. So while the lane runs, ``game.turn.speculate`` plays those stages on a copy of the game, with a ``Speculation``
recording each request it sends and the answer's future (``recording``). The real turn then runs as before, in order,
after the lane and the undo snapshot, with the same ``Speculation`` serving (``serving``): a request equal to one
sent ahead, field for field, takes that answer (waiting for it if it is still out) instead of being sent again. Any
other request is sent as usual. So the real turn's requests are what they would have been, and an answer is never
taken for a request that differs: play does not change. A stage that does read what the lane wrote only loses the
time it would have saved (and the call made ahead is wasted).

Once the real turn starts (``close``), nothing more is sent ahead: a call the copy has not sent yet is refused
(``ClosedError``), so the real turn and the copy never send the same call twice in a row. Only whole completions are made
ahead (no stream: the writer streams and is not a first stage).
"""

from __future__ import annotations

import asyncio
import contextlib
import contextvars
import json
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from .trace import LLMCall

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Iterator

_RECORDING: contextvars.ContextVar[Speculation | None] = contextvars.ContextVar(
    "speculation_recording", default=None
)
_SERVING: contextvars.ContextVar[Speculation | None] = contextvars.ContextVar(
    "speculation_serving", default=None
)


class ClosedError(RuntimeError):
    """The real turn has started: the copy sends nothing more."""


def key(request: dict[str, Any]) -> str:
    """A request as sent, in one string: two requests are the same call exactly when their keys are equal."""
    return json.dumps(request, sort_keys=True, ensure_ascii=False, default=repr)


@dataclass
class _Ahead:
    call: LLMCall  # the copy's record of it
    answer: asyncio.Future


@dataclass
class Speculation:
    """One action's calls made ahead. ``turn``: the turn the copy plays (a replay's cassette is bound to it)."""

    turn: int = 0
    closed: bool = False
    sent: int = 0
    taken: int = 0
    stages_taken: list[str] = field(default_factory=list)
    task: asyncio.Task | None = None  # the copy's, cancelled when the action is over
    _ahead: dict[str, list[_Ahead]] = field(default_factory=dict)

    @contextlib.contextmanager
    def recording(self) -> Iterator[None]:
        """Within: the copy's calls are made ahead (``send``) and kept for the real turn."""
        token = _RECORDING.set(self)
        try:
            yield
        finally:
            _RECORDING.reset(token)

    @contextlib.contextmanager
    def serving(self) -> Iterator[None]:
        """Within: the real turn's calls take an answer made ahead when their request is the same."""
        token = _SERVING.set(self)
        try:
            yield
        finally:
            _SERVING.reset(token)

    def close(self) -> None:
        """The real turn starts: no more calls ahead. Answers already out stay, to be taken."""
        self.closed = True

    def discard(self) -> None:
        """Forget the answers not taken (the action is over)."""
        for items in self._ahead.values():
            for item in items:
                if not item.answer.done():
                    item.answer.cancel()
                elif not item.answer.cancelled():
                    item.answer.exception()  # retrieved, so a failed call ahead is not reported as unhandled
        self._ahead.clear()
        if self.task is not None and not self.task.done():
            self.task.cancel()

    async def ahead(
        self, call: LLMCall, request: dict[str, Any], send: Callable[[], Awaitable[Any]]
    ) -> Any:  # noqa: ANN401
        """The copy's call: send it now and keep its answer for the real turn."""
        if self.closed:
            raise ClosedError("the real turn has started")
        answer: asyncio.Future = asyncio.get_running_loop().create_future()
        self._ahead.setdefault(key(request), []).append(_Ahead(call, answer))
        self.sent += 1
        try:
            result = await send()
        except BaseException as exc:
            if not answer.done():
                answer.set_exception(
                    exc if isinstance(exc, Exception) else asyncio.CancelledError()
                )
            raise
        if not answer.done():
            answer.set_result(result)
        return result

    def left(self) -> list[str]:
        """The stages of the calls made ahead that nothing took (a request the real turn sent otherwise)."""
        return [i.call.stage for items in self._ahead.values() for i in items]

    def take(self, request: dict[str, Any]) -> _Ahead | None:
        """The real turn's call: the call made ahead with the same request, if any (each answers once)."""
        items = self._ahead.get(key(request))
        if not items:
            return None
        return items.pop(0)


def recording() -> Speculation | None:
    """The speculation whose copy is running in this task, if any."""
    return _RECORDING.get()


def serving() -> Speculation | None:
    """The speculation the real turn in this task takes answers from, if any."""
    return _SERVING.get()
