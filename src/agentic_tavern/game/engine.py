"""The game loop.

One player turn = interpret -> [direct] -> schedule -> act -> adjudicate -> commit -> write -> validate.

Decision roles run on the *planner* model (JSON); the prose the player reads is written by the *writer* model
(plain text, streamed) from the Adjudicator's beat sheet. Every step is recorded as a ``step`` transcript entry
(with its LLM calls) so the UI can show the machinery between the story bubbles. The engine is pure with
respect to persistence: callers save the state.
"""

import asyncio
import os
import re
import time
from contextlib import asynccontextmanager
from datetime import datetime
from typing import TYPE_CHECKING, TypedDict

from agentic_tavern import ingest, nlp
from agentic_tavern.config import nlp_settings
from agentic_tavern.llm import LLMError, Models
from agentic_tavern.models import PLAYER_ID, DirectorArc, SceneSnapshot, SessionState, Thread

from . import prompts as P
from . import store
from . import writer as W
from .models import (
    ActorProposal,
    Adjudication,
    ArcRevision,
    BeatSheet,
    CarriedItem,
    Chapter,
    ChapterPlan,
    ContinuityCheck,
    ContinuityIssue,
    DirectorTurn,
    Entry,
    EntryKind,
    EventRecord,
    EventSource,
    GameState,
    MilestoneUpdate,
    NarrationPlan,
    NPCRuntime,
    NPCUpdate,
    PlayerAction,
    StepInfo,
)
from .writer import agency_violations

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Iterable

    from agentic_tavern.cards import NormalizedCard

VERSION = "0.3.3"
MAX_ACTORS = 2
SCHEDULE_THRESHOLD = 2.0
DIRECTOR_PERIOD = 6
MIN_BEAT_TURNS = 2  # a landed beat brings in the director only after it has had this many turns
ITEM_OVERLAP = 0.75  # carried items sharing this share of their content words are the same item
_ITEM_FILLER = frozenset(
    [
        "a",
        "an",
        "the",
        "of",
        "for",
        "with",
        "from",
        "to",
        "in",
        "on",
        "at",
        "and",
        "some",
        "her",
        "his",
        "their",
        "my",
        "your",
        "its",
        "our",
    ]
)
STALL_DIRECTOR_GAP = 2  # min turns since the director last ran before a stall re-triggers it
DRIFT_DIRECTOR_GAP = 3  # same, for arc drift
STALL_TURNS = P.STALL_TURNS
ARC_DRIFT_TURNS = P.ARC_DRIFT_TURNS
OOC_NOTES_LIMIT = 5
STREAM_TOUCH_S = 0.3
# OOC requests that the adjudicator carries out by closing the scene (no new beat from the director this turn)
CLOSING_REQUESTS = {
    "end_chapter": "end the chapter",
    "end_scene": "wrap up the scene",
    "skip_time": "skip ahead in time",
}
CONTINUITY_CHECK = os.environ.get("TAVERN_CONTINUITY_CHECK", "1").lower() not in (
    "0",
    "false",
    "no",
    "off",
)

STEP_TITLES = {
    "seed": "Seed ledger",
    "prepare": "Prepare opening",
    "opening": "Opening plan",
    "interpreter": "Interpreter",
    "director": "Director",
    "scheduler": "Scheduler",
    "adjudicator": "Adjudicator",
    "commit": "Commit",
    "writer": "Writer",
    "validate": "Validate",
    "continuity": "Continuity",
    "arc_planner": "Arc Planner",
    "epilogue": "Epilogue plan",
    "chapter_opening": "Chapter opening plan",
}


# --- transcript helpers ---------------------------------------------------------------


def _audience(game: GameState) -> list[str]:
    present = list(game.scene.present_character_ids)
    return present if PLAYER_ID in present else [*present, PLAYER_ID]


def _add(game: GameState, kind: EntryKind, **fields: object) -> Entry:
    game.seq += 1
    entry = Entry.model_validate(
        {
            "id": len(game.transcript),
            "seq": game.seq,
            "turn": game.turn,
            "scene": game.scene_index,
            "kind": kind,
            **fields,
        }
    )
    game.transcript.append(entry)
    return entry


def _npcs_present(game: GameState) -> list[str]:
    chars = P.characters(game)
    return [c for c in game.scene.present_character_ids if c in chars]


def _record_perceptions(game: GameState, entry: Entry, action: PlayerAction) -> None:
    """What each present NPC perceived of the player's input; the raw text stays for the player and omniscient roles."""
    entry.perceived = {
        cid: seen for cid in _npcs_present(game) if (seen := P.perceived_by(action, cid))
    }
    entry.audience = [*entry.perceived, PLAYER_ID]
    _touch(game, entry)


def _prose_audience(game: GameState, action: PlayerAction, res: Adjudication) -> list[str]:
    """Who may read this turn's prose later (actors' transcripts). It narrates everything the player perceived, so
    with a whisper or a private event in it, only those who shared all of it; the rest know the public part from
    their ledger events."""
    audience = _audience(game)
    shared = set(audience)
    if action.private_speech.strip():
        shared &= {*action.private_to_ids, PLAYER_ID}
    for ev in res.accepted_events:
        knowers = {*_resolve(game, ev.witness_ids), *_resolve(game, ev.actor_ids)}
        if not ev.public and PLAYER_ID in knowers:  # private, and narrated in the prose
            shared &= knowers
    return [c for c in audience if c in shared or c == PLAYER_ID]


def add_system(game: GameState, text: str) -> Entry:
    return _add(game, "system", text=text)


def _touch(game: GameState, entry: Entry) -> None:
    game.seq += 1
    entry.seq = game.seq


@asynccontextmanager
async def _step(game: GameState, name: str, title: str = "") -> AsyncIterator[StepInfo]:
    info = StepInfo(name=name, title=title or STEP_TITLES.get(name, name))
    entry = _add(game, "step", step=info)
    game.current_step = info.title
    started = time.perf_counter()
    try:
        yield info
    except Exception as exc:
        info.status = "error"
        info.summary = f"{type(exc).__name__}: {exc}"[:500]
        raise
    else:
        if info.status == "running":
            info.status = "done"
    finally:
        info.seconds = round(time.perf_counter() - started, 2)
        _touch(game, entry)


# --- id resolution ----------------------------------------------------------------------


def _resolve_one(game: GameState, raw: str, *, allow_player: bool = True) -> str | None:
    key = (raw or "").strip().lower()
    if not key:
        return None
    if key in (PLAYER_ID, game.player.name.lower(), "user", "{{user}}"):
        return PLAYER_ID if allow_player else None
    for c in game.base.characters:
        first_name = c.name.lower().split()[0] if c.name.strip() else c.id
        if key in (c.id, c.name.lower(), first_name):
            return c.id
    return None


def _resolve(game: GameState, ids: list[str], *, allow_player: bool = True) -> list[str]:
    out = []
    for raw in ids:
        cid = _resolve_one(game, raw, allow_player=allow_player)
        if cid and cid not in out:
            out.append(cid)
    return out


# --- game creation / opening -------------------------------------------------------------


