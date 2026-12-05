"""Engine replay: recorded LLM answers served in place of a model.

Every saved game is already a recording: its trace files keep each call's stage, label, attempt, prompt, raw answer,
token counts and error, in call order (``storage.traces``). A ``Cassette`` indexes those calls, and a
``ReplayClient`` (an ``LLMClient`` whose requests never leave the process) answers each request with the recorded
answer for the same turn, model role, stage, label and attempt. The client's own retry, validation and check logic
runs as it does live, so a replay exercises everything except the model.

The recorded answer is served whatever the request says; a request that differs from the recorded one (prompt or
parameters), an attempt the recording does not have, or a call it never made is a ``Divergence``. A replay of an
unchanged engine has none; a replay after an engine change lists where its prompts drifted (``agentic_tavern.replay``
runs whole games this way).

A call the recording never made fails as a call to an unreachable endpoint would, except for a stage that has a
neutral answer (``Cassette.neutral``, TASK-075): there the replay serves what the stage returns when it has nothing to
change, and the call is still a ``missing`` divergence. An older game replayed on a newer engine then plays on where
the newer engine asks a stage the older one did not (the director's later triggers on the 0.3.1 games).

The model name is not part of the comparison. A replayed call keeps the name the recording gives it, and a game whose
calls were made under other names than the replay's clients carry (it changed model or provider part-way) is noted
once per pair of names (``Cassette.notes``), not once per call.
"""

import difflib
import json
import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from openai.types import CompletionUsage
from openai.types.chat import ChatCompletion, ChatCompletionChunk
from openai.types.chat.chat_completion import Choice
from openai.types.chat.chat_completion_chunk import Choice as ChunkChoice
from openai.types.chat.chat_completion_chunk import ChoiceDelta
from openai.types.chat.chat_completion_message import ChatCompletionMessage
from openai.types.completion_usage import CompletionTokensDetails, PromptTokensDetails

from .client import LLMClient
from .context import ContextInfo
from .status import OnlineStatus
from .trace import LLMCall

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Awaitable, Callable, Iterable, Sequence

    from pydantic import BaseModel

    from agentic_tavern.settings import LLMConfig

    from .status import ModelInfo, RoleStatus

# A call that failed before an answer came back records the exception as "Type: message" (``client._error_text``),
# possibly after a note that the prompt was too long; an answer that came back and was refused records something else
# (a validation report, "empty response", "check: ...", "output truncated ...").
_RAISED = re.compile(  # an exception class name: CapWords ("check: ..." is not one)
    r"^(?:prompt too long for the model's context - )?([A-Z]\w*): (.*)$", re.DOTALL
)
_TRUNCATED = ("output truncated at max_tokens", "truncated at max_tokens")
DIFF_LINES = 12  # lines of a prompt diff kept in a divergence


class ReplayMissingError(LookupError):
    """The recording has no answer for a request (raised inside the client, which records it like a failed call)."""


@dataclass(frozen=True)
class Divergence:
    """A place where the replayed engine did not ask what the recorded one asked.

    kind: ``prompt`` (other messages), ``params`` (other request parameters), ``attempt`` (more attempts than
    recorded: the last recorded answer is served again), ``missing`` (no recorded call of this name in this turn),
    ``unused`` (a recorded call the replay never made).
    """

    kind: str
    turn: int
    role: str
    stage: str
    label: str
    attempt: int = 1
    detail: str = ""

    def __str__(self) -> str:
        where = f"turn {self.turn} {self.role}/{self.stage} '{self.label}' attempt {self.attempt}"
        return f"{self.kind}: {where}" + (f"\n{self.detail}" if self.detail else "")


type Key = tuple[int, str, str, str]  # turn, role, stage, label


@dataclass
class _Slot:
    """The recorded calls of one key: series of attempts (a series starts at attempt 1), and how far the replay got."""

    series: list[list[LLMCall]] = field(default_factory=list)
    taken: int = 0  # series started by the replay
    current: list[LLMCall] = field(default_factory=list)


