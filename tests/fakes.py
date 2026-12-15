"""Stand-ins for the LLMs, shared by the game tests: queued answers instead of model calls."""

from pathlib import Path
from typing import TYPE_CHECKING, Any

from agentic_tavern.game.context import TurnContext
from agentic_tavern.game.llm_schemas import (
    AsksList,
    BeatSheet,
    ChapterCameOut,
    ContinuityCheck,
    Moment,
    OpenTerms,
    PlayLayerMarks,
    StoryDirection,
    TimeAway,
)
from agentic_tavern.llm.models import Models
from agentic_tavern.llm.trace import LLMCall
from agentic_tavern.settings import GameSettings, LLMConfig, Paths, Settings

if TYPE_CHECKING:
    from agentic_tavern.game.state import Entry, GameState
    from agentic_tavern.llm.status import ModelInfo

SETTINGS = Settings(paths=Paths.under(Path("unused")))
NO_EDITOR = Settings(paths=SETTINGS.paths, game=GameSettings(continuity_check=False))


def model_info(model: str, source: str = "test", recommended_context: int = 0) -> ModelInfo:
    """What ``LLMClient.describe`` reports for a model whose context size is unknown."""
    return {
        "model": model,
        "source": source,
        "context": None,
        "context_source": "",
        "context_low": False,
        "recommended_context": recommended_context,
    }


class FakeLLM:
    """Returns queued outputs per stage; records every call in the given trace like the real client.

    ``outputs`` maps a stage to its structured answers, in order; ``prose`` lists the writer's texts (an exception
    in it is raised instead). The continuity editor finds nothing, and the asks list is empty, unless they have
    queued answers.
    """

    def __init__(
        self, outputs: dict[str, list], prose: list | None = None, model: str = "fake-planner"
    ):
        self.outputs = outputs
        self.prose_outputs = prose or []
        self.calls: list[str] = []
        self.prose_messages: list[list[dict]] = []
        self.config = LLMConfig(base_url="http://fake/v1", api_key="x", model=model)

    def describe(self) -> ModelInfo:
        return model_info(self.config.model)

    async def detect_context(self) -> None:
        """No server to ask."""

    async def structured(self, *, stage, label, system, user, output, trace, **_):
        self.calls.append(label)
        trace.append(
            LLMCall(stage=stage, label=label, messages=[{"role": "user", "content": user}], ok=True)
        )
        if stage == "continuity" and not self.outputs.get("continuity"):
            return ContinuityCheck()
        if stage == "asks" and not self.outputs.get("asks"):
            return AsksList()
        if stage == "terms" and not self.outputs.get("terms"):
            return OpenTerms()
        if stage == "direction" and not self.outputs.get("direction"):
            return StoryDirection()
        if stage == "play_layer" and not self.outputs.get("play_layer"):
            return PlayLayerMarks()
        if stage == "came_out" and not self.outputs.get("came_out"):
            return ChapterCameOut()
        if stage == "time_away" and not self.outputs.get("time_away"):
            return TimeAway()
        result = self.outputs[stage].pop(0)
        assert isinstance(result, output)
        return result

    async def prose(self, *, stage, label, messages, trace, on_delta=None, **_):
        self.calls.append(label)
        self.prose_messages.append(messages)
        trace.append(
            LLMCall(
                stage=stage,
                label=label,
                messages=messages,
                ok=True,
                completion_tokens=10,
                latency_s=1.0,
            )
        )
        result = self.prose_outputs.pop(0)
        if isinstance(result, Exception):
            raise result
        if on_delta:
            on_delta(result[: len(result) // 2])
            on_delta(result)
        return result


def models(
    planner: FakeLLM, writer: FakeLLM | None = None, settings: Settings = SETTINGS, **kw: Any
) -> TurnContext:
    """What the engine gets: these fake models, default settings (``kw``: e.g. keep_opening)."""
    return TurnContext(Models(planner, writer), settings, **kw)  # type: ignore[arg-type]


def last_prose(game: GameState) -> Entry:
    return next(e for e in reversed(game.transcript) if e.kind == "prose")


def sheet(**kw: Any) -> BeatSheet:
    """A one-moment beat sheet (Lucy leans in); ``kw`` replaces its fields."""
    defaults: dict[str, Any] = {
        "outcome": "Lucy takes the bait.",
        "closing_hook": "She waits.",
        "moments": [Moment(who="lucy", does="leans in", says="asks what it is worth")],
    }
    return BeatSheet(**(defaults | kw))