def new_game(base: SessionState, card_first_mes: str = "", greeting: int = 0) -> GameState:
    """Build the initial game state from an ingested session (deterministic, no LLM).

    ``greeting``: the card opening to play (0 = its first message); ``card_first_mes`` is that opening's text. For an
    alternate opening ``base`` may still be the first message's ingestion: ``start_game`` then prepares the opening.
    """
    game_id = store.new_game_id()
    game = GameState(
        game_id=game_id,
        title=f"{base.card_name} · {base.player.name}",
        created_at=datetime.now()
        .astimezone()
        .strftime("%Y-%m-%dT%H:%M:%S"),  # local time, no offset
        card_id=base.card_id,
        run_id=base.run_id,
        player=base.player,
        base=base,
        card_first_mes=card_first_mes,
        greeting=greeting,
        version=VERSION,
    )
    apply_base(game, base)
    return game


def apply_base(game: GameState, base: SessionState) -> None:
    """(Re)set everything the ingestion decided: scene, arc, threads, NPC state and the seed ledger."""
    game.base = base
    game.scene = base.scene.model_copy(deep=True) if base.scene else SceneSnapshot()
    game.arc = base.arc.model_copy(deep=True) if base.arc else DirectorArc()
    game.threads = [t.model_copy(deep=True) for t in base.threads]
    game.thread_status = {t.id: "open" for t in base.threads}
    game.milestone_status = {m.id: "pending" for m in (base.arc.milestones if base.arc else [])}
    game.scene.present_character_ids = _resolve(game, game.scene.present_character_ids)
    if PLAYER_ID not in game.scene.present_character_ids:
        game.scene.present_character_ids.append(PLAYER_ID)
    game.npc_state = {
        c.id: NPCRuntime(
            current_intent=c.goals.immediate[0] if c.goals.immediate else "",
            stance_toward_player=c.stance_toward_player,
        )
        for c in base.characters
    }
    game.knowledge = {cid: [] for cid in [*(c.id for c in base.characters), PLAYER_ID]}
    game.ledger = []
    for i, e in enumerate(base.events, 1):
        rec = EventRecord(
            id=e.id or f"e{i}",
            turn=0,
            scene=0,
            location=e.where,
            actor_ids=_resolve(game, e.actor_ids),
            description=e.description,
            witness_ids=_resolve(game, e.witness_ids),
            public=False,
            source="seed",
        )
        game.ledger.append(rec)
        for cid in {*rec.witness_ids, *rec.actor_ids}:
            game.knowledge.setdefault(cid, []).append(rec.id)


def opening_missing(game: GameState) -> bool:
    """True while the story has no opening yet (it failed, or has not finished): only a retry makes sense then."""
    return (
        game.turn == 0
        and game.chapter == 1
        and not any(
            e.kind in ("prose", "narration") and e.text and not e.streaming for e in game.transcript
        )
    )


async def _prepare_opening(game: GameState, models: Models, card: NormalizedCard) -> None:
    """Run the player and director ingestion stages for the game's alternate opening, cache it in the run."""
    async with _step(game, "prepare", title=f"Prepare opening {game.greeting + 1}") as st:
        state = await ingest.prepare_opening(
            game.base, card, models.planner, game.greeting, trace=st.calls
        )
        ingest.save_opening(ingest.run_dir_of(game.run_id), state)
        apply_base(game, state)
        st.summary = (
            f"{len(state.threads)} threads · {len(state.arc.milestones) if state.arc else 0} milestones · "
            f"opens at {state.scene.location if state.scene else '?'}"
        )


async def _plan_narration(
    game: GameState, models: Models, purpose: str, user: str, step: str
) -> NarrationPlan:
    async with _step(game, step) as st:
        plan = await models.planner.structured(
            stage=step,
            label=f"{purpose} plan",
            system=P.narration_plan_system(game, purpose),
            user=user,
            output=NarrationPlan,
            trace=st.calls,
            temperature=0.8,
            require=("beat_sheet.moments",),
        )
        _apply_npc_updates(game, plan.npc_updates)
        if purpose in (
            "opening",
            "chapter",
        ):  # sort the opening scene's objects into "here" and "carried"
            if plan.scene_objects:
                game.scene.notable_objects = list(
                    dict.fromkeys(o.strip() for o in plan.scene_objects if o.strip())
                )
            for item in plan.player_carries:
                _carry(game, item, assumed=item.assumed)
        st.summary = (
            f"{len(plan.beat_sheet.moments)} moments · ends on: {plan.beat_sheet.closing_hook}"
        )
        st.data = plan.model_dump()
    return plan


async def start_game(game: GameState, models: Models, card: NormalizedCard | None = None) -> None:
    """Write the story's opening. ``card``: needed only when an alternate opening still has to be prepared."""
    if game.base.greeting != game.greeting:
        if card is None:
            msg = f"opening {game.greeting} is not prepared and the card is not available"
            raise ValueError(msg)
        await _prepare_opening(game, models, card)
    async with _step(game, "seed") as st:
        st.summary = f"{len(game.ledger)} seed events; " + ", ".join(
            f"{P.name_of(game, cid)} knows {len(ev)}" for cid, ev in game.knowledge.items()
        )
        st.data = {
            "events": [e.model_dump() for e in game.ledger],
            "knowledge": game.knowledge,
            "scene": game.scene.model_dump(),
            "npc_state": {k: v.model_dump() for k, v in game.npc_state.items()},
            "models": models.describe(),
        }
    plan = await _plan_narration(game, models, "opening", P.opening_user(game), "opening")
    await write_prose(game, models, plan.beat_sheet, purpose="opening")
    game.current_step = ""


# --- writer -----------------------------------------------------------------------------------


async def write_prose(
    game: GameState,
    models: Models,
    sheet: BeatSheet,
    player_text: str = "",
    purpose: str = "turn",
    facts: list[str] | None = None,
    audience: list[str] | None = None,
) -> list[str]:
    """Write the prose for ``sheet`` into a new ``prose`` entry; returns warnings for Validate.

    draft (writer) -> continuity review (planner + deterministic checks) -> [rewrite (writer) -> re-check]
    -> [a second rewrite only if the planner editor still asks for one -> final check]
    ``audience``: who perceives the prose (default: everyone present).
    """
    warnings: list[str] = []
    facts = facts or []
    previous = next(
        (e.text for e in reversed(game.transcript) if e.kind in ("prose", "narration") and e.text),
        "",
    )
    holder: dict[str, Entry] = {}
    review_warnings: list[str] = []
    try:
        text = await _draft(
            game, models, holder, sheet, player_text, purpose, warnings, audience=audience
        )
        for rewrite_on in REVIEW_MODES:
            notes, review_warnings = await _review(
                game, models, text, sheet, player_text, purpose, facts, previous, rewrite_on
            )
            if not notes:
                break
            text = await _draft(
                game, models, holder, sheet, player_text, purpose, warnings, correction=notes
            )
        warnings += review_warnings
    except Exception as exc:
        entry = holder.get("entry") or _add(game, "system")
        entry.kind, entry.streaming = "system", False
        entry.text = f"The writer failed: {type(exc).__name__}: {exc}"[:500]
        _touch(game, entry)
        raise
    entry = holder["entry"]
    entry.text, entry.streaming = text, False
    entry.speaker_ids = W.prose_speakers(game, text, sheet)
    _touch(game, entry)

    if purpose == "turn":
        warnings += [
            f"Prose may act for the player: “…{h}…”"
            for h in agency_violations(text, game.player.name, player_text)
            if not agency_violations(h, game.player.name, player_text, strong_only=True)
        ]
    missing = W.missing_speakers(game, text, sheet)
    if missing:
        warnings.append(f"Planned characters missing from the prose: {', '.join(missing)}")
    earlier = [
        e.text for e in game.transcript if e.kind in ("prose", "narration") and e is not entry
    ][-5:]
    repeats = W.repeated_phrases(text, earlier)
    if repeats:
        warnings.append("Repeated phrasing: " + " | ".join(f"“{r}”" for r in repeats))
        game.avoid_phrases = list(dict.fromkeys([*game.avoid_phrases, *repeats]))[-W.AVOID_LIMIT :]
    return warnings


