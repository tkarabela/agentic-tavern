"""The transcript: the entries a game shows (player input, prose, chapter marks, system notes) and the step records
between them, each with its LLM calls. Every change goes through ``GameState.touch`` so clients see it."""

import time
from contextlib import asynccontextmanager
from typing import TYPE_CHECKING

from agentic_tavern.models import PLAYER_ID

from .enums import EntryKind, StepKind, StepStatus
from .state import Entry, StepInfo

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

    from .state import GameState

STEP_TITLES = {
    StepKind.SEED: "Seed ledger",
    "prepare": "Prepare opening",
    StepKind.OPENING: "Opening plan",
    StepKind.INTERPRETER: "Interpreter",
    StepKind.DIRECTOR: "Director",
    StepKind.SCHEDULER: "Scheduler",
    StepKind.ADJUDICATOR: "Adjudicator",
    StepKind.COMMIT: "Commit",
    StepKind.WRITER: "Writer",
    StepKind.VALIDATE: "Validate",
    StepKind.CONTINUITY: "Continuity",
    StepKind.ARC_PLANNER: "Arc Planner",
    StepKind.OUTCOME: "Chapter Outcome",
    StepKind.TIME_AWAY: "Time away",
    StepKind.EPILOGUE: "Epilogue plan",
    StepKind.CHAPTER_OPENING: "Chapter opening plan",
    StepKind.ASKS: "Asks list",
    StepKind.CONSOLIDATE: "Memories",
    StepKind.CHRONICLE: "Facts",
}


def audience(game: GameState) -> list[str]:
    """Everyone present, the player always included."""
    present = list(game.scene.present_character_ids)
    return present if PLAYER_ID in present else [*present, PLAYER_ID]


def add(game: GameState, kind: EntryKind, **fields: object) -> Entry:
    entry = Entry.model_validate(
        {
            "id": len(game.transcript),
            "seq": game.touch(),
            "turn": game.turn,
            "scene": game.scene_index,
            "kind": kind,
            **fields,
        }
    )
    game.transcript.append(entry)
    return entry


def add_system(game: GameState, text: str) -> Entry:
    return add(game, EntryKind.SYSTEM, text=text)


def touch(game: GameState, entry: Entry) -> None:
    """Mark ``entry`` as changed (clients fetch the entries changed since the last ``seq`` they saw)."""
    entry.seq = game.touch()


@asynccontextmanager
async def step(game: GameState, name: str, title: str = "") -> AsyncIterator[StepInfo]:
    """Record a step: its entry appears when it starts, and gets its status, duration and summary when it ends."""
    info = StepInfo(name=name, title=title or STEP_TITLES.get(name, name))
    entry = add(game, EntryKind.STEP, step=info)
    game.current_step = info.title
    started = time.perf_counter()
    try:
        yield info
    except Exception as exc:
        info.status = StepStatus.ERROR
        info.summary = f"{type(exc).__name__}: {exc}"[:500]
        raise
    else:
        if info.status == StepStatus.RUNNING:
            info.status = StepStatus.DONE
    finally:
        info.seconds = round(time.perf_counter() - started, 2)
        touch(game, entry)
