"""Narration: the prose the player reads. The writer model drafts it from a beat sheet (plain text, streamed into a
``prose`` entry), a continuity review checks it (deterministic checks, ``[nlp]`` hints, the planner as editor) and
may ask for a rewrite. Openings, epilogues and chapter openings first plan their beat sheet (``plan_narration``)."""

import time
from typing import TYPE_CHECKING

from agentic_tavern import nlp
from agentic_tavern.llm.client import HIDDEN_NOTE, LLMError
from agentic_tavern.models import PLAYER_ID

from . import gauges as G
from . import places as PL
from . import prompts as P
from . import prose_checks as C
from . import writer as W
from .budget import role_budget
from .enums import PROSE_KINDS, EntryKind, Purpose, ReviewMode, StepKind, Verdict
from .llm_schemas import ContinuityCheck, NarrationPlan, UnshownEvent
from .planner_checks import strip_triggers
from .steps import ContinuityStep, WriterStep
from .transcript import add, step, touch
from .transcript import audience as everyone_present  # write_prose has an `audience` argument
from .world import apply_npc_updates, carry

if TYPE_CHECKING:
    from collections.abc import Iterable

    from .context import TurnContext
    from .llm_schemas import BeatSheet, ContinuityIssue
    from .state import Entry, GameState

STREAM_TOUCH_S = 0.3
WRITER_CUT = "Writer prompt cut by the server"
CUT_ADVICE = (
    "The model did not see the start of its prompt (its instructions come first); "
    "raise the server's context size (README: Models)."
)
WRITER_HIDDEN = "Writer tokens did not reach the text"  # TASK-049.3: the model thought out of sight


async def plan_narration(
    game: GameState, ctx: TurnContext, purpose: Purpose, user: str, step_name: str
) -> NarrationPlan:
    """The beat sheet for prose without a player turn: the opening, an epilogue, a chapter opening."""
    async with step(game, step_name) as st:
        plan = await ctx.planner.structured(
            stage=step_name,
            label=f"{purpose} plan",
            system=P.narration_plan_system(game, purpose),
            user=user,
            output=NarrationPlan,
            trace=st.calls,
            temperature=0.8,
            require=("beat_sheet.moments",),
            session=game.game_id,
        )
        apply_npc_updates(game, plan.npc_updates)
        if purpose in (Purpose.OPENING, Purpose.CHAPTER):
            # sort the opening scene's objects into "here" and "carried"
            objects, _ = strip_triggers([o.strip() for o in plan.scene_objects if o.strip()])
            if objects:
                # the things of the scene's place (TASK-037): on a chapter opening in a known place, added to them
                PL.set_things(game, objects, arriving=purpose == Purpose.CHAPTER)
            for item in plan.player_carries:
                carry(game, item, assumed=item.assumed)
        st.summary = (
            f"{len(plan.beat_sheet.moments)} moments · ends on: {plan.beat_sheet.closing_hook}"
        )
        st.data = plan.model_dump()
    return plan


