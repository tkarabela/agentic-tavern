"""Director: runs only when warranted (``director_reason``) and picks the next beat, who enters, acts or leaves, and
revises the arc when the player has gone their own way."""

from typing import TYPE_CHECKING

from agentic_tavern.game import card_calendar as cal
from agentic_tavern.game import gauges as G
from agentic_tavern.game import handoff as H
from agentic_tavern.game import on_line as OL
from agentic_tavern.game import prompts as P
from agentic_tavern.game import threads as TH
from agentic_tavern.game.budget import planner_budget
from agentic_tavern.game.enums import (
    ArcState,
    BeatStatus,
    FinaleMove,
    Materiality,
    MilestoneStatus,
    OOCRequest,
    StepKind,
    StepStatus,
)
from agentic_tavern.game.ids import is_adhoc, resolve, resolve_one
from agentic_tavern.game.llm_schemas import DirectorTurn, director_output
from agentic_tavern.game.planner_checks import director_problems, fix_director
from agentic_tavern.game.state import ArcRevision
from agentic_tavern.game.steps import DirectorStep
from agentic_tavern.game.transcript import step
from agentic_tavern.game.world import (
    CLOSING_REQUESTS,
    DONE_MILESTONES,
    add_threads,
    apply_milestone_updates,
    behind_budget,
    budget_progress,
    chapter_turn,
    climax,
    climax_resolved,
    held,
    may_change_question,
    may_restage,
    question_put,
    reset_finale,
    stale_milestones,
)
from agentic_tavern.models import PLAYER_ID

if TYPE_CHECKING:
    from agentic_tavern.game.context import TurnContext
    from agentic_tavern.game.llm_schemas import BeatCandidate, PlayerAction
    from agentic_tavern.game.state import GameState

    from . import Turn

DIRECTOR_PERIOD = 6
MIN_BEAT_TURNS = 2  # a landed beat brings in the director only after it has had this many turns
FINALE_DIRECTOR_PERIOD = 2  # in a finale with its climax open the director runs at least this often
DRIFT_DIRECTOR_GAP = 3  # same, for arc drift
ARC_DRIFT_TURNS = P.ARC_DRIFT_TURNS


def asked_for_act(game: GameState, action: PlayerAction) -> str:
    """TASK-107.6: the player asks a character, in character, for an act of their own, and an open milestone of the
    chapter has that character in it: the director answers, so the direction to them is not the last beat's. On the
    forks of EXP-122's Thistle (rung 3), the director did not run on 10 of 20 turns, and on the turns right after the
    player pressed for the favour the actor played the last direction: "refuse to name it here"."""
    asked = [c for c in action.asks_act_of_ids if c != PLAYER_ID]
    for m in game.arc.milestones if game.arc else []:
        if game.milestone_status.get(m.id) in DONE_MILESTONES:
            continue
        if who := [c for c in asked if c in m.involved_character_ids]:
            return f"the player asks {P.name_of(game, who[0])} for an act of theirs; milestone {m.id} is open"
    return ""


def asked_after(game: GameState, text: str) -> str:
    """TASK-120.3: the player's input names a person they added who is not in the story yet: the director answers,
    so what is said of them rests on their record (EXP-125, The Orison T45: the director did not run, and Teodor was
    denied against his record)."""
    asked = H.asked_after(game, text)
    if not asked:
        return ""
    who = ", ".join(H.name(game, cid) for cid in asked)
    return (
        f"the player asks after {who}, not in the story yet: what anyone says of them rests on their record and "
        "where they are (PEOPLE THE PLAYER ADDED), and the ask may be their way in"
    )


def director_reason(
    game: GameState, action: PlayerAction, chapter_turns: int = 0, text: str = ""
) -> str:
    """Why the director runs this turn ("" = it doesn't). ``chapter_turns``: the chapter's turn budget (0: none).
    ``text``: what the player typed (TASK-120.3)."""
    reason = _reason(game, action, chapter_turns)
    if asked := asked_after(game, text):
        return f"{reason}; {asked}" if reason else asked
    return reason