async def _draft(
    game: GameState,
    models: Models,
    holder: dict,
    sheet: BeatSheet,
    player_text: str,
    purpose: str,
    warnings: list[str],
    correction: str = "",
    audience: list[str] | None = None,
) -> str:
    """One writer generation, streamed into the prose entry (created by the first draft, right after its step row)."""
    title = f"Writer · {models.writer.config.model}" + (" · rewrite" if correction else "")
    async with _step(game, "writer", title=title) as st:
        if "entry" not in holder:
            holder["entry"] = _add(
                game,
                "prose",
                text="",
                streaming=True,
                audience=_audience(game) if audience is None else audience,
                speaker_ids=W.sheet_speakers(game, sheet),
            )
        entry = holder["entry"]
        entry.text, entry.streaming = "", True
        _touch(game, entry)
        last_touch = 0.0

        def on_delta(text: str) -> None:
            nonlocal last_touch
            entry.text = text
            now = time.perf_counter()
            if now - last_touch >= STREAM_TOUCH_S:
                last_touch = now
                _touch(game, entry)

        messages = W.writer_messages(
            game, player_text, sheet, correction=correction, purpose=purpose
        )
        kwargs = {
            "stage": "writer",
            "label": f"writer ({purpose})" + (" — rewrite" if correction else ""),
            "messages": messages,
            "trace": st.calls,
            "on_delta": on_delta,
            "max_tokens": W.MAX_TOKENS.get(sheet.length, 600),
            "stop": W.writer_stops(game),
        }
        fallback = False
        try:
            text = await models.writer.prose(**kwargs)
        except LLMError as exc:
            if models.single_model:
                raise
            fallback = True
            warnings.append(
                f"Writer model failed; the planner model wrote this passage instead. ({exc})"[:500]
            )
            text = await models.planner.prose(**kwargs)
        entry.text = text
        entry.prompt = messages[-1][
            "content"
        ]  # replayed verbatim later, so the next prompt extends this one
        _touch(game, entry)
        calls = [c for c in st.calls if c.ok]
        last = calls[-1] if calls else None
        speed = (
            f" · {last.completion_tokens / last.latency_s:.0f} tok/s"
            if last and last.completion_tokens and last.latency_s
            else ""
        )
        cut = next((c.context_warning for c in st.calls if c.context_warning), "")
        if cut and not any(w.startswith(WRITER_CUT) for w in warnings):
            warnings.append(f"{WRITER_CUT}: {cut}. {CUT_ADVICE}")
        st.summary = (
            f"{len(text.split())} words{speed}"
            + (" · planner fallback" if fallback else "")
            + (" · ⚠ prompt cut by the server" if cut else "")  # details in the call's trace
        )
        st.data = {
            "beat_sheet": sheet.model_dump(),
            "model": (models.planner if fallback else models.writer).config.model,
            "purpose": purpose,
            "correction": correction,
        }
    return text


# How each continuity review may ask for a rewrite: the first check on any problem, the re-check only when the
# planner editor itself still says "rewrite" (deterministic slips then just warn), the final check never.
REVIEW_MODES = ("any", "editor", "none")
WRITER_CUT = "Writer prompt cut by the server"
CUT_ADVICE = (
    "The model did not see the start of its prompt (its instructions come first); "
    "raise the server's context size (README: Models)."
)


def _planner_cuts(game: GameState, first: int) -> list[str]:
    """Planner calls since transcript index ``first`` whose prompt the server cut (writer cuts are reported apart)."""
    return [
        f"Planner prompt cut by the server ({c.label}): {c.context_warning}. {CUT_ADVICE}"
        for e in game.transcript[first:]
        if e.kind == "step" and e.step and e.step.name != "writer"
        for c in e.step.calls
        if c.context_warning
    ]


async def _review(
    game: GameState,
    models: Models,
    text: str,
    sheet: BeatSheet,
    player_text: str,
    purpose: str,
    facts: list[str],
    previous: str,
    rewrite_on: str = "any",
) -> tuple[str, list[str]]:
    """Continuity review of a draft: deterministic checks plus (optionally) the planner as editor.

    ``rewrite_on`` (see REVIEW_MODES): "any" problem asks for a rewrite (first check), only the planner "editor"'s
    own rewrite verdict does (re-check), or "none" (final check).
    Returns (correction notes for a rewrite - empty if none is requested, warnings).
    """
    # Mechanical problems (quotes, third person, pasted input) always count. Keyword hits on the player's actions
    # are only *suspects*: the regex cannot tell "you nod" from "she waits until you answer", so when the planner
    # editor runs it judges them; without the editor (disabled or failed) they count as problems, as before.
    problems = W.quote_issues(text, sheet) + W.pov_issues(text, game.player.name)
    if purpose == "turn":
        problems += W.echoes_player(text, player_text)
    suspects = _agency_suspects(game, text, player_text) if purpose == "turn" else []
    keyword_suspects = list(suspects)
    model_suspects, missing, nlp_trace = await _model_checks(
        game, text, sheet, player_text, purpose
    )
    suspects += [m for m in model_suspects if not any(k in m for k in keyword_suspects)]
    issues: list[ContinuityIssue] = []
    judged = False
    check: ContinuityCheck | None = None
    first = rewrite_on == REVIEW_MODES[0]
    title = "Continuity" + ("" if first else " · re-check")
    async with _step(game, "continuity", title=title) as st:
        if CONTINUITY_CHECK:
            try:
                check = await models.planner.structured(
                    stage="continuity",
                    label="continuity check" + ("" if first else " (re-check)"),
                    system=P.continuity_system(game),
                    user=P.continuity_user(
                        game, text, sheet, player_text, facts, previous, suspects, missing
                    ),
                    output=ContinuityCheck,
                    trace=st.calls,
                    temperature=0.2,
                )
                issues, judged = check.issues, True
            except Exception as exc:  # noqa: BLE001 - the editor is advisory: never fail the turn over it
                problems.append(f"continuity check failed ({type(exc).__name__}: {exc})"[:300])
        if (
            keyword_suspects and not judged
        ):  # the model rule's hits are only ever hints for the editor
            problems.append("writes for the player: “…" + keyword_suspects[0] + "…”")
        verdict = (
            "rewrite"
            if [p for p in problems if not p.startswith("continuity check failed")]
            else "ok"
        )
        if check is not None and (
            check.verdict == "rewrite" or (check.verdict == "minor" and verdict == "ok")
        ):
            verdict = check.verdict
        editor_rewrite = check is not None and check.verdict == "rewrite"
        rewrite = verdict == "rewrite" and (
            rewrite_on == "any" or (rewrite_on == "editor" and editor_rewrite)
        )
        notes = _correction(game, problems, issues) if rewrite else ""
        final = not first and not rewrite  # a re-check whose text ships
        found = [f"{i.kind}: {i.problem}" for i in issues] + problems
        st.summary = (
            verdict
            + (f" · {len(found)} issue(s): " + "; ".join(found) if found else "")
            + (" → rewrite" if rewrite else "")
        )[:400]
        st.data = {
            "verdict": verdict,
            "issues": [i.model_dump() for i in issues],
            "checks": problems,
            "suspects": suspects,
            "rewrite": rewrite,
            "notes": notes,
            "final": final,
            "rewrite_on": rewrite_on,
            "llm": CONTINUITY_CHECK,
        } | ({"nlp": nlp_trace} if nlp_trace else {})
    warnings = []
    if not rewrite:
        prefix = "Continuity" if first else "Continuity (after rewrite)"
        warnings = [f"{prefix}: {i.kind} — {i.problem} (“{i.quote[:80]}”)" for i in issues]
        warnings += [f"{prefix}: {pr}" for pr in problems]
    return notes, warnings