def _first_difference(old: list[dict], new: list[dict]) -> str:
    """Where two message lists part: the message, and a few lines of a diff of its content."""
    for i in range(max(len(old), len(new))):
        a = old[i] if i < len(old) else None
        b = new[i] if i < len(new) else None
        if a == b:
            continue
        if a is None or b is None:
            return f"message {i}: {'added' if a is None else 'removed'} ({len(old)} -> {len(new)} messages)"
        before, after = str(a.get("content", "")), str(b.get("content", ""))
        diff = difflib.unified_diff(
            before.splitlines(), after.splitlines(), "recorded", "replayed", n=1, lineterm=""
        )
        lines = list(diff)[2:]  # without the file header
        shown = lines[:DIFF_LINES] + (
            [f"... {len(lines) - DIFF_LINES} more"] if len(lines) > DIFF_LINES else []
        )
        role = (
            "" if a.get("role") == b.get("role") else f" (role {a.get('role')} -> {b.get('role')})"
        )
        return f"message {i}{role}:\n" + "\n".join(shown)
    return ""


def _jsonable(value: object) -> object:
    return json.loads(json.dumps(value, default=str))


class Cassette:
    """Recorded calls, indexed for replay. ``turn``: where the replayed game is (``bind`` it to the game's turn).

    ``calls`` pairs each recorded call with the turn it was made in, in call order (as a game's steps hold them).
    """

    def __init__(self, calls: Iterable[tuple[int, LLMCall]]) -> None:
        self._slots: dict[Key, _Slot] = {}
        for turn, call in calls:
            slot = self._slots.setdefault((turn, call.role, call.stage, call.label), _Slot())
            if call.attempt <= 1 or not slot.series:
                slot.series.append([])
            slot.series[-1].append(call)
        self.divergences: list[Divergence] = []
        self.notes: list[
            str
        ] = []  # what differs without being a divergence (a model name), once each
        self._noted: set[tuple[str, str, str]] = set()
        self.served = 0
        self._turn: Callable[[], int] = lambda: 0
        # TASK-075: by stage, the answer it gives when it has nothing to change (its JSON fields; None: none now),
        # served for a call of that stage the recording does not have; any other stage without a recording raises
        self.neutral: dict[str, Callable[[], dict[str, Any] | None]] = {}

    def bind(self, turn: Callable[[], int]) -> None:
        """Where the replay is: ``turn()`` is the turn whose recorded calls answer the next requests."""
        self._turn = turn

    def __len__(self) -> int:
        return sum(len(s) for slot in self._slots.values() for s in slot.series)

    def recorded(self, role: str, stage: str, label: str) -> bool:
        """Whether a recorded call of this name is left to answer in the current turn."""
        slot = self._slots.get((self._turn(), role, stage, label))
        return slot is not None and slot.taken < len(slot.series)

    def take_neutral(self, call: LLMCall) -> dict[str, Any] | None:
        """TASK-075: the neutral answer for ``call`` when its stage has one and the recording has no call left for it
        (a ``missing`` divergence, as for any call the recording lacks); else None."""
        neutral = self.neutral.get(call.stage)
        if neutral is None or call.attempt > 1 or self.recorded(call.role, call.stage, call.label):
            return None
        answer = neutral()
        if answer is not None:
            key = (self._turn(), call.role, call.stage, call.label)
            self._diverge(
                "missing",
                key,
                call,
                "no recorded call left for it: served the stage's neutral answer",
            )
        return answer

    def take(self, call: LLMCall) -> LLMCall:
        """The recorded call that answers ``call`` (its request filled in); ReplayMissingError if there is none."""
        key = (self._turn(), call.role, call.stage, call.label)
        slot = self._slots.get(key)
        if call.attempt <= 1 or not slot or not slot.current:
            if slot is None or slot.taken >= len(slot.series):
                self._diverge("missing", key, call, "no recorded call left for it")
                raise ReplayMissingError(f"no recorded answer for {key}")
            slot.current = slot.series[slot.taken]
            slot.taken += 1
        if call.attempt > len(slot.current):
            self._diverge("attempt", key, call, f"recorded {len(slot.current)} attempt(s)")
            self.served += 1
            self._note_model(key, call, slot.current[-1])
            return slot.current[-1]
        recorded = slot.current[call.attempt - 1]
        self._note_model(key, call, recorded)
        if recorded.messages and recorded.messages != call.messages:
            self._diverge("prompt", key, call, _first_difference(recorded.messages, call.messages))
        if recorded.params and recorded.params != _jsonable(call.params):
            self._diverge(
                "params", key, call, f"recorded {recorded.params}, replayed {call.params}"
            )
        self.served += 1
        return recorded

    def _note_model(self, key: Key, call: LLMCall, recorded: LLMCall) -> None:
        """Note, once per pair of names, that the recording asked another model than the replay's client."""
        names = (call.role, recorded.model, call.model)
        if not recorded.model or recorded.model == call.model or names in self._noted:
            return
        self._noted.add(names)
        self.notes.append(
            f"model name: {call.role} calls from turn {key[0]} on were recorded under '{recorded.model}', "
            f"the replay's client is '{call.model}' (the recorded name is kept on each call)"
        )

    def unused(self, *, until_turn: int | None = None) -> list[Divergence]:
        """The recorded calls (series) the replay never asked for, in turns up to ``until_turn``."""
        return [
            Divergence("unused", turn, role, stage, label, series[0].attempt)
            for (turn, role, stage, label), slot in sorted(self._slots.items())
            if until_turn is None or turn <= until_turn
            for series in slot.series[slot.taken :]
        ]

    def _diverge(self, kind: str, key: Key, call: LLMCall, detail: str) -> None:
        turn, role, stage, label = key
        self.divergences.append(Divergence(kind, turn, role, stage, label, call.attempt, detail))


