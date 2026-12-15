"""Engine replay: re-run a saved game through the engine with its recorded LLM answers, and no model.

    python -m agentic_tavern.replay GAME_DIR [--config tavern.toml] [--from DIR] [--until N] [--save DIR]
                                    [--keep-going]

The player's actions are read back from the game's transcript (the opening, each turn's input, chapter choices, "Make
actor" requests) and replayed in order on a new game built from the same ingested base; every LLM request is answered
from the game's trace files (``llm.replay``). A game recorded by this engine replays to the same state; after an
engine change the replay lists where the requests drifted (``Divergence``) and how the resulting state differs.

What a replay cannot reproduce is masked when states are compared: wall-clock times (``created_at``, step
``seconds``, call ``latency_s`` and ``first_token_s``, the ``ms`` of the local model's traces), the change counters
(``seq``, ``epoch``) and the trace keys built from them, and the swipe and busy flags. The settings matter: replay with the ``tavern.toml`` the game was
played with (its per-stage parameters are part of each request), else every call shows a ``params`` divergence.

``--until N --save DIR`` stops after turn N and saves the state there: a game can then be forked at any turn, however
long ago its undo snapshots were pruned (the fork-and-probe benchmark builds its saves this way).

``--from DIR`` starts from such a saved state (a game's folder: ``state.json`` and ``traces/``) instead of the opening:
only the actions after its turn are replayed, against the recorded calls of those turns, and the end state is compared
with the recording's. A game that was played by different engines in turn is replayed leg by leg, each leg with the
engine that recorded it. A game that changed model or provider part-way replays with the recorded model name on each
call, and says so once (a note, not a divergence).
"""

import argparse
import asyncio
import dataclasses
import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Literal

from agentic_tavern.game.chat import (
    edit_book,
    edit_message,
    new_chat_game,
    run_chat_turn,
    start_chat,
)
from agentic_tavern.game.context import TurnContext
from agentic_tavern.game.enums import ActionKind, ChapterChoice, EntryKind, GameMode, StepKind
from agentic_tavern.game.migrations import load_game
from agentic_tavern.game.record_lane import run_pending
from agentic_tavern.game.stages.promote import add_character, promote_character
from agentic_tavern.game.state import GameState, LastAction
from agentic_tavern.game.story import (
    CLOSED_BY_PLAYER,
    close_chapter,
    continue_story,
    end_story,
    new_game,
    start_game,
)
from agentic_tavern.game.transcript import add_system
from agentic_tavern.game.turn import run_turn
from agentic_tavern.llm.models import Models
from agentic_tavern.llm.replay import Cassette, Divergence, ReplayClient
from agentic_tavern.settings import Paths, load_settings
from agentic_tavern.storage import traces
from agentic_tavern.storage.games import GameStore

if TYPE_CHECKING:
    from collections.abc import Callable, Coroutine

    from agentic_tavern.game.state import Entry
    from agentic_tavern.llm.status import ModelInfo
    from agentic_tavern.llm.trace import LLMCall
    from agentic_tavern.settings import LLMConfig, Settings

type ActionName = Literal[
    "opening", "turn", "continue", "end", "close", "make_actor", "add_character", "edit", "book"
]


@dataclass(frozen=True)
class Action:
    """One thing the player did. ``turn``: the turn it played (``make_actor``: the turn it followed)."""

    kind: ActionName
    turn: int
    text: str = ""  # turn: the player's input
    character_id: str = ""  # make_actor
    brief: str = ""  # make_actor; add_character (TASK-116.3): the player's description
    entry_id: int = (
        -1
    )  # edit (TASK-047.8): the message edited; ``text`` is its new text. book: the entry
    changes: tuple[
        tuple[str, object], ...
    ] = ()  # book (TASK-048.7): the player's changes to the entry