def _reason(game: GameState, action: PlayerAction, chapter_turns: int) -> str:
    hold = held(
        game
    )  # a held moment: the finale and the arc's alarms wait for the player (TASK-020)
    if game.arc_state == ArcState.FINALE and not game.finale_staged and not hold:
        return "the chapter has come to its finale — stage it"
    if game.force_director:
        return "scene start" + (
            f" (after the player asked to {game.pending_ooc})" if game.pending_ooc else ""
        )
    if action.ooc_request == OOCRequest.STEER:
        return "player's out-of-character request"
    if action.leaves_scene or action.materiality == Materiality.SCENE_CHANGE:
        return "player changes the scene"
    if action.lets_time_pass and game.arc_state == ArcState.FINALE and not climax_resolved(game):
        return "the player waits — time passes, and what was due comes due"
    if gauge := G.director_reason(game):  # TASK-036: a threshold crossed, or a gauge at its floor
        return gauge
    if asked := asked_for_act(game, action):
        return asked
    if game.beat_status == BeatStatus.BLOCKED or (
        game.beat_status == BeatStatus.LANDED and game.turn - game.beat_turn >= MIN_BEAT_TURNS
    ):  # beats span turns: a beat that "landed" on its first turn still gets a turn to unfold
        return f"previous beat {game.beat_status}"
    if (
        game.arc_state == ArcState.FINALE
        and not hold
        and not climax_resolved(game)
        and game.turn - game.last_director_turn >= FINALE_DIRECTOR_PERIOD
    ):  # pressure does not wait: an open finale without the director drifts (5 turns in one live game)
        return "the finale's climax is still open — what changes now?"
    if game.turn - game.last_director_turn >= DIRECTOR_PERIOD:
        return "periodic check"
    if (
        game.arc_state == ArcState.ACTIVE
        and not hold
        and game.turn - game.last_director_turn >= DRIFT_DIRECTOR_GAP
    ):
        if behind_budget(game, chapter_turns):
            done, total = budget_progress(game)
            return (
                f"the arc is behind its budget (chapter turn {chapter_turn(game)} of about {chapter_turns}, "
                f"{done} of {total} milestones done before the climax)"
            )
        stale = stale_milestones(game)
        if stale:
            m, turns = stale[0]
            return f"milestone {m.id} has been in view for {turns} turns without landing"
    if (
        game.arc_state != ArcState.FINALE  # in the finale the arc is its climax: nothing to adapt
        and not hold  # nor while the player stays with a held moment
        and game.turn - game.last_arc_turn >= ARC_DRIFT_TURNS
        and game.turn - game.last_director_turn >= DRIFT_DIRECTOR_GAP
    ):
        return f"the player is following their own path ({game.turn - game.last_arc_turn} turns away from the arc) — adapt the arc"
    return ""


def restages_climax(game: GameState, d: DirectorTurn, action: PlayerAction | None = None) -> bool:
    """The director restages the climax: when it stages the finale, again when the player has carried the question
    into a new scene (``may_restage``), and in the same scene when its beat changes the decision (TASK-013.2), only
    while the climax is open."""
    return may_change_question(game, d.finale_climax, d.finale_answers, action)


def chosen_beat(d: DirectorTurn) -> BeatCandidate | None:
    return (
        d.candidates[max(0, min(d.chosen_index, len(d.candidates) - 1))] if d.candidates else None
    )


def puts_question(game: GameState, d: DirectorTurn, action: PlayerAction | None = None) -> bool:
    """TASK-013.1: the director's beat puts the chapter's question to the player: a question beat, or a restage. Only
    such a beat stages the finale; another first beat leaves it unstaged, so the answer is not read and the next
    director call is asked to stage it (EXP-032.R6, Thistle ch. 2 on Gemma: an opposition beat that put nothing
    counted as the question put, and the director's real question four turns later was refused as put already)."""
    chosen = chosen_beat(d)
    return (chosen is not None and chosen.finale_move == FinaleMove.QUESTION) or restages_climax(
        game, d, action
    )


def _voice_question(game: GameState, d: DirectorTurn) -> str:
    """TASK-002.1: in the beat that puts the finale's question, the character the director named (``finale_asker_id``)
    is directed to put it to the player in their own words, naming every answer, and the beat says so for the
    adjudicator and the writer. Returns the asker's id ("" when there is none), who then acts this beat."""
    beat = game.current_beat
    top = climax(game)
    if (
        game.arc_state != ArcState.FINALE
        or held(game)  # a held moment: the question waits until the player moves on (TASK-020)
        or beat is None
        or beat.finale_move != FinaleMove.QUESTION
        or top is None
        or not d.finale_asker_id.strip()
    ):
        return ""
    asker = resolve_one(game, d.finale_asker_id, allow_player=False)
    if not asker or asker not in game.scene.present_character_ids:
        return ""
    answers = "; ".join(game.climax_answers)
    question = top.completion_condition + (f" (the ways it can go: {answers})" if answers else "")
    player = P.name_of(game, PLAYER_ID)
    ask = (
        f"In this beat you put the choice to {player} plainly, in your own words, and name every way it can go, so "
        f"that {player} hears each of them: {question}"
    )
    game.actor_directions[asker] = (
        f"{game.actor_directions[asker]} {ask}" if game.actor_directions.get(asker) else ask
    )
    beat.description = (
        f"{beat.description.rstrip()} {P.name_of(game, asker)} puts the choice to {player} aloud, naming every "
        f"way it can go: {question}"
    )
    return asker


