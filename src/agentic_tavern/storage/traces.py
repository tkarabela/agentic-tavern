"""A game's LLM call traces and step records, kept out of its state files.

games/<game_id>/traces/turn-N.jsonl.gz holds the calls and the records of the steps recorded during turn N, one line
per step and kind: ``{"key": ..., "calls": [...]}`` and (TASK-066) ``{"key": ..., "data": {...}}``, the step's whole
record, of which the state files keep only what the engine reads back (``state.kept_data``). A line
``{"key": "engine", "engine": {...}}`` says which engine wrote the lines after it (``provenance.engine``: version,
commit, dirty), so a turn rerolled or continued by another engine shows both. A step names its lines by
``StepInfo.trace``, so the state, its snapshots and its swipe variants all point into the same files, and a rerolled
turn appends its lines next to the old ones instead of overwriting what a variant still refers to. When a key appears
more than once, its last line of that kind wins.

The file is gzip-compressed (TASK-066: to about 0.27 of its size, EXP-098.F6); each write appends a gzip member, and
the file is rewritten whole and atomically, so a crash leaves the previous version. Older saves wrote the same lines
plain, as ``turn-N.jsonl``: they are still read (before the compressed lines), and ``compress_plain`` folds them into
the compressed file on the game's next save. Saves from before the trace files kept the calls inside each step; they
load as before, and the next write of such a state moves its calls here.
"""

import gzip
import json
import re
import shutil
import zlib
from typing import TYPE_CHECKING

from pydantic import TypeAdapter
from pydantic_core import to_json

from agentic_tavern import provenance
from agentic_tavern.llm.trace import LLMCall

from .files import write_atomic_bytes

if TYPE_CHECKING:
    from pathlib import Path

    from agentic_tavern.game.state import Entry, GameState

DIR = "traces"
ENGINE_KEY = "engine"  # not a step key: those are "<entry id>.<seq>"
GZ_LEVEL = 6
_CALLS: TypeAdapter[list[LLMCall]] = TypeAdapter(list[LLMCall])
_TURN_FILE = re.compile(r"turn-(\d+)\.jsonl(\.gz)?")


def _file(game_dir: Path, turn: int) -> Path:
    return game_dir / DIR / f"turn-{turn}.jsonl.gz"


def _plain(game_dir: Path, turn: int) -> Path:
    """A turn's trace file as older saves wrote it."""
    return game_dir / DIR / f"turn-{turn}.jsonl"


def _gunzip(data: bytes) -> bytes:
    """A gzip file's content; of a damaged one, the members before the damage."""
    try:
        return gzip.decompress(data)
    except OSError, EOFError, zlib.error:
        out: list[bytes] = []
        while data:
            d = zlib.decompressobj(wbits=31)
            try:
                chunk = d.decompress(data)
            except zlib.error:
                break
            if not d.eof:  # cut short
                break
            out.append(chunk)
            data = d.unused_data
        return b"".join(out)


def _rows(game_dir: Path, turn: int) -> list[dict]:
    """Every line of a turn's trace files, plain ones first; a damaged line is skipped."""
    text = ""
    plain, packed = _plain(game_dir, turn), _file(game_dir, turn)
    if plain.exists():
        text += plain.read_text(encoding="utf-8")
        if text and not text.endswith("\n"):
            text += "\n"
    if packed.exists():
        text += _gunzip(packed.read_bytes()).decode("utf-8", errors="replace")
    out = []
    for line in text.splitlines():
        try:
            row = json.loads(line)
        except json.JSONDecodeError:  # a line cut short by a crash mid-append (a plain file)
            continue
        if isinstance(row, dict) and isinstance(row.get("key"), str):
            out.append(row)
    return out


class _Turn:
    """A turn's trace lines read once: each step's calls and record (the last line of a key and kind wins), and the
    engine named last."""

    def __init__(self, rows: list[dict]) -> None:
        self.calls: dict[str, list] = {}
        self.data: dict[str, dict] = {}
        self.engine: dict | None = None
        for row in rows:
            key = row["key"]
            if key == ENGINE_KEY:
                self.engine = row.get("engine")
            elif "data" in row:
                self.data[key] = row.get("data") or {}
            else:
                self.calls[key] = row.get("calls") or []


def _turn(game_dir: Path, turn: int) -> _Turn:
    return _Turn(_rows(game_dir, turn))


def _append(path: Path, rows: list[str]) -> None:
    """Add lines to a compressed trace file, as a new gzip member, atomically."""
    member = gzip.compress("".join(f"{r}\n" for r in rows).encode("utf-8"), GZ_LEVEL)
    old = path.read_bytes() if path.exists() else b""
    write_atomic_bytes(path, old + member)