def actions(game: GameState) -> list[Action]:
    """The player's actions that produced ``game``, read back from its transcript, in order."""
    out: list[Action] = []
    # TASK-047.8: a chat message edited later was sent as first written
    first_text: dict[int, str] = {}
    for e in game.transcript:
        if e.step and e.step.name == StepKind.EDIT:
            first_text.setdefault(e.step.data.get("entry_id", -1), e.step.data.get("before", ""))
    by_turn: dict[int, list[Entry]] = {}
    for e in game.transcript:
        by_turn.setdefault(e.turn, []).append(e)
    for turn, entries in sorted(by_turn.items()):
        if turn == 0:
            out.append(Action("opening", 0))
        else:
            player = next((e for e in entries if e.kind == EntryKind.PLAYER), None)
            if player is not None:
                out.append(Action("turn", turn, text=first_text.get(player.id, player.text)))
            elif any(e.step and e.step.name == StepKind.ARC_PLANNER for e in entries):
                out.append(Action("continue", turn))
            elif any(e.kind == EntryKind.CHAPTER and e.text == "Epilogue" for e in entries):
                out.append(Action("end", turn))
            elif any(e.kind == EntryKind.SYSTEM and e.text == CLOSED_BY_PLAYER for e in entries):
                out.append(Action("close", turn))  # TASK-116.2
        for e in entries:
            st = e.step
            if st and st.name == StepKind.EDIT:
                out.append(
                    Action(
                        "edit",
                        turn,
                        text=st.data.get("after", ""),
                        entry_id=st.data.get("entry_id", -1),
                    )
                )
            if st and st.name == StepKind.BOOK:
                changes = tuple((st.data.get("changes") or {}).items())
                out.append(
                    Action("book", turn, entry_id=st.data.get("entry_id", -1), changes=changes)
                )
            if st and st.name == StepKind.PROMOTE and st.data.get("added"):  # TASK-116.3
                out.append(Action("add_character", turn, brief=st.data.get("brief", "")))
            elif st and st.name == StepKind.PROMOTE and st.data.get("manual"):
                character = st.data.get("character") or {}
                cid = character.get("id") or _promoted_id(st.title, game)
                out.append(
                    Action("make_actor", turn, character_id=cid, brief=st.data.get("brief", ""))
                )
    return out


def _promoted_id(title: str, game: GameState) -> str:
    """The id of the person a failed "Make actor" step was about (its title ends with their name)."""
    name = title.rpartition(" · ")[2]
    return next((c.id for c in game.extras if c.name == name), "")


def recorded_calls(
    game: GameState, calls: Callable[[Entry], list[LLMCall]]
) -> list[tuple[int, LLMCall]]:
    """Every LLM call of the game's steps, with the turn it was made in, in call order."""
    return [(e.turn, c) for e in game.transcript if e.step for c in calls(e)]


def recorded_models(game: GameState) -> dict[str, ModelInfo]:
    """What the game's seed step recorded about its models (``Models.describe``), by role; empty if nothing."""
    for e in game.transcript:
        if e.step and e.step.name == StepKind.SEED:
            models = e.step.data.get("models") or {}
            return {
                role: models[role]
                for role in ("planner", "writer")
                if isinstance(models.get(role), dict)
            }
    return {}


def replay_models(settings: Settings, cassette: Cassette, game: GameState) -> Models:
    """Clients for both roles that answer from ``cassette``, configured as ``settings`` say, under the model names
    the game was played with."""
    planner, writer = settings.models()
    info = recorded_models(game)

    def client(config: LLMConfig, role: str) -> ReplayClient:
        model = (info.get(role) or {}).get("model")
        return ReplayClient(
            dataclasses.replace(config, model=model) if model else config, cassette, info.get(role)
        )

    # two clients even for one model, as ``ModelsProvider`` builds them: the role is part of each recorded call
    return Models(client(planner, "planner"), client(writer, "writer"))


def no_direction(game: GameState) -> dict[str, object] | None:
    """TASK-075: what the director answers when it has nothing to change, served where today's engine asks it and an
    older recording has no answer: no new beat (the current one goes on), the scene's goal and the actors' directions
    as they stand, nobody entering, leaving or urged, no milestone, arc or thread change. What it leaves in the state:
    the director counts as having run this turn (``last_director_turn``, the gauges' crossings seen). None at a scene
    start, where there is no beat to go on (the call then fails, as any call the recording lacks)."""
    if game.current_beat is None:
        return None
    return {
        "candidates": [],
        "actor_directions": [
            {"character_id": cid, "note": note} for cid, note in game.actor_directions.items()
        ],
    }