def apply_director(
    game: GameState, d: DirectorTurn, action: PlayerAction | None = None
) -> tuple[set[str], list[str], ArcRevision | None, list[str]]:
    """Apply a director turn; returns (urgent NPCs, NPCs to leave, the arc revision if any, new thread ids).
    ``action``: the player's interpreted input (None: none this turn)."""
    if d.candidates:
        game.current_beat = d.candidates[max(0, min(d.chosen_index, len(d.candidates) - 1))]
        game.beat_history.append(game.current_beat.kind)
        game.pressure_history.append(game.current_beat.pressure)
        if (
            game.current_beat.surprise_id
            and game.current_beat.surprise_id not in game.used_surprise_ids
        ):
            game.used_surprise_ids.append(game.current_beat.surprise_id)
        game.beat_status = BeatStatus.IN_PROGRESS
        game.beat_turn = game.turn
        TH.moved(game, [game.current_beat.thread_id])  # TASK-065.4
    if d.scene_goal:
        game.scene.scene_goal = d.scene_goal
    # a beat chosen while a moment is held does not stage the finale: its question is put once the player moves on
    # (TASK-020; EXP-040 rung 2, Katya: a breather during the hold marked the finale staged, so it was never put)
    if game.arc_state == ArcState.FINALE and not held(game):
        offered = may_restage(game, action)
        restaged = restages_climax(game, d, action)
        puts = puts_question(game, d, action)
        if (puts and not game.finale_staged) or restaged:
            game.climax_put_turn = (
                game.turn
            )  # the question reaches the player in this beat: no answer yet
        if restaged:
            # a climax planned for another time or place comes to the player instead: its condition is restaged
            game.arc.milestones[-1].completion_condition = d.finale_climax.strip()
            game.climax_answers = [a.strip() for a in d.finale_answers if a.strip()]
            game.climax_restaged_turn = game.turn
        if (
            offered
        ):  # staged or re-framed (or left as it stands) here: commit records where "here" ends up
            game.climax_location = ""
        game.finale_staged = game.finale_staged or puts
    game.actor_directions = {}
    for ad in d.actor_directions:
        cid = resolve_one(game, ad.character_id, allow_player=False)
        if cid and ad.note:
            game.actor_directions[cid] = ad.note
    # TASK-122.1: one brought in on the line is present and marked; one on the line it enters arrives in body. A person
    # in both lists is on the line (marked last): the answer's line is the more specific
    called = resolve(game, d.enter_character_ids, allow_player=False)
    OL.arrive(game, called)
    entering = [c for c in called if c not in game.scene.present_character_ids]
    game.scene.present_character_ids.extend(entering)
    entering += OL.mark(game, d.on_line)
    asker = _voice_question(game, d)
    apply_milestone_updates(game, d.milestone_updates)

    revision = None
    if d.arc_revision_reason and d.new_milestones:
        kept = [
            m
            for m in game.arc.milestones
            if game.milestone_status.get(m.id) == MilestoneStatus.REACHED
        ]
        replaced = [m.id for m in game.arc.milestones if m not in kept]
        taken = {m.id for m in kept}
        for m in d.new_milestones:
            if not m.id or m.id in taken or m.id in replaced:
                m.id = f"r{game.turn}-{len(taken) + 1}"
            taken.add(m.id)
            game.milestone_status[m.id] = MilestoneStatus.PENDING
        for mid in replaced:
            game.milestone_status[mid] = MilestoneStatus.ABANDONED
        game.arc.milestones = kept + d.new_milestones
        revision = ArcRevision(
            turn=game.turn, reason=d.arc_revision_reason, replaced_milestones=replaced
        )
        game.arc_revisions.append(revision)
        if game.arc_state == ArcState.FINALE:  # a revised arc has open milestones again
            game.arc_state = ArcState.ACTIVE
            reset_finale(game)
        game.last_arc_turn = game.turn

    threads = add_threads(game, d.new_threads, prefix=f"p{game.turn}")
    if threads:
        game.last_arc_turn = game.turn  # the arc has adapted to the player's path

    game.last_director_turn = game.turn
    G.director_ran(game)  # TASK-036: it has seen the crossings
    game.force_director = False
    game.pending_ooc = ""
    urgent = set(resolve(game, d.urgent_character_ids, allow_player=False)) | set(entering)
    asker_record = P.characters(game).get(asker) if asker else None
    if asker_record is not None and not is_adhoc(
        asker_record
    ):  # the one who puts the question acts this beat
        urgent.add(asker)
    exits = resolve(game, d.exit_character_ids, allow_player=False)
    return urgent, exits, revision, threads