async def write_prose(
    game: GameState,
    ctx: TurnContext,
    sheet: BeatSheet,
    player_text: str = "",
    purpose: Purpose = Purpose.TURN,
    facts: list[str] | None = None,
    audience: list[str] | None = None,
    unshown: list[UnshownEvent] | None = None,
) -> list[str]:
    """Write the prose for ``sheet`` into a new ``prose`` entry; returns warnings for Validate.

    draft (writer) -> continuity review (planner + deterministic checks) -> [rewrite (writer) -> re-check]
    -> [a second rewrite only if the planner editor still asks for one -> final check]
    ``audience``: who perceives the prose (default: everyone present).
    ``unshown`` (TASK-060): filled with the events the review of the prose that ships names as not shown.
    """
    warnings: list[str] = []
    facts = facts or []
    previous = next(
        (
            G.strip(game, e.text)
            for e in reversed(game.transcript)
            if e.kind in PROSE_KINDS and e.text
        ),
        "",
    )
    holder: dict[str, Entry] = {}
    review_warnings: list[str] = []
    found: list[UnshownEvent] = []  # the latest review's: the one whose prose ships
    try:
        text = await _draft(
            game, ctx, holder, sheet, player_text, purpose, warnings, audience=audience
        )
        for rewrite_on in ReviewMode:
            notes, review_warnings = await _review(
                game,
                ctx,
                text,
                sheet,
                player_text,
                purpose,
                facts,
                previous,
                rewrite_on,
                unshown_out=found,
            )
            if not notes:
                break
            text = await _draft(
                game, ctx, holder, sheet, player_text, purpose, warnings, correction=notes
            )
        warnings += review_warnings
        if unshown is not None:
            unshown.extend(found)
    except Exception as exc:
        entry = holder.get("entry") or add(game, EntryKind.SYSTEM)
        entry.kind, entry.streaming = EntryKind.SYSTEM, False
        entry.text = f"The writer failed: {type(exc).__name__}: {exc}"[:500]
        touch(game, entry)
        raise
    entry = holder["entry"]
    # TASK-036: on a card with gauges the engine writes the status line: the writer's own is cut, and one from state
    # is appended (``gauges.render``); the checks below read the prose without it
    entry.text, entry.streaming = G.render(game, text), False
    entry.speaker_ids = C.prose_speakers(game, text, sheet)
    touch(game, entry)

    if purpose == Purpose.TURN:
        warnings += [
            f"Prose may act for the player: “…{h}…”"
            for h in C.agency_violations(text, game.player.name, player_text)
            if not C.agency_violations(h, game.player.name, player_text, strong_only=True)
        ]
    missing = C.missing_speakers(game, text, sheet)
    if missing:
        warnings.append(f"Planned characters missing from the prose: {', '.join(missing)}")
    earlier = [
        G.strip(game, e.text) for e in game.transcript if e.kind in PROSE_KINDS and e is not entry
    ][-5:]
    repeats = C.repeated_phrases(text, earlier)
    if repeats:
        warnings.append("Repeated phrasing: " + " | ".join(f"“{r}”" for r in repeats))
        game.avoid_phrases = list(dict.fromkeys([*game.avoid_phrases, *repeats]))[-W.AVOID_LIMIT :]
    return warnings


async def _draft(
    game: GameState,
    ctx: TurnContext,
    holder: dict,
    sheet: BeatSheet,
    player_text: str,
    purpose: Purpose,
    warnings: list[str],
    correction: str = "",
    audience: list[str] | None = None,
) -> str:
    """One writer generation, streamed into the prose entry (created by the first draft, right after its step row)."""
    title = f"Writer · {ctx.writer.config.model}" + (" · rewrite" if correction else "")
    async with step(game, StepKind.WRITER, title=title) as st:
        if "entry" not in holder:
            holder["entry"] = add(
                game,
                EntryKind.PROSE,
                text="",
                streaming=True,
                audience=everyone_present(game) if audience is None else audience,
                speaker_ids=W.sheet_speakers(game, sheet),
            )
        entry = holder["entry"]
        entry.text, entry.streaming = "", True
        touch(game, entry)
        last_touch = 0.0

        def on_delta(text: str) -> None:
            nonlocal last_touch
            entry.text = text
            now = time.perf_counter()
            if now - last_touch >= STREAM_TOUCH_S:
                last_touch = now
                touch(game, entry)

        max_tokens = W.MAX_TOKENS
        messages = W.writer_messages(
            game,
            player_text,
            sheet,
            correction=correction,
            purpose=purpose,
            budget=role_budget(
                ctx.writer,
                "writer",
                ctx.game.writer_prompt_tokens,
                max_tokens=max_tokens,
                reserve=0,  # a rewrite builds a new prompt rather than extending this one
            ),
        )
        kwargs = {
            "stage": "writer",
            "label": f"writer ({purpose})" + (" — rewrite" if correction else ""),
            "messages": messages,
            "trace": st.calls,
            "on_delta": on_delta,
            "max_tokens": max_tokens,
            "stop": W.writer_stops(game),
            "session": game.game_id,
        }
        fallback = False
        try:
            text = await ctx.writer.prose(**kwargs)
        except LLMError as exc:
            if ctx.models.single_model:
                raise
            fallback = True
            warnings.append(
                f"Writer model failed; the planner model wrote this passage instead. ({exc})"[:500]
            )
            text = await ctx.planner.prose(**kwargs)
        text = G.strip(
            game, text
        )  # TASK-036: a status line of the writer's own is cut before any check
        entry.text = text
        entry.prompt = messages[-1][
            "content"
        ]  # replayed verbatim later, so the next prompt extends this one
        touch(game, entry)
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
        hidden = next((c.error for c in st.calls if HIDDEN_NOTE in c.error), "")
        if hidden and not any(w.startswith(WRITER_HIDDEN) for w in warnings):
            warnings.append(f"{WRITER_HIDDEN}: {hidden}"[:500])
        st.summary = (
            f"{len(text.split())} words{speed}"
            + (" · planner fallback" if fallback else "")
            + (" · ⚠ prompt cut by the server" if cut else "")  # details in the call's trace
        )
        st.data = WriterStep(
            beat_sheet=sheet,
            model=(ctx.planner if fallback else ctx.writer).config.model,
            purpose=purpose,
            correction=correction,
        ).model_dump()
    return text