@dataclass
class Replay:
    game: GameState  # the replayed game
    cassette: Cassette
    actions: list[Action]
    done: int = 0  # actions replayed
    start_turn: int = 0  # the turn of the saved state it started from (0: from the opening)

    @property
    def divergences(self) -> list[Divergence]:
        return self.cassette.divergences

    @property
    def notes(self) -> list[str]:
        return self.cassette.notes


async def _edit(game: GameState, action: Action) -> None:
    edit_message(game, action.entry_id, action.text)


async def _edit_book(game: GameState, action: Action) -> None:
    edit_book(game, action.entry_id, dict(action.changes))


async def _add(game: GameState, ctx: TurnContext, action: Action) -> None:
    await add_character(game, ctx, action.brief)


def _work(game: GameState, ctx: TurnContext, action: Action) -> Coroutine[object, object, None]:
    chat = game.mode == GameMode.CHAT
    if action.kind == "opening":
        return start_chat(game, ctx) if chat else start_game(game, ctx)
    if action.kind == "turn":
        return (run_chat_turn if chat else run_turn)(game, action.text, ctx)
    if action.kind == "edit":
        return _edit(game, action)
    if action.kind == "book":
        return _edit_book(game, action)
    if action.kind == "continue":
        return continue_story(game, ctx)
    if action.kind == "end":
        return end_story(game, ctx)
    if action.kind == "close":
        return close_chapter(game, ctx)
    if action.kind == "add_character":
        return _add(game, ctx, action)
    return promote_character(game, ctx, action.character_id, action.brief, manual=True)


async def _play(game: GameState, ctx: TurnContext, action: Action) -> None:
    """``action`` as ``game.sessions`` runs it (the last action recorded, a failure noted in the transcript)."""
    if action.kind in ("turn", "continue", "end", "close"):
        game.last_action = (
            LastAction(kind=ActionKind.TURN, text=action.text)
            if action.kind == "turn"
            else LastAction(kind=ActionKind.CLOSE)
            if action.kind == "close"
            else LastAction(
                kind=ActionKind.CHAPTER,
                choice=ChapterChoice.END if action.kind == "end" else ChapterChoice.CONTINUE,
            )
        )
        game.swipe_index, game.swipe_count = 0, 1
    try:
        await _work(game, ctx, action)
    except Exception as exc:  # noqa: BLE001 - as a background turn: the failure goes into the transcript
        if action.kind not in (
            "make_actor",
            "add_character",
            "edit",
            "book",
        ):  # its step shows the failure
            add_system(game, f"Turn failed: {type(exc).__name__}: {exc}"[:1000])
    finally:
        game.busy, game.current_step = False, ""
        game.touch()
    # TASK-055: the record lane, which sessions run after the action (its calls are in the same turn's steps)
    await run_pending(game, ctx)


async def replay(
    recorded: GameState,
    calls: Callable[[Entry], list[LLMCall]],
    settings: Settings,
    *,
    start: GameState | None = None,
    until_turn: int | None = None,
    stop_at_divergence: bool = False,
    after: Callable[[GameState, Action], None] | None = None,
) -> Replay:
    """Replay ``recorded`` (``calls``: a step entry's recorded calls) up to ``until_turn`` (default: the end).

    ``start``: a saved state of the same game to begin from (default: a new game, which replays the opening); only the
    actions after its turn are replayed, and only the calls of those turns are served (ValueError for another game's
    state). ``stop_at_divergence``: stop after the first action whose requests differ from the recording. ``after``:
    called with the game after each action (e.g. to save the state at chosen turns)."""
    if start is None:
        first = -1  # the opening (turn 0) is replayed too
        if recorded.mode == GameMode.CHAT and recorded.chat is not None:
            game = new_chat_game(
                recorded.base, recorded.chat.card, recorded.greeting, game_id=recorded.game_id
            )
        else:
            game = new_game(
                recorded.base,
                recorded.card_first_mes,
                recorded.greeting,
                game_id=recorded.game_id,
            )
        game.created_at = recorded.created_at
    else:
        if start.game_id != recorded.game_id:
            msg = f"the saved state is of game {start.game_id}, not of {recorded.game_id}"
            raise ValueError(msg)
        first, game = start.turn, start
    cassette = Cassette([(t, c) for t, c in recorded_calls(recorded, calls) if t > first])
    cassette.bind(lambda: game.turn)
    cassette.neutral["director"] = lambda: no_direction(game)
    # TASK-088.3: a game recorded before the choice check finds nothing to fix
    cassette.neutral["choice_check"] = lambda: {"choices_made": [], "reopened": []}
    # TASK-089: a game recorded before the list of open terms, or with the store on, lists none
    cassette.neutral["terms"] = lambda: {"terms": []}
    # TASK-091: a game recorded before the direction has none: the empty answer keeps the version before
    cassette.neutral["direction"] = dict
    # TASK-092: a game recorded before the play layer marks nothing at its closes
    cassette.neutral["play_layer"] = dict
    # TASK-121.3: a game recorded before the came-out call keeps nothing at its closes
    cassette.neutral["came_out"] = dict
    ctx = TurnContext(replay_models(settings, cassette, recorded), settings)
    todo = [
        a
        for a in actions(recorded)
        if a.turn > first and (until_turn is None or a.turn <= until_turn)
    ]
    result = Replay(game, cassette, todo, start_turn=max(first, 0))
    for action in todo:
        await _play(game, ctx, action)
        result.done += 1
        if after is not None:
            after(game, action)
        if stop_at_divergence and cassette.divergences:
            break
    if result.done == len(todo):
        cassette.divergences.extend(cassette.unused(until_turn=until_turn))
    return result