async def _model_checks(
    game: GameState, text: str, sheet: BeatSheet, player_text: str, purpose: str
) -> tuple[list[str], list[str], dict]:
    """[nlp] agency and moments: (sentences that may act for the player, planned moments that may be missing,
    a trace for the step data). Both are hints for the editor; a model that cannot run adds nothing."""
    s = nlp_settings()
    found: list[str] = []
    missing: list[str] = []
    trace: dict = {}
    if s.agency and purpose == "turn":
        hits, ms = await nlp.run(nlp.agency, text, game.player.name, player_text)
        trace["agency"] = {"hits": hits, "ms": ms}
        found = hits or []
    if s.moments and sheet.moments:
        who = [
            game.player.name
            if m.who in (PLAYER_ID, "you")
            else P.name_of(game, m.who)
            if m.who
            else ""
            for m in sheet.moments
        ]
        hyps = [
            nlp.moment_hypotheses(w, m.does, m.says, m.key_phrase, game.player.name)
            for w, m in zip(who, sheet.moments, strict=True)
        ]
        scores, ms = await nlp.run(nlp.moment_scores, text, game.player.name, hyps)
        trace["moments"] = {"scores": scores, "threshold": s.moment_threshold, "ms": ms}
        for w, m, sc in zip(who, sheet.moments, scores or [], strict=False):
            if sc is not None and sc > s.moment_threshold:
                said = f"; says: {m.says}" if m.says else ""
                phrase = f'; key phrase: "{m.key_phrase}"' if m.key_phrase else ""
                missing.append(f"{w or 'The world'}: {m.does}{said}{phrase}".replace(": ;", ":"))
    return found, missing, trace


async def _recall(
    game: GameState, picked: list[str], action: PlayerAction
) -> tuple[dict[str, list[EventRecord]], dict[str, dict]]:
    """[nlp] memory: for each acting NPC, the older events most similar to this beat, filling the [game] budget its
    shorter recent window leaves (``P.recall_candidates``). An NPC is left out (the plain cap) if the model fails."""
    recalled: dict[str, list[EventRecord]] = {}
    trace: dict[str, dict] = {}
    for cid in picked:
        older, k = P.recall_candidates(game, cid)
        if not older or not k:
            recalled[cid], trace[cid] = [], {"recalled": [], "candidates": len(older), "ms": 0}
            continue
        sims, ms = await nlp.run(
            nlp.rank, P.memory_query(game, cid, action), [e.description for e in older]
        )
        if sims is None:
            continue
        best = sorted(range(len(older)), key=lambda i: -sims[i])[:k]
        recalled[cid] = [older[i] for i in sorted(best)]  # in ledger order
        trace[cid] = {"recalled": [e.id for e in recalled[cid]], "candidates": len(older), "ms": ms}
    return recalled, trace


async def _speech_names(action: PlayerAction) -> tuple[dict[str, list[str]] | None, dict]:
    """[nlp] names: NER over the player's speech, by utterance (None if the model cannot run: the heuristic)."""
    out: dict[str, list[str]] = {}
    trace: dict = {}
    for words in {action.speech.strip(), action.private_speech.strip()} - {""}:
        found, ms = await nlp.run(nlp.names, words)
        if found is None:
            return None, {"error": "model unavailable"}
        out[words] = found
        trace[words[:80]] = {"names": found, "ms": ms}
    return out, trace


def _not_cast(names: list[str], cast: list[str]) -> list[str]:
    """Names that are not (made only of words of) the cast's or the player's names."""
    words = {w.lower() for c in cast for w in re.findall(r"[\w'-]+", c)}
    return [n for n in names if not all(w.lower() in words for w in re.findall(r"[\w'-]+", n))]


def _agency_suspects(game: GameState, text: str, player_text: str) -> list[str]:
    """Prose fragments where a strong verb follows "you"/the player's name and the player did not type it."""
    return agency_violations(text, game.player.name, player_text, strong_only=True)


def _correction(
    game: GameState, problems: list[str], issues: Iterable[ContinuityIssue] = ()
) -> str:
    notes = []
    for p in problems:
        if p.startswith("writes for the player"):
            notes.append(
                f"do NOT write anything {game.player.name} says, does, decides or feels — only the world and the other characters"
            )
        elif "no quoted speech" in p or "unbalanced" in p:
            notes.append('put every spoken line in "double quotes"')
        elif p.startswith(W.THIRD_PERSON):
            notes.append(
                f'write in the second person: outside dialogue {game.player.name} is always "you", '
                f'never "{game.player.name}"'
            )
        elif p.startswith(W.ECHO):
            notes.append(
                f"do not restate {game.player.name}'s own words or actions; continue from them"
            )
    notes.extend(i.fix or f"fix this: {i.problem}" for i in issues)
    return "; ".join(dict.fromkeys(n.strip().rstrip(".") for n in notes if n.strip()))


# --- turn ------------------------------------------------------------------------------------