async def _review(
    game: GameState,
    ctx: TurnContext,
    text: str,
    sheet: BeatSheet,
    player_text: str,
    purpose: Purpose,
    facts: list[str],
    previous: str,
    rewrite_on: ReviewMode = ReviewMode.ANY,
    *,
    unshown_out: list[UnshownEvent] | None = None,
) -> tuple[str, list[str]]:
    """Continuity review of a draft: deterministic checks plus (optionally) the planner as editor.

    ``rewrite_on`` (``ReviewMode``): "any" problem asks for a rewrite (first check), only the planner "editor"'s
    own rewrite verdict does (re-check), or "none" (final check).
    ``unshown_out`` (TASK-060): cleared and filled with the events the editor names as not shown in this draft.
    Returns (correction notes for a rewrite - empty if none is requested, warnings).
    """
    # Mechanical problems (quotes, third person, pasted input) always count. Keyword hits on the player's actions
    # are only *suspects*: the regex cannot tell "you nod" from "she waits until you answer", so when the planner
    # editor runs it judges them; without the editor (disabled or failed) they count as problems, as before.
    # Naming the player is a slip only in the second person (a card may ask for another voice: W.narration_voice).
    # In another voice the closing line is retold, not pasted, and a first-person narrator stays "I".
    voice = W.narration_voice(game)
    second = voice.second_person
    voice_problems: list[str] = []
    if not second:
        teller = W.narrator(game)
        voice_problems = C.voice_issues(
            text,
            sheet.closing_hook,
            P.name_of(game, teller) if teller else "",
            first_person=voice.person == "first",
            past_tense=voice.tense == "past",
            narrator_present=teller in game.scene.present_character_ids,
        )
    problems = (
        C.quote_issues(text, sheet)
        + (C.pov_issues(text, game.player.name) if second else voice_problems)
        + C.exact_words_issues(game, text, sheet)
    )
    if purpose == Purpose.TURN:
        problems += C.echoes_player(text, player_text)
    suspects = _agency_suspects(game, text, player_text) if purpose == Purpose.TURN else []
    keyword_suspects = list(suspects)
    model_suspects, missing, nlp_trace = await _model_checks(
        game, ctx, text, sheet, player_text, purpose
    )
    suspects += [m for m in model_suspects if not any(k in m for k in keyword_suspects)]
    issues: list[ContinuityIssue] = []
    judged = False
    check: ContinuityCheck | None = None
    first = rewrite_on == ReviewMode.ANY
    title = "Continuity" + ("" if first else " · re-check")
    async with step(game, StepKind.CONTINUITY, title=title) as st:
        if unshown_out is not None:
            unshown_out.clear()  # a draft's list never outlives it: a failed check of the rewrite names nothing
        if ctx.game.continuity_check:
            try:
                check = await ctx.planner.structured(
                    stage="continuity",
                    label="continuity check" + ("" if first else " (re-check)"),
                    system=P.continuity_system(game),
                    user=P.continuity_user(
                        game,
                        text,
                        sheet,
                        player_text,
                        facts,
                        previous,
                        suspects,
                        missing,
                        voice="" if second else _voice_rule(game),
                    ),
                    output=ContinuityCheck,
                    trace=st.calls,
                    temperature=0.2,
                    session=game.game_id,
                )
                issues, judged = check.issues, True
                if unshown_out is not None:
                    unshown_out[:] = check.unshown
            except Exception as exc:  # noqa: BLE001 - the editor is advisory: never fail the turn over it
                problems.append(f"continuity check failed ({type(exc).__name__}: {exc})"[:300])
        if (
            keyword_suspects and not judged
        ):  # the model rule's hits are only ever hints for the editor
            problems.append("writes for the player: “…" + keyword_suspects[0] + "…”")
        verdict = (
            Verdict.REWRITE
            if [p for p in problems if not p.startswith("continuity check failed")]
            else Verdict.OK
        )
        if check is not None and (
            check.verdict == Verdict.REWRITE
            or (check.verdict == Verdict.MINOR and verdict == Verdict.OK)
        ):
            verdict = check.verdict
        editor_rewrite = check is not None and check.verdict == Verdict.REWRITE
        rewrite = verdict == Verdict.REWRITE and (
            rewrite_on == ReviewMode.ANY or (rewrite_on == ReviewMode.EDITOR and editor_rewrite)
        )
        notes = _correction(game, problems, issues) if rewrite else ""
        final = not first and not rewrite  # a re-check whose text ships
        found = [f"{i.kind}: {i.problem}" for i in issues] + problems
        st.summary = (
            verdict
            + (f" · {len(found)} issue(s): " + "; ".join(found) if found else "")
            + (" → rewrite" if rewrite else "")
        )[:400]
        st.data = ContinuityStep(
            verdict=verdict,
            issues=list(issues),
            checks=problems,
            suspects=suspects,
            rewrite=rewrite,
            notes=notes,
            final=final,
            rewrite_on=rewrite_on,
            llm=ctx.game.continuity_check,
            nlp=nlp_trace,
            unshown=list(check.unshown) if check is not None else [],
        ).model_dump()
    warnings = []
    if not rewrite:
        prefix = "Continuity" if first else "Continuity (after rewrite)"
        warnings = [f"{prefix}: {i.kind} — {i.problem} (“{i.quote[:80]}”)" for i in issues]
        warnings += [f"{prefix}: {pr}" for pr in problems]
    return notes, warnings