# --- comparing states -------------------------------------------------------------------------------------------

GAME_MASK = frozenset(
    {"seq", "epoch", "created_at", "busy", "current_step", "swipe_index", "swipe_count"}
)
ENTRY_MASK = frozenset({"seq", "streaming"})
STEP_MASK = frozenset({"trace", "call_count", "seconds", "data_in_trace"})
# a replay serves the recorded latencies too; ``replayed`` is the one field that says a call came from a replay
CALL_MASK: frozenset[str] = frozenset({"replayed"})


def _mask_timings(data: object) -> None:
    """Drop the wall-clock ``ms`` of the local model's traces from a step's data (an actor's ``memory``; in games
    before TASK-079 also the commit's ``nlp_names`` and the editor's ``nlp``): the time a model took is not part of
    the game's state."""
    if not isinstance(data, dict):
        return
    nlp, names = data.get("nlp"), data.get("nlp_names")
    found = [data.get("memory")]
    found += list(nlp.values()) if isinstance(nlp, dict) else []
    found += list(names.values()) if isinstance(names, dict) else []
    for trace in found:
        if isinstance(trace, dict):
            trace.pop("ms", None)


def normalized(game: GameState, calls: Callable[[Entry], list[LLMCall]] | None = None) -> dict:
    """``game`` as plain JSON with its steps' calls, without what a replay cannot reproduce (see the module doc).

    ``calls``: where a step's calls are (default: on the step, as in a game played in this process)."""
    data = game.model_dump(mode="json", exclude=set(GAME_MASK))
    for entry, raw in zip(game.transcript, data["transcript"], strict=True):
        for key in ENTRY_MASK:
            raw.pop(key, None)
        step = raw.get("step")
        if step is None or entry.step is None:
            continue
        for key in STEP_MASK:
            step.pop(key, None)
        _mask_timings(step.get("data"))
        found = calls(entry) if calls else entry.step.calls
        step["calls"] = [c.model_dump(mode="json", exclude=set(CALL_MASK)) for c in found]
    return data


def differences(a: object, b: object, *, limit: int = 50, path: str = "") -> list[str]:
    """Where two JSON values differ, as ``path: a != b`` lines (at most ``limit``)."""
    out: list[str] = []

    def walk(x: object, y: object, where: str) -> None:
        if len(out) >= limit or x == y:
            return
        if isinstance(x, dict) and isinstance(y, dict):
            for k in [*x, *(k for k in y if k not in x)]:
                walk(x.get(k, "<missing>"), y.get(k, "<missing>"), f"{where}.{k}")
            return
        if isinstance(x, list) and isinstance(y, list) and len(x) == len(y):
            for i, (xi, yi) in enumerate(zip(x, y, strict=True)):
                walk(xi, yi, f"{where}[{i}]")
            return
        out.append(f"{where or '.'}: {_short(x)} != {_short(y)}")

    walk(a, b, path)
    return out