async def run_turn(game: GameState, text: str, models: Models) -> None:
    game.turn += 1
    game.version = VERSION
    first = len(game.transcript)
    player_entry = _add(game, "player", text=text, audience=_audience(game))

    # 1. interpret
    async with _step(game, "interpreter") as st:
        action = await models.planner.structured(
            stage="interpreter",
            label="interpret player input",
            system=P.system(game, P.INTERPRETER_SYSTEM),
            user=P.interpreter_user(game, text),
            output=PlayerAction,
            trace=st.calls,
            temperature=0.3,
            require=("summary",),
        )
        action.addressed_character_ids = _resolve(
            game, action.addressed_character_ids, allow_player=False
        )
        action.target_ids = _resolve(game, action.target_ids, allow_player=False)
        action.private_to_ids = _resolve(game, action.private_to_ids, allow_player=False)
        _record_perceptions(game, player_entry, action)
        if action.ooc_request != "none" and not action.ooc_note:
            action.ooc_note = " ".join(m.group(0) for m in W.OOC_PATTERN.finditer(text)) or text
        if action.ooc_request == "steer" and action.ooc_note:
            game.ooc_notes = [*game.ooc_notes, action.ooc_note.strip()][-OOC_NOTES_LIMIT:]
        flagged = [e for e in action.proposed_events if e.feasibility != "ok"]
        st.summary = f"{action.materiality} · {action.summary}" + (
            f" · {len(flagged)} questionable/impossible" if flagged else ""
        )
        if action.ooc_request != "none":
            st.summary += f" · OOC {action.ooc_request}: {action.ooc_note}"
        st.data = action.model_dump()

    # 2. direct (only when warranted)
    urgent: set[str] = set()
    exits: list[str] = []
    reason = director_reason(game, action)
    async with _step(game, "director") as st:
        if action.ooc_request in CLOSING_REQUESTS:
            st.status = "skipped"
            st.summary = f"skipped — the player asked to {CLOSING_REQUESTS[action.ooc_request]}"
            st.data = {"pacing": P.pacing(game)}
        elif not reason:
            st.status = "skipped"
            beat = game.current_beat.description if game.current_beat else "(none)"
            st.summary = f"skipped — beat still in progress: {beat}"
            st.data = {"pacing": P.pacing(game)}
        else:
            direction = await models.planner.structured(
                stage="director",
                label="director turn",
                system=P.system(game, P.DIRECTOR_SYSTEM),
                user=P.director_user(game, action, reason),
                output=DirectorTurn,
                trace=st.calls,
                temperature=0.8,
                require=("candidates",),
            )
            urgent, exits, revision, threads = _apply_director(game, direction)
            beat = game.current_beat
            if beat is None:  # _apply_director always sets it
                raise RuntimeError("director produced no current beat")
            st.summary = (
                f"{reason} → {beat.kind}/{beat.pressure}: {beat.description}"
                + (" · ARC REVISED" if revision else "")
                + (f" · new threads: {', '.join(threads)}" if threads else "")
            )
            st.data = direction.model_dump() | {"reason": reason, "pacing": P.pacing(game)}

    # 3. schedule
    async with _step(game, "scheduler") as st:
        scores, picked = schedule(game, action, urgent)
        st.summary = ", ".join(f"{s['name']} {s['score']:g}" for s in scores) or "no NPCs present"
        st.summary += f" · picked: {', '.join(P.name_of(game, c) for c in picked) or 'nobody'}"
        st.data = {
            "scores": scores,
            "picked": picked,
            "threshold": SCHEDULE_THRESHOLD,
            "max_actors": MAX_ACTORS,
        }

    # 4. actors (parallel, each with only its own view of the world)
    proposals: dict[str, ActorProposal] = {}
    recalled, memory = await _recall(game, picked, action) if nlp_settings().memory else ({}, {})

    async def act(cid: str) -> None:
        async with _step(game, f"actor:{cid}", title=f"Actor · {P.name_of(game, cid)}") as st:
            proposal = await models.planner.structured(
                stage="actor",
                label=f"actor: {P.name_of(game, cid)}",
                system=P.actor_system(game, cid),
                user=P.actor_user(game, cid, action, recalled.get(cid)),
                output=ActorProposal,
                trace=st.calls,
                temperature=0.8,
                require=("intent",),
            )
            proposals[cid] = proposal
            said = f"says: {proposal.speech_intent}" if proposal.speech_intent else ""
            st.summary = " ".join(
                x
                for x in (
                    f"[{proposal.mood}]",
                    proposal.intent,
                    said,
                    proposal.action and f"*{proposal.action}*",
                )
                if x
            )
            st.data = proposal.model_dump() | ({"memory": memory[cid]} if cid in memory else {})

    await asyncio.gather(*(act(cid) for cid in picked), return_exceptions=True)
    proposals = {cid: proposals[cid] for cid in picked if cid in proposals}  # stable order

    # 5. adjudicate
    async with _step(game, "adjudicator") as st:
        res = await models.planner.structured(
            stage="adjudicator",
            label="adjudicate beat",
            system=P.system(game, P.ADJUDICATOR_SYSTEM),
            user=P.adjudicator_user(game, action, proposals, exits),
            output=Adjudication,
            trace=st.calls,
            temperature=0.6,
            require=("beat_sheet.closing_hook",),
        )
        st.summary = (
            f"beat {res.beat_status} · {len(res.accepted_events)} events, {len(res.rejected)} rejected"
            + (" · scene closed" if res.scene_closed else "")
            + f" · {res.turn_summary}"
        )
        st.data = res.model_dump()

    # 6. commit (before writing, so a writer failure never loses the turn's state)
    async with _step(game, "commit") as st:
        names, names_trace = await _speech_names(action) if nlp_settings().names else (None, {})
        changes = commit(game, proposals, res, action, names=names)
        if exits:
            changes["planned_exits"] = [P.name_of(game, c) for c in exits]
        st.summary = (
            "; ".join(
                f"{k}: {len(v) if isinstance(v, list) else v}" for k, v in changes.items() if v
            )
            or "no changes"
        )
        st.data = changes | ({"nlp_names": names_trace} if names_trace else {})

    # 7. write
    writer_warnings = await write_prose(
        game,
        models,
        res.beat_sheet,
        player_text=W.strip_ooc(text),
        facts=[e.description for e in res.accepted_events],
        audience=_prose_audience(game, action, res),
    )
    if game.arc_state == "awaiting_choice":
        _add(
            game,
            "chapter",
            text=f"Chapter {game.chapter} complete"
            + (f" — {game.finale_ending}" if game.finale_ending else ""),
        )

    # 8. validate
    async with _step(game, "validate") as st:
        warnings = (
            writer_warnings + validate_turn(game, proposals, res) + _planner_cuts(game, first)
        )
        st.summary = f"{len(warnings)} warning(s)" if warnings else "ok"
        st.data = {"warnings": warnings}
    game.current_step = ""


# --- director --------------------------------------------------------------------------------


def director_reason(game: GameState, action: PlayerAction) -> str:
    if game.arc_state == "finale" and not game.finale_ending:
        return "arc complete — stage the finale"
    if game.force_director:
        return "scene start" + (
            f" (after the player asked to {game.pending_ooc})" if game.pending_ooc else ""
        )
    if action.ooc_request == "steer":
        return "player's out-of-character request"
    if action.leaves_scene or action.materiality == "scene_change":
        return "player changes the scene"
    if game.beat_status == "blocked" or (
        game.beat_status == "landed" and game.turn - game.beat_turn >= MIN_BEAT_TURNS
    ):  # beats span turns: a beat that "landed" on its first turn still gets a turn to unfold
        return f"previous beat {game.beat_status}"
    if game.turn - game.last_director_turn >= DIRECTOR_PERIOD:
        return "periodic check"
    if (
        game.turn - game.last_advance_turn >= STALL_TURNS
        and game.turn - game.last_director_turn >= STALL_DIRECTOR_GAP
    ):
        return f"story idling ({game.turn - game.last_advance_turn} turns without a consequential change)"
    if (
        game.turn - game.last_arc_turn >= ARC_DRIFT_TURNS
        and game.turn - game.last_director_turn >= DRIFT_DIRECTOR_GAP
    ):
        return f"the player is following their own path ({game.turn - game.last_arc_turn} turns away from the arc) — adapt the arc"
    return ""