def _data_hash(dumped: bytes) -> int:
    return zlib.crc32(dumped) ^ (len(dumped) << 32)


def flush(game_dir: Path, game: GameState) -> None:
    """Write the calls and the records of every step not yet in a trace file as they are now, and record where they
    went (``trace``, ``call_count``, ``data_in_trace``). Calls and records stay on the steps in memory; the state files
    leave the calls out and keep only part of each record (``state.kept_data``)."""
    calls_due: dict[int, list[tuple[str, list[LLMCall]]]] = {}
    data_due: dict[int, list[tuple[str, bytes]]] = {}
    for e in game.transcript:
        st = e.step
        if st is None:
            continue
        # entry seq numbers are never reused within a game (undo and swipes move past both histories), so the
        # key tells apart the steps of a turn's swipe variants, which share entry ids
        if st.calls and not (st.trace and st.call_count == len(st.calls)):
            st.trace = st.trace or f"{e.id}.{e.seq}"
            st.call_count = len(st.calls)
            calls_due.setdefault(e.turn, []).append((st.trace, st.calls))
        if st.data_cut or (not st.data and not st.data_in_trace):
            continue  # the whole record is in the trace already (read from a save), or there is none
        dumped = to_json(st.data)
        if st.data_saved != _data_hash(dumped):
            st.trace = st.trace or f"{e.id}.{e.seq}"
            data_due.setdefault(e.turn, []).append((st.trace, dumped))
            st.data_saved, st.data_in_trace = _data_hash(dumped), True
    for turn in sorted({*calls_due, *data_due}):
        written = _turn(game_dir, turn)
        rows = []
        for key, step_calls in calls_due.get(turn, []):
            dumped = _CALLS.dump_python(step_calls, mode="json")
            # equal: a state from before the trace files, written again, whose calls were already moved
            if written.calls.get(key) != dumped:
                rows.append(json.dumps({"key": key, "calls": dumped}))
        for key, record in data_due.get(turn, []):
            # equal: a snapshot or variant of an older save written again, whose record was already moved
            if key not in written.data or to_json(written.data[key]) != record:
                rows.append(f'{{"key": {json.dumps(key)}, "data": {record.decode("utf-8")}}}')
        if rows:
            engine = dict(provenance.engine())
            if written.engine != engine:  # once per file and engine, not once per save
                rows.insert(0, json.dumps({"key": ENGINE_KEY, "engine": engine}))
            _append(_file(game_dir, turn), rows)


def compress_plain(game_dir: Path) -> int:
    """Fold an older save's plain trace files into compressed ones, nothing lost; returns how many."""
    src = game_dir / DIR
    done = 0
    if not src.exists():
        return done
    for plain in sorted(src.glob("turn-*.jsonl")):
        packed = plain.with_name(f"{plain.name}.gz")
        text = plain.read_bytes()
        if text and not text.endswith(b"\n"):
            text += b"\n"
        old = packed.read_bytes() if packed.exists() else b""
        write_atomic_bytes(
            packed, gzip.compress(text, GZ_LEVEL) + old
        )  # the plain lines came first
        plain.unlink()
        done += 1
    return done


def calls(game_dir: Path, entry: Entry) -> list[LLMCall]:
    """A step entry's calls: those in memory (a step of this session, or of an older save), else its trace line."""
    st = entry.step
    if st is None:
        return []
    if st.calls or not st.trace:
        return st.calls
    return _CALLS.validate_python(_turn(game_dir, entry.turn).calls.get(st.trace, []))


def data(game_dir: Path, entry: Entry) -> dict:
    """A step entry's whole record: the one in memory, else (a step read from a save) its trace line."""
    st = entry.step
    if st is None:
        return {}
    if not st.data_cut:
        return st.data
    return _turn(game_dir, entry.turn).data.get(st.trace, st.data)


def with_data(game_dir: Path, game: GameState) -> GameState:
    """``game`` with every step's whole record back in ``data`` (each trace file read once), e.g. to compare it with
    a replayed game. The steps then count as written by this process: saving the game again writes nothing new."""
    files: dict[int, _Turn] = {}
    for e in game.transcript:
        st = e.step
        if st is None or not st.data_cut:
            continue
        if e.turn not in files:
            files[e.turn] = _turn(game_dir, e.turn)
        whole = files[e.turn].data.get(st.trace)
        if whole is not None:
            st.data, st.data_saved = whole, _data_hash(to_json(whole))
    return game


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
            files[e.turn] = _turn(game_dir, e.turn).calls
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
    for path in src.iterdir():
        m = _TURN_FILE.fullmatch(path.name)
        if m and int(m[1]) <= up_to_turn:
            (target_dir / DIR).mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, target_dir / DIR / path.name)