def _short(value: object, width: int = 160) -> str:
    text = json.dumps(value, ensure_ascii=False) if not isinstance(value, str) else repr(value)
    if isinstance(value, list):
        text = f"[{len(value)} items] {text}"
    return text if len(text) <= width else text[: width - 1] + "…"


# --- the command line -------------------------------------------------------------------------------------------


def _load(game_dir: Path) -> tuple[GameState, Callable[[Entry], list[LLMCall]]]:
    """A saved game, its steps' whole records read back from its trace files (TASK-066), and where its calls are."""
    game = load_game(json.loads((game_dir / "state.json").read_text(encoding="utf-8")))
    return traces.with_data(game_dir, game), lambda entry: traces.calls(game_dir, entry)


def _calls_from(
    start_calls: Callable[[Entry], list[LLMCall]] | None, start_turn: int
) -> Callable[[Entry], list[LLMCall]] | None:
    """Where the calls of a replayed game's steps are: for the turns up to the state it started from, in that state's
    trace files; for the others, on the steps. None: all on the steps (a replay from the opening)."""
    if start_calls is None:
        return None
    return lambda entry: (
        start_calls(entry) if entry.turn <= start_turn else (entry.step.calls if entry.step else [])
    )


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="python -m agentic_tavern.replay", description=__doc__.split("\n\n")[0]
    )
    ap.add_argument("game_dir", type=Path, help="a saved game's folder (state.json and traces/)")
    ap.add_argument(
        "--config",
        type=Path,
        help="the tavern.toml the game was played with (default: as the server)",
    )
    ap.add_argument(
        "--from",
        dest="start",
        type=Path,
        help="start from this saved game folder (state.json and traces/, as --save writes) instead of the opening",
    )
    ap.add_argument("--until", type=int, help="stop after this turn")
    ap.add_argument("--save", type=Path, help="save the replayed game into this games folder")
    ap.add_argument(
        "--keep-going", action="store_true", help="do not stop at the first divergent action"
    )
    ap.add_argument(
        "--show", type=int, default=20, help="divergences and differences to print (default 20)"
    )
    args = ap.parse_args(argv)

    paths = Paths.from_env()
    if args.config:
        paths = dataclasses.replace(paths, config=args.config)
    settings = load_settings(paths)
    recorded, calls = _load(args.game_dir)
    start, start_calls = _load(args.start) if args.start else (None, None)
    try:
        result = asyncio.run(
            replay(
                recorded,
                calls,
                settings,
                start=start,
                until_turn=args.until,
                stop_at_divergence=not args.keep_going,
            )
        )
    except ValueError as exc:
        sys.stderr.write(f"{exc}\n")
        return 2
    game, cassette = result.game, result.cassette
    out = sys.stdout
    where = f"from turn {result.start_turn}, " if start else ""
    out.write(
        f"{recorded.game_id}: {where}replayed {result.done} of {len(result.actions)} actions to turn {game.turn}, "
        f"{cassette.served} of {len(cassette)} recorded calls served\n"
    )
    for note in result.notes:
        out.write(f"  note: {note}\n")
    for d in result.divergences[: args.show]:
        out.write("  " + str(d).replace("\n", "\n    ") + "\n")
    if len(result.divergences) > args.show:
        out.write(f"  ... {len(result.divergences) - args.show} more divergences\n")
    diffs: list[str] = []
    compared = (
        args.until is None or args.until >= recorded.turn
    )  # else no recorded state to compare
    if compared:
        diffs = differences(
            normalized(recorded, calls),
            normalized(game, _calls_from(start_calls, result.start_turn)),
            limit=args.show + 1,
        )
        for line in diffs[: args.show]:
            out.write(f"  differs {line}\n")
        if len(diffs) > args.show:
            out.write("  ... more differences\n")
    if args.save:
        if args.start:  # the turns before the start state keep their calls in its trace files
            traces.copy(args.start, args.save / game.game_id, result.start_turn)
        GameStore(args.save).save(game)
        out.write(f"saved to {args.save / game.game_id}\n")
    identical = not result.divergences and not diffs
    state = ("differs" if diffs else "matches") if compared else "not compared (stopped early)"
    out.write(
        "identical\n"
        if identical and compared
        else f"{len(result.divergences)} divergence(s), state {state}\n"
    )
    return 0 if identical else 1


if __name__ == "__main__":
    sys.exit(main())