def _usage(rec: LLMCall) -> CompletionUsage | None:
    if rec.prompt_tokens is None and rec.completion_tokens is None:
        return None
    prompt, completion = rec.prompt_tokens or 0, rec.completion_tokens or 0
    return CompletionUsage(
        prompt_tokens=prompt,
        completion_tokens=completion,
        total_tokens=prompt + completion,
        prompt_tokens_details=None
        if rec.cached_tokens is None
        else PromptTokensDetails(cached_tokens=rec.cached_tokens),
        # a count the client estimated is estimated again from the replayed text, not served as the server's
        completion_tokens_details=None
        if rec.reasoning_tokens is None or rec.reasoning_estimated
        else CompletionTokensDetails(reasoning_tokens=rec.reasoning_tokens),
    )


def _finish(rec: LLMCall) -> str:
    """The recorded finish reason: the client only tells "length" from the rest, and notes it in the error."""
    return "length" if rec.error.startswith(_TRUNCATED) else "stop"


def _raised(rec: LLMCall) -> Exception | None:
    """The exception a failed recorded call met, rebuilt under its type name (its error text then matches)."""
    if rec.ok or not rec.error:
        return None
    m = _RAISED.match(rec.error)
    if m is None:
        return None
    return type(m[1], (Exception,), {})(m[2])