def _apply_director(
    game: GameState, d: DirectorTurn
) -> tuple[set[str], list[str], ArcRevision | None, list[str]]:
    if d.candidates:
        game.current_beat = d.candidates[max(0, min(d.chosen_index, len(d.candidates) - 1))]
        game.beat_history.append(game.current_beat.kind)
        game.pressure_history.append(game.current_beat.pressure)
        if (
            game.current_beat.surprise_id
            and game.current_beat.surprise_id not in game.used_surprise_ids
        ):
            game.used_surprise_ids.append(game.current_beat.surprise_id)
        game.beat_status = "in_progress"
        game.beat_turn = game.turn
    if d.scene_goal:
        game.scene.scene_goal = d.scene_goal
    if game.arc_state == "finale" and not game.finale_ending:
        game.finale_ending = d.finale_ending or (
            game.current_beat.description if game.current_beat else "the finale"
        )
        game.finale_turn = game.turn
    game.actor_directions = {}
    for ad in d.actor_directions:
        cid = _resolve_one(game, ad.character_id, allow_player=False)
        if cid and ad.note:
            game.actor_directions[cid] = ad.note
    entering = [
        c
        for c in _resolve(game, d.enter_character_ids, allow_player=False)
        if c not in game.scene.present_character_ids
    ]
    game.scene.present_character_ids.extend(entering)
    _apply_milestone_updates(game, d.milestone_updates)

    revision = None
    if d.arc_revision_reason and d.new_milestones:
        kept = [m for m in game.arc.milestones if game.milestone_status.get(m.id) == "reached"]
        replaced = [m.id for m in game.arc.milestones if m not in kept]
        taken = {m.id for m in kept}
        for m in d.new_milestones:
            if not m.id or m.id in taken or m.id in replaced:
                m.id = f"r{game.turn}-{len(taken) + 1}"
            taken.add(m.id)
            game.milestone_status[m.id] = "pending"
        for mid in replaced:
            game.milestone_status[mid] = "abandoned"
        game.arc.milestones = kept + d.new_milestones
        revision = ArcRevision(
            turn=game.turn, reason=d.arc_revision_reason, replaced_milestones=replaced
        )
        game.arc_revisions.append(revision)
        if game.arc_state == "finale":  # a revised arc has open milestones again
            game.arc_state, game.finale_ending = "active", ""
        game.last_arc_turn = game.turn

    threads = add_threads(game, d.new_threads, prefix=f"p{game.turn}")
    if threads:
        game.last_arc_turn = game.turn  # the arc has adapted to the player's path

    game.last_director_turn = game.turn
    game.force_director = False
    game.pending_ooc = ""
    urgent = set(_resolve(game, d.urgent_character_ids, allow_player=False)) | set(entering)
    exits = _resolve(game, d.exit_character_ids, allow_player=False)
    return urgent, exits, revision, threads


def add_threads(game: GameState, threads: Iterable[Thread], prefix: str) -> list[str]:
    """Add new threads with unique ids (status open); returns their ids."""
    added = []
    for i, t in enumerate(threads, 1):
        if not t.title:
            continue
        if not t.id or t.id in game.thread_status:
            t.id = f"{prefix}{chr(96 + i)}"
            n = 2
            while t.id in game.thread_status:
                t.id, n = f"{prefix}{chr(96 + i)}{n}", n + 1
        t.involved_character_ids = _resolve(game, t.involved_character_ids)
        game.threads.append(t)
        game.thread_status[t.id] = "open"
        added.append(t.id)
    return added


def _apply_milestone_updates(game: GameState, updates: Iterable[MilestoneUpdate]) -> list[str]:
    known = {m.id for m in game.arc.milestones}
    progressed = []
    for u in updates:
        if u.milestone_id in known and game.milestone_status.get(u.milestone_id) != u.status:
            game.milestone_status[u.milestone_id] = u.status
            if u.status in ("reached", "active"):
                progressed.append(u.milestone_id)
            if u.status == "reached":
                game.last_milestone_turn = game.turn
    if progressed:
        game.last_advance_turn = game.last_arc_turn = game.turn
    return progressed


def _apply_npc_updates(game: GameState, updates: Iterable[NPCUpdate]) -> None:
    for u in updates:
        cid = _resolve_one(game, u.character_id, allow_player=False)
        if cid:
            rt = game.npc_state.setdefault(cid, NPCRuntime())
            rt.mood = u.mood or rt.mood
            rt.stance_toward_player = u.stance_toward_player or rt.stance_toward_player


def arc_complete(game: GameState) -> bool:
    ms = game.arc.milestones
    return bool(ms) and all(game.milestone_status.get(m.id) in ("reached", "abandoned") for m in ms)


# --- scheduler -------------------------------------------------------------------------------


class ScheduleScore(TypedDict):
    id: str
    name: str
    score: float
    parts: dict[str, float]


def schedule(
    game: GameState, action: PlayerAction, urgent: set[str]
) -> tuple[list[ScheduleScore], list[str]]:
    """Score present NPCs; pick up to MAX_ACTORS above the threshold (zero is a valid answer)."""
    chars = P.characters(game)
    scores: list[ScheduleScore] = []
    for cid in game.scene.present_character_ids:
        if cid not in chars:
            continue
        parts: dict[str, float] = {}
        if cid in action.addressed_character_ids:
            parts["addressed"] = 5
        if cid in action.target_ids:
            parts["targeted"] = 3
        if cid in urgent:
            parts["director"] = 2
        if chars[cid].role == "primary":
            parts["primary"] = 1
        last = game.npc_state[cid].last_spoke_turn if cid in game.npc_state else -1
        since = game.turn - last if last >= 0 else game.turn
        parts["fairness"] = min(3.0, 0.5 * since)
        scores.append(
            {
                "id": cid,
                "name": chars[cid].name,
                "score": round(sum(parts.values()), 2),
                "parts": parts,
            }
        )
    scores.sort(key=lambda s: s["score"], reverse=True)
    picked = [s["id"] for s in scores if s["score"] >= SCHEDULE_THRESHOLD][:MAX_ACTORS]
    return scores, picked


# --- commit ------------------------------------------------------------------------------------