async def _model_checks(
    game: GameState,
    ctx: TurnContext,
    text: str,
    sheet: BeatSheet,
    player_text: str,
    purpose: Purpose,
) -> tuple[list[str], list[str], dict]:
    """[nlp] agency and moments: (sentences that may act for the player, planned moments that may be missing,
    a trace for the step data). Both are hints for the editor; a model that cannot run adds nothing."""
    s = ctx.nlp
    found: list[str] = []
    missing: list[str] = []
    trace: dict = {}
    if s.agency and purpose == Purpose.TURN:
        hits, ms = await nlp.run(nlp.agency, s, text, game.player.name, player_text)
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
        scores, ms = await nlp.run(nlp.moment_scores, s, text, game.player.name, hyps)
        trace["moments"] = {"scores": scores, "threshold": s.moment_threshold, "ms": ms}
        for w, m, sc in zip(who, sheet.moments, scores or [], strict=False):
            if sc is not None and sc > s.moment_threshold:
                said = f"; says: {m.says}" if m.says else ""
                phrase = f'; key phrase: "{m.key_phrase}"' if m.key_phrase else ""
                missing.append(f"{w or 'The world'}: {m.does}{said}{phrase}".replace(": ;", ":"))
    return found, missing, trace


def _agency_suspects(game: GameState, text: str, player_text: str) -> list[str]:
    """Prose fragments where a strong verb follows "you"/the player's name and the player did not type it."""
    return C.agency_violations(text, game.player.name, player_text, strong_only=True)


def _voice_rule(game: GameState) -> str:
    """The card's voice as a rule for the writer and the editor (a card not told in the second person)."""
    voice = W.narration_voice(game)
    teller = W.narrator(game)
    told = f", told by {P.name_of(game, teller)} as “I” (never by name)" if teller else ""
    if teller and teller not in game.scene.present_character_ids:
        # the writer's own rule (W.NarrationVoice.rule); the editor rejected it as "not first person" and its
        # rewrites turned the scene into "I imagine her…" (0.4.x-phase0-final-run.md, Leo g31c t13-15)
        who = P.name_of(game, teller)
        return (
            f"tell this scene in the third person, {voice.tense} tense, since {who}, the narrator, is not in it: "
            f"what happens, not {who} imagining or guessing it (no “I”), the closing moment too; retell it in "
            "your own words, never paste a line of the narrator note"
        )
    return (
        f"write the whole passage in {voice.label}{told}, the closing moment too: retell it in your own words, "
        "never paste a line of the narrator note"
    )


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
        elif p.startswith(C.THIRD_PERSON):
            notes.append(
                f'write in the second person: outside dialogue {game.player.name} is always "you", '
                f'never "{game.player.name}"'
            )
        elif p.startswith((C.HOOK_COPIED, C.NARRATOR_NAMED, C.NO_NARRATOR)):
            notes.append(_voice_rule(game))
        elif p.startswith(C.EXACT_WORDS):
            notes.append(p.removeprefix(f"{C.EXACT_WORDS}: "))
        elif p.startswith(C.ECHO):
            notes.append(
                f"do not restate {game.player.name}'s own words or actions; continue from them"
            )
    notes.extend(i.fix or f"fix this: {i.problem}" for i in issues)
    return "; ".join(dict.fromkeys(n.strip().rstrip(".") for n in notes if n.strip()))
