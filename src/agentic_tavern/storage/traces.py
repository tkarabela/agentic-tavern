"""A game's LLM call traces, kept out of its state files.

games/<game_id>/traces/turn-N.jsonl holds the calls of the steps recorded during turn N, one line per step:
``{"key": ..., "calls": [...]}``. A line ``{"key": "engine", "engine": {...}}`` says which engine wrote the lines after
it (``provenance.engine``: version, commit, dirty), so a turn rerolled or continued by another engine shows both.
A step names its line by ``StepInfo.trace``, so the state, its snapshots and its
swipe variants all point into the same files, and a rerolled turn appends its lines next to the old ones instead
of overwriting what a variant still refers to. When a key appears more than once, its last line wins.

Saves from before the trace files kept the calls inside each step; they load as before, and the next write of
such a state moves its calls here.
"""

import json
import shutil
from typing import TYPE_CHECKING

from pydantic import TypeAdapter

from agentic_tavern import provenance
from agentic_tavern.llm.trace import LLMCall

if TYPE_CHECKING:
    from pathlib import Path

    from agentic_tavern.game.state import Entry, GameState

DIR = "traces"
ENGINE_KEY = "engine"  # not a step key: those are "<entry id>.<seq>"
_CALLS: TypeAdapter[list[LLMCall]] = TypeAdapter(list[LLMCall])


def _file(game_dir: Path, turn: int) -> Path:
    return game_dir / DIR / f"turn-{turn}.jsonl"


def _lines(path: Path) -> dict[str, list]:
    """Every step's calls in a trace file, as plain JSON (the last line of a key wins); a damaged line is skipped."""
    out: dict[str, list] = {}
    if not path.exists():
        return out
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            row = json.loads(line)
        except json.JSONDecodeError:  # a line cut short by a crash mid-append
            continue
        if isinstance(row, dict) and isinstance(row.get("key"), str):
            out[row["key"]] = row.get("calls") or []
    return out


def _last_engine(path: Path) -> dict | None:
    """The engine named by the last engine line of a trace file, if it has one."""
    found = None
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(row, dict) and row.get("key") == ENGINE_KEY:
                found = row.get("engine")
    return found


def flush(game_dir: Path, game: GameState) -> None:
    """Write the calls of every step not yet in a trace file, and record where they went (``trace``,
    ``call_count``). The calls stay on the steps in memory; only the state files leave them out."""
    pending: dict[int, list[tuple[str, list[LLMCall]]]] = {}
    for e in game.transcript:
        st = e.step
        if st is None or not st.calls or (st.trace and st.call_count == len(st.calls)):
            continue
        # entry seq numbers are never reused within a game (undo and swipes move past both histories), so the
        # key tells apart the steps of a turn's swipe variants, which share entry ids
        st.trace = st.trace or f"{e.id}.{e.seq}"
        st.call_count = len(st.calls)
        pending.setdefault(e.turn, []).append((st.trace, st.calls))
    for turn, steps in pending.items():
        path = _file(game_dir, turn)
        written = _lines(path)
        rows = []
        for key, step_calls in steps:
            dumped = _CALLS.dump_python(step_calls, mode="json")
            # equal: a state from before the trace files, written again, whose calls were already moved
            if written.get(key) != dumped:
                rows.append(json.dumps({"key": key, "calls": dumped}))
        if rows:
            engine = dict(provenance.engine())
            if _last_engine(path) != engine:  # once per file and engine, not once per save
                rows.insert(0, json.dumps({"key": ENGINE_KEY, "engine": engine}))
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8") as f:
                f.write("".join(f"{r}\n" for r in rows))


def calls(game_dir: Path, entry: Entry) -> list[LLMCall]:
    """A step entry's calls: those in memory (a step of this session, or of an older save), else its trace line."""
    st = entry.step
    if st is None:
        return []
    if st.calls or not st.trace:
        return st.calls
    return _CALLS.validate_python(_lines(_file(game_dir, entry.turn)).get(st.trace, []))


# the bulk of a call, not needed to count it
_BULK = ("messages", "raw_response", "reasoning")


def game_calls(game_dir: Path, game: GameState) -> list[LLMCall]:
    """Every call of the game's steps as it stands (undone turns and other swipes left out), in order, without their
    prompts, answers and reasoning: for totals (TASK-050). Each trace file is read once."""
    files: dict[int, dict[str, list]] = {}
    out: list[LLMCall] = []
    for e in game.transcript:
        st = e.step
        if st is None:
            continue
        if st.calls or not st.trace:
            out.extend(
                c.model_copy(update={"messages": [], "raw_response": "", "reasoning": ""})
                for c in st.calls
            )
            continue
        if e.turn not in files:
            files[e.turn] = _lines(_file(game_dir, e.turn))
        rows = [
            {k: v for k, v in row.items() if k not in _BULK}
            for row in files[e.turn].get(st.trace, [])
        ]
        out.extend(_CALLS.validate_python(rows))
    return out


def copy(source_dir: Path, target_dir: Path, up_to_turn: int) -> None:
    """Copy the trace files of turns 0..``up_to_turn`` to another game (a fork)."""
    src = source_dir / DIR
    if not src.exists():
        return
    for path in src.glob("turn-*.jsonl"):
        turn = path.stem.removeprefix("turn-")
        if turn.isdigit() and int(turn) <= up_to_turn:
            (target_dir / DIR).mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, target_dir / DIR / path.name)