def _item_words(name: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9']+", name.lower()) if w not in _ITEM_FILLER}


def _same_item(a: str, b: str) -> float:
    """How alike two carried-item names are: 1.0 identical, 0 unrelated (share of the shorter's content words)."""
    if a.strip().lower() == b.strip().lower():
        return 1.0
    x, y = _item_words(a), _item_words(b)
    return len(x & y) / min(len(x), len(y)) if x and y else 0.0


def _find_item(items: list[CarriedItem], name: str) -> CarriedItem | None:
    """The carried item ``name`` refers to: the most alike one, if alike enough ("a refuel chit for an unpaid berth"
    is "the refuel chit for the berth she has not yet paid")."""
    best = max(items, key=lambda i: _same_item(i.name, name), default=None)
    return best if best and _same_item(best.name, name) >= ITEM_OVERLAP else None


def _carry(game: GameState, item: CarriedItem, *, assumed: bool = False) -> str:
    """Add ``item`` to the inventory, replacing the same item in an older wording or state (an assumed item the
    player now has becomes confirmed); returns a change note. ``assumed``: the opening only implied it."""
    item = CarriedItem(name=item.name.strip(), concealed=item.concealed, assumed=assumed)
    if not item.name:
        return ""
    marks = (" (hidden)" if item.concealed else "") + (" (assumed)" if assumed else "")
    old = _find_item(game.inventory, item.name)
    if old is None:
        game.inventory.append(item)
        return f"+ carried: {item.name}{marks}"
    if old == item:
        return ""
    game.inventory[game.inventory.index(old)] = item
    if old.assumed and not assumed and old.name == item.name:
        return f"✓ carried: {item.name} (confirmed)"
    return f"~ carried: {old.name} → {item.name}{marks}"


def _unrecorded_speech(
    game: GameState,
    action: PlayerAction,
    res: Adjudication,
    names: dict[str, list[str]] | None = None,
) -> list[tuple[str, list[str]]]:
    """The player's words that name something (a person, a place, a thing they coined) no accepted event mentions,
    with who heard them. The adjudicator should record such facts; this is the backstop that keeps the names."""
    recorded = " ".join(ev.description for ev in res.accepted_events).lower()
    cast = [c.name for c in game.base.characters] + [game.player.name]
    private = action.private_speech.strip()
    speech = action.speech.strip()
    if private and private in speech:  # the interpreter copied the whisper into speech as well
        speech = ""
    out = []
    for words, heard in (
        (speech, _audience(game)),
        (private, [*action.private_to_ids, PLAYER_ID]),
    ):
        # NER adds what the regex misses (a one-word name opening a sentence) but misses coined names the regex keeps
        # ("the Ashwren Page"; 0.3.1 + NLP long games), so it only ever adds to the regex
        found = W.proper_nouns(words, exclude=cast)
        if names is not None and words in names:
            found = list(dict.fromkeys([*_not_cast(names[words], cast), *found]))
        if any(not re.search(rf"(?<!\w){re.escape(n.lower())}(?!\w)", recorded) for n in found):
            out.append((words, heard))
    return out


def commit(
    game: GameState,
    proposals: dict[str, ActorProposal],
    res: Adjudication,
    action: PlayerAction | None = None,
    names: dict[str, list[str]] | None = None,
) -> dict:
    """Apply an adjudicated beat to the state. ``action`` is the player's interpreted input (None: a beat without one).

    ``names``: the names in the player's speech found by NER (``[nlp] names``), by utterance; None: the heuristic.
    """
    ooc = action.ooc_request if action else "none"
    chars = P.characters(game)
    if (
        ooc in CLOSING_REQUESTS and not res.scene_closed
    ):  # the player asked for it: not the adjudicator's call
        res.scene_closed = True
        res.scene_summary = res.scene_summary or res.turn_summary
    present = set(game.scene.present_character_ids) | {PLAYER_ID}
    counter = 0
    added: list[str] = []

    def add_event(
        description: str,
        actors: list[str],
        witnesses: list[str],
        *,
        public: bool,
        source: EventSource,
    ) -> None:
        nonlocal counter
        counter += 1
        rec = EventRecord(
            id=f"T{game.turn}.{counter}",
            turn=game.turn,
            scene=game.scene_index,
            location=game.scene.location,
            actor_ids=actors,
            description=description,
            witness_ids=witnesses,
            public=public,
            source=source,
        )
        game.ledger.append(rec)
        for cid in {*witnesses, *actors}:
            game.knowledge.setdefault(cid, []).append(rec.id)
        added.append(
            f"{rec.id} [{source}] {description} — known by {', '.join(P.name_of(game, w) for w in sorted({*witnesses, *actors}))}"
        )

    for ev in res.accepted_events:
        actors = _resolve(game, ev.actor_ids)
        witnesses = _resolve(game, ev.witness_ids)
        if ev.public and not witnesses:  # explicit witness lists win: people may have left mid-beat
            witnesses = sorted(present)
        if actors == [PLAYER_ID]:
            source: EventSource = "player"
        elif actors and all(a in chars for a in actors):
            source = "npc"
        else:
            source = "gm"
        add_event(ev.description, actors, witnesses, public=ev.public, source=source)

    for words, heard in _unrecorded_speech(game, action, res, names) if action else []:
        add_event(
            f'{game.player.name} said: "{words}"',
            [PLAYER_ID],
            heard,
            public=heard == _audience(game),
            source="player",
        )

    rejected_sources = {_resolve_one(game, r.source) for r in res.rejected}
    reveals = []
    for cid, p in proposals.items():
        if cid in rejected_sources:
            continue
        for rv in p.reveals:
            recipients = _resolve(game, rv.recipient_ids)
            if rv.fact and recipients:
                add_event(
                    f"{chars[cid].name} revealed: {rv.fact}",
                    [cid],
                    recipients,
                    public=False,
                    source="reveal",
                )
                reveals.append(rv.fact)

    scene_changes = []
    su = res.scene_update
    moved = False
    for field in ("location", "time", "atmosphere"):
        value = getattr(su, field).strip()
        if value and value != getattr(game.scene, field):
            setattr(game.scene, field, value)
            scene_changes.append(f"{field} → {value}")
            moved = moved or field == "location"
    for cid in _resolve(game, su.add_present_ids):
        if cid not in game.scene.present_character_ids:
            game.scene.present_character_ids.append(cid)
            scene_changes.append(f"+ {P.name_of(game, cid)}")
    for cid in _resolve(game, su.remove_present_ids, allow_player=False):
        if cid in game.scene.present_character_ids:
            game.scene.present_character_ids.remove(cid)
            scene_changes.append(f"− {P.name_of(game, cid)}")  # noqa: RUF001 - deliberate minus sign in UI text
    # notable things belong to the place: a new complete list replaces the old one, a new place starts empty
    objects = list(dict.fromkeys(o.strip() for o in su.objects if o.strip()))
    if objects and objects != game.scene.notable_objects:
        game.scene.notable_objects = objects
        scene_changes.append(f"objects → {'; '.join(objects)}")
    elif moved and game.scene.notable_objects:
        game.scene.notable_objects = []
        scene_changes.append("objects cleared (new location)")
    # what the player carries goes with them; losses first, so "lose the old version + gain the new" replaces it
    for item in su.player_loses:
        found = _find_item(game.inventory, item)
        if found:
            game.inventory.remove(found)
            scene_changes.append(f"− carried: {found.name}")  # noqa: RUF001 - deliberate minus sign in UI text
    scene_changes += [note for gained in su.player_gains if (note := _carry(game, gained))]

    thread_changes = []
    for u in res.thread_updates:
        if u.thread_id in game.thread_status and game.thread_status[u.thread_id] != u.status:
            game.thread_status[u.thread_id] = u.status
            thread_changes.append(
                f"{u.thread_id} → {u.status}" + (f" ({u.note})" if u.note else "")
            )
            if u.status in ("advanced", "resolved"):
                game.last_advance_turn = game.last_arc_turn = game.turn
    before = dict(game.milestone_status)
    _apply_milestone_updates(game, res.milestone_updates)
    milestone_changes = [
        f"{k} → {v}" for k, v in game.milestone_status.items() if before.get(k) != v
    ]

    _apply_npc_updates(game, res.npc_updates)
    for cid, p in proposals.items():
        rt = game.npc_state.setdefault(cid, NPCRuntime())
        rt.last_spoke_turn = game.turn
        rt.mood = p.mood or rt.mood
        rt.current_intent = p.intent or rt.current_intent

    # pacing
    if res.turn_summary:
        game.turn_summaries[game.turn] = res.turn_summary
    game.beat_status = res.beat_status
    if res.story_moved or (
        res.beat_status == "landed" and game.current_beat and game.current_beat.kind != "breather"
    ):
        game.last_advance_turn = game.turn

    closed = ""
    if res.scene_closed:
        closed = (
            res.scene_summary or f"Scene {game.scene_index + 1} ended at {game.scene.location}."
        )
        game.scene_summaries.append(closed)
        game.scene_index += 1
        game.scene_start_turn = game.turn
        game.force_director = True
        if ooc in ("end_scene", "skip_time"):
            game.pending_ooc = CLOSING_REQUESTS[ooc]

    # arc state machine: active -> finale -> awaiting_choice (or straight to awaiting_choice at the player's request)
    arc = ""
    if ooc == "end_chapter" and game.arc_state in ("active", "finale"):
        game.arc_state = "awaiting_choice"
        game.finale_ending = game.finale_ending or "closed at the player's request"
        open_ms = [
            m.id
            for m in game.arc.milestones
            if game.milestone_status.get(m.id, "pending") in ("pending", "active")
        ]
        arc = "the player ended the chapter → waiting for the player's choice" + (
            f" ({len(open_ms)} milestone(s) left open for the next chapter to re-evaluate)"
            if open_ms
            else ""
        )
    elif game.arc_state == "active" and arc_complete(game):
        game.arc_state, game.force_director, game.finale_ending = "finale", True, ""
        game.finale_turn = game.turn
        arc = "all milestones done → finale"
    elif (
        game.arc_state == "finale"
        and res.scene_closed
        and game.finale_ending
        and game.turn > game.finale_turn
    ):
        game.arc_state = "awaiting_choice"
        arc = "finale scene closed → waiting for the player's choice"

    return {
        "events": added,
        "reveals": reveals,
        "scene": scene_changes,
        "threads": thread_changes,
        "milestones": milestone_changes,
        "beat": res.beat_status,
        "scene_closed": closed,
        "arc": arc,
    }


# --- validation ---------------------------------------------------------------------------------


def validate_turn(
    game: GameState, proposals: dict[str, ActorProposal], res: Adjudication
) -> list[str]:
    warnings = []
    chars = P.characters(game)
    present = set(game.scene.present_character_ids)
    rejected = {_resolve_one(game, r.source) for r in res.rejected}
    in_sheet: set[str] = set()
    for m in res.beat_sheet.moments:
        cid = _resolve_one(game, m.who, allow_player=True)
        if cid == PLAYER_ID and (m.says or m.does):
            warnings.append(f"Beat sheet scripts the player: “{(m.says or m.does)[:80]}”")
        elif cid in chars:
            in_sheet.add(cid)
            if m.says and cid not in proposals:
                warnings.append(
                    f"Adjudicator gave lines to {chars[cid].name}, who did not act this beat."
                )
            if cid not in present and cid not in proposals:
                warnings.append(f"{chars[cid].name} appears in the beat but is not present.")
    for cid, p in proposals.items():
        if (p.speech_intent or p.action) and cid not in in_sheet and cid not in rejected:
            warnings.append(f"{chars[cid].name}'s proposal was dropped without a rejection.")
    return warnings


# --- chapters ------------------------------------------------------------------------------------


async def end_story(game: GameState, models: Models) -> None:
    """The player chose to end: plan and write an epilogue, then lock the game."""
    game.turn += 1
    _add(game, "chapter", text="Epilogue")
    plan = await _plan_narration(game, models, "epilogue", P.epilogue_user(game), "epilogue")
    await write_prose(game, models, plan.beat_sheet, purpose="epilogue")
    game.arc_state = "ended"
    _add(game, "chapter", text="The End")
    game.current_step = ""


async def continue_story(game: GameState, models: Models) -> None:
    """The player chose to continue: plan a new chapter arc from the current world, then open it."""
    game.turn += 1
    async with _step(game, "arc_planner") as st:
        plan = await models.planner.structured(
            stage="arc_planner",
            label="plan next chapter",
            system=P.system(game, P.ARC_PLANNER_SYSTEM),
            user=P.chapter_user(game),
            output=ChapterPlan,
            trace=st.calls,
            temperature=0.8,
            require=("arc.milestones", "scene.location"),
        )
        changes = apply_chapter(game, plan)
        st.summary = (
            f"Chapter {game.chapter}: {plan.title} · {len(plan.arc.milestones)} milestones · {', '.join(changes)}"
            + (
                f" · carried over {len(plan.carried_over)}, dropped {len(plan.dropped)}"
                if plan.carried_over or plan.dropped
                else ""
            )
        )
        st.data = plan.model_dump()
    _add(
        game,
        "chapter",
        text=f"Chapter {game.chapter}" + (f": {game.chapter_title}" if game.chapter_title else ""),
    )
    plan_open = await _plan_narration(
        game, models, "chapter", P.chapter_opening_user(game, plan.time_skip), "chapter_opening"
    )
    await write_prose(game, models, plan_open.beat_sheet, purpose="chapter")
    game.current_step = ""


def apply_chapter(game: GameState, plan: ChapterPlan) -> list[str]:
    game.chapters.append(
        Chapter(
            number=game.chapter,
            title=game.chapter_title,
            summary=plan.previous_summary,
            ending=game.finale_ending,
            arc=game.arc,
            milestone_status=dict(game.milestone_status),
        )
    )
    game.chapter += 1
    game.chapter_title = plan.title
    game.chapter_first_scene = len(game.scene_summaries)

    taken = set(game.milestone_status)
    for i, m in enumerate(plan.arc.milestones, 1):
        if not m.id or m.id in taken:
            m.id = f"c{game.chapter}m{i}"
        taken.add(m.id)
    game.arc = plan.arc
    game.milestone_status = {m.id: "pending" for m in plan.arc.milestones}
    new_threads = add_threads(game, plan.new_threads, prefix=f"t{game.chapter}")

    scene = plan.scene
    scene.present_character_ids = _resolve(game, scene.present_character_ids)
    if PLAYER_ID not in scene.present_character_ids:
        scene.present_character_ids.append(PLAYER_ID)
    game.scene = scene
    game.scene_start_turn = game.turn
    game.arc_state, game.finale_ending = "active", ""
    game.force_director, game.current_beat, game.beat_status = True, None, "in_progress"
    game.actor_directions = {}
    game.last_advance_turn = game.last_milestone_turn = game.last_arc_turn = game.turn
    game.chapter_first_beat = len(game.pressure_history)
    game.avoid_phrases = []
    game.pending_ooc = ""
    return [f"new threads: {', '.join(new_threads) or 'none'}", f"opens at {scene.location}"]