class ReplayClient(LLMClient):
    """An ``LLMClient`` that answers from a ``Cassette`` instead of calling its endpoint.

    ``config``: the role's settings, as live (they shape the request parameters, which are compared with the
    recording). ``info``: what ``describe`` reports, e.g. as recorded in the game's seed step.
    """

    def __init__(
        self, config: LLMConfig, cassette: Cassette, info: ModelInfo | None = None
    ) -> None:
        # before ``super().__init__``, which builds the routed stages' clients with them
        self.cassette = cassette
        self.info = info
        super().__init__(config)
        self.host = ""  # no endpoint is called: a call's host is the recorded one
        self._served: dict[
            int, LLMCall
        ] = {}  # id of a call being made -> the recorded call answering it
        if info and info.get("context"):
            self.context = ContextInfo(info["context"] or 0, info.get("context_source") or "replay")
        self._probed = True

    def _route_client(self, config: LLMConfig) -> LLMClient:
        """A routed stage answers from the same cassette (TASK-008), with the context its model had when the game was
        played (from the recorded routes; a recording without them leaves it unknown)."""
        routes = (self.info or {}).get("routes") or {}
        info = next((routes[stage] for stage in config.roles if stage in routes), None)
        return ReplayClient(config, self.cassette, info)  # pyrefly: ignore[bad-argument-type] - the same keys, no routes

    async def detect_context(self) -> ContextInfo | None:
        return self.context

    async def check_status(self) -> RoleStatus:
        return {"status": OnlineStatus.OK, "message": "replay"}

    def describe(self) -> ModelInfo:
        return dict(self.info) if self.info else super().describe()  # pyrefly: ignore[bad-return] - same keys

    def _elapsed(self, call: LLMCall, started: float, *, first_token: bool = False) -> float:
        """The recorded time, so whatever is computed from it (a writer step's tokens per second) is the same."""
        rec = self._served.get(id(call))
        if rec is None:
            return super()._elapsed(call, started, first_token=first_token)
        return (rec.first_token_s or 0.0) if first_token else rec.latency_s

    async def structured[T: BaseModel](
        self,
        *,
        stage: str,
        label: str,
        system: str,
        user: str,
        output: type[T],
        trace: list[LLMCall],
        temperature: float = 0.4,
        retries: int = 2,
        require: tuple[str, ...] = (),
        check: Callable[[T], Sequence[str] | Awaitable[Sequence[str]]] | None = None,
        session: str | None = None,
    ) -> T:
        """As live, but a call of a stage with a neutral answer that the recording lacks gets that answer (TASK-075):
        once, without the requirements and checks a model's answer must meet (they are what the model is asked to do
        when it changes something), and traced as a replayed call."""
        call = LLMCall(
            stage=stage,
            label=label,
            model=self.config.model,
            role=self.config.role,
            mode="schema" if self.config.response_format == "json_schema" else "json",
            replayed=True,
        )
        neutral = None if stage in self.routes else self.cassette.take_neutral(call)
        if neutral is None:
            return await super().structured(
                stage=stage,
                label=label,
                system=system,
                user=user,
                output=output,
                trace=trace,
                temperature=temperature,
                retries=retries,
                require=require,
                check=check,
                session=session,
            )
        answer = output.model_validate(neutral)
        call.raw_response, call.ok = answer.model_dump_json(), True
        trace.append(call)
        return answer

    def _note_served(self, call: LLMCall, response: object) -> None:
        """Nothing: ``_create`` has already given ``call`` what the recording says answered it."""

    def _adopt(self, call: LLMCall, ahead: LLMCall) -> None:
        """As ``_create`` would have: the recording that answered the call made ahead answers ``call`` (TASK-084)."""
        rec = self._served.get(id(ahead))
        if rec is not None:
            self._served[id(call)] = rec
        call.served_model, call.fingerprint, call.host = (
            ahead.served_model,
            ahead.fingerprint,
            ahead.host,
        )
        call.model, call.replayed = ahead.model, ahead.replayed

    async def _create(self, call: LLMCall, **request: Any) -> Any:  # noqa: ANN401 - as the SDK's
        rec = self.cassette.take(call)
        self._served[id(call)] = rec
        # a replayed call was not served by this process's endpoints: it keeps the recorded ones (nothing, for a
        # recording from before these were kept)
        call.served_model, call.fingerprint, call.host = rec.served_model, rec.fingerprint, rec.host
        call.model = (
            rec.model or call.model
        )  # the name asked then, not the client's (see the module doc)
        call.replayed = True
        error = _raised(rec)
        if request.get("stream"):
            return _stream(rec, request["model"], error)
        if error is not None:
            raise error
        return ChatCompletion(
            id="replay",
            object="chat.completion",
            created=0,
            model=request["model"],
            choices=[
                Choice(
                    index=0,
                    finish_reason=_finish(rec),  # pyrefly: ignore[bad-argument-type] - one of the literals
                    message=ChatCompletionMessage(
                        role="assistant",
                        content=rec.raw_response,
                        **({"reasoning_content": rec.reasoning} if rec.reasoning else {}),
                    ),
                )
            ],
            usage=_usage(rec),
        )


async def _stream(
    rec: LLMCall, model: str, error: Exception | None
) -> AsyncIterator[ChatCompletionChunk]:
    """The recorded prose as a stream: the reasoning and the text, each in one piece, then the finish reason and the
    usage."""

    def chunk(
        choices: list[ChunkChoice], usage: CompletionUsage | None = None
    ) -> ChatCompletionChunk:
        return ChatCompletionChunk(
            id="replay",
            object="chat.completion.chunk",
            created=0,
            model=model,
            choices=choices,
            usage=usage,
        )

    if rec.reasoning:
        yield chunk([ChunkChoice(index=0, delta=ChoiceDelta(reasoning_content=rec.reasoning))])  # pyrefly: ignore[unexpected-keyword] - kept as an extra field, as the SDK keeps a server's
    if rec.raw_response:
        yield chunk([ChunkChoice(index=0, delta=ChoiceDelta(content=rec.raw_response))])
    if error is not None:  # failed mid-stream: the client keeps what arrived
        raise error
    yield chunk([ChunkChoice(index=0, delta=ChoiceDelta(), finish_reason=_finish(rec))])  # pyrefly: ignore[bad-argument-type] - one of the literals
    usage = _usage(rec)
    if usage is not None:
        yield chunk([], usage)