def _hold_climax_mark(game: GameState, d: DirectorTurn, turn: Turn) -> list[str]:
    """TASK-013.3: on a turn whose input may answer the question, the director's mark of the climax (reached or
    abandoned) waits for the answer read: the adjudicator stage applies it after the read (EXP-031, The Orison ch. 1:
    the director marked the climax reached on the answer turn, so the read never ran)."""
    top = climax(game)
    if top is None:
        return []
    held_marks = [
        u for u in d.milestone_updates if u.milestone_id == top.id and u.status in DONE_MILESTONES
    ]
    if not held_marks:
        return []
    d.milestone_updates = [u for u in d.milestone_updates if u not in held_marks]
    turn.held_marks = held_marks
    return [f"the climax mark ({top.id} {held_marks[-1].status}) waits for the answer read"]


async def run(game: GameState, ctx: TurnContext, turn: Turn) -> None:
    action = turn.action
    budget = ctx.game.chapter_turns
    reason = director_reason(game, action, budget, turn.text)
    turn.asked = question_put(
        game
    )  # what the player's input answers, before this beat changes it (TASK-013.2)
    async with step(game, StepKind.DIRECTOR) as st:
        if action.ooc_request in CLOSING_REQUESTS:
            st.status = StepStatus.SKIPPED
            st.summary = f"skipped — the player asked to {CLOSING_REQUESTS[action.ooc_request]}"
            st.data = DirectorStep(pacing=P.pacing(game, budget)).model_dump(exclude={"floor_beat"})
        elif not reason:
            st.status = StepStatus.SKIPPED
            beat = game.current_beat.description if game.current_beat else "(none)"
            st.summary = f"skipped — beat still in progress: {beat}"
            st.data = DirectorStep(pacing=P.pacing(game, budget)).model_dump(exclude={"floor_beat"})
        else:
            # TASK-120.2: who is due before this call, and whose time the director has passed over too often
            due, deciding = H.due_ids(game), H.deciding(game)
            late = H.overdue(game, due)
            system = P.system(game, P.DIRECTOR_SYSTEM)
            output = director_output(  # TASK-034, TASK-045
                dated=cal.active(game) is not None, floor=bool(G.required_floors(game))
            )
            direction = await ctx.planner.structured(
                stage="director",
                label="director turn",
                system=system,
                user=P.director_user(
                    game,
                    action,
                    reason,
                    budget,
                    planner_budget(ctx, "director", system, output),
                    asked=H.asked_after(game, turn.text),  # TASK-120.4
                ),
                output=output,
                trace=st.calls,
                temperature=0.8,
                require=("candidates",),
                check=lambda d: (
                    director_problems(game, d, budget, action)
                    + G.floor_beat_problems(game, d)  # TASK-045
                    + H.director_problems(game, d, late)  # TASK-120.2
                ),
                session=game.game_id,
            )
            fixed = fix_director(game, direction)
            if turn.asked is not None and ctx.game.finale_answer_read:
                fixed += _hold_climax_mark(game, direction, turn)
            restaged = restages_climax(game, direction, action)
            H.after_director(
                game, direction, due, deciding_then=deciding
            )  # before the entering are present
            turn.urgent, turn.exits, revision, threads = apply_director(game, direction, action)
            beat = game.current_beat
            if beat is None:  # apply_director always sets it
                raise RuntimeError("director produced no current beat")
            st.summary = (
                f"{reason} → {beat.kind}/{beat.pressure}: {beat.description}"
                + (" · ARC REVISED" if revision else "")
                + (" · climax restaged" if restaged else "")
                + (f" · new threads: {', '.join(threads)}" if threads else "")
                + (f" · floor: {direction.floor_beat}" if direction.floor_beat else "")
                + "".join(f" · {f}" for f in fixed)
            )
            # TASK-045: floor_beat is kept only while a floor waits, so the other steps are as before
            st.data = DirectorStep(
                **direction.model_dump(), reason=reason, pacing=P.pacing(game, budget)
            ).model_dump(exclude=None if direction.floor_beat else {"floor_beat"})
