"""Cheap deterministic checks of the planner's answers, for the rule breaks a replay of 0.4.0 games across planner
models found most often (local models make them more, cloud ones too): the beat sheet naming the player instead of
"you", moments for characters who are not there or did not act, witness lists without the event's own actor,
directions for absent characters, actors deciding what the player does.

``*_problems`` return rule breaks phrased for the model, which ``LLMClient.structured(check=…)`` shows back once to be
fixed; ``fix_*`` repair what can be repaired without asking and return what they changed."""

import re
from typing import TYPE_CHECKING

from agentic_tavern.models import PLAYER_ID
from agentic_tavern.util import slugify

from . import card_calendar as cal
from . import entities as E
from . import gauges as G
from . import on_line as OL
from . import places as PL
from . import scene_clock as SC
from . import wording as W
from .enums import (
    OPEN_MILESTONES,
    STORY_KINDS,
    ArcState,
    BeatKind,
    EntityKind,
    EntryKind,
    FinaleAnswer,
    FinaleMove,
    MilestoneStatus,
    PendingKind,
)
from .ids import cast, is_adhoc, resolve, resolve_one
from .prompts import characters, name_of
from .prose_checks import MIN_NAME_PART, names_player
from .world import (
    DONE_MILESTONES,
    behind_budget,
    climax,
    climax_resolved,
    find_item,
    held,
    may_change_question,
    may_restage,
    open_acts,
    player_moves_on,
    required_milestones,
    slows_down,
    time_is_players,
)

if TYPE_CHECKING:
    from .llm_schemas import (
        ActorProposal,
        Adjudication,
        BeatCandidate,
        CarriedItem,
        ChapterOutcome,
        DirectorTurn,
        FinaleRead,
        MilestoneUpdate,
        PlayerAction,
    )
    from .state import GameState

# a 'who' that is an id and not a passer-by's label ("the archivist"): one word with an underscore or a digit
_ID_LIKE = re.compile(r"^[a-z][a-z0-9]*(?:_[a-z0-9]+)+$|^[a-z]+\d+$")
_CLAUSES = re.compile(r"(?<=[.;!?])\s+|\n+")
# a restaged climax whose other branch is no act at all: "I close nothing" then reads as no answer (0.4.x finale
# play-through, fourth run: Thistle ch. 2 ran 15 turns on "close the corner, or leave the line open")
_NO_ACT = (
    r"not\b|do(?:es)? nothing|nothing\b|leaves? (?:it|them|him|her|things|the [\w' -]{1,40}?) "
    r"(?:open|alone|be|as (?:it|they) (?:is|are|stands?)|where|untouched|unsaid)|holds? back|"
    r"lets? (?:it|them|things) (?:be|stand|go|lie|ride)|keeps? (?:silent|quiet|still|out of it)|"
    r"stays? (?:silent|quiet|still|out of it)|waits?\b|does not\b|doesn't\b"
)
_NO_ACT_BRANCH = re.compile(rf"\bor (?:to )?(?:{_NO_ACT})", re.IGNORECASE)
_NO_ACT_ANSWER = re.compile(rf"^\s*(?:to )?(?:{_NO_ACT})", re.IGNORECASE)
# a staged answer that is a step towards the decision, not the decision (EXP-028: Katya ch. 2's "walk into suite 512
# with the colonel" was read as an answer when Tobias agreed to go in and listen)
_STEP_ANSWER = re.compile(
    r"^\s*(?:to\s+)?(?:(?:go|goes|walk|walks|step|steps|come|comes|head|heads)\s+(?:back\s+)?(?:in|inside|into)\b"
    r"|enters?\b|sits?\s+down\b|takes?\s+(?:a|the)\s+(?:seat|chair)\b|listens?\b|hears?\s+(?:\S+\s+){0,3}?out\b"
    r"|agrees?\s+to\s+(?:meet|listen|talk|hear|go)\b|meets?\s+(?:with\s+)?\b|follows?\b"
    # EXP-032 on Gemma: "try to negotiate a different price", "guide them to the hidden space"
    r"|(?:tr(?:y|ies)\s+to\s+)?(?:negotiates?|bargains?|haggles?)\b|(?:makes?|offers?)\s+a\s+counter"
    r"|asks?\s+for\s+(?:more\s+)?(?:time|terms)\b"
    r"|(?:guides?|leads?|shows?)\s+(?:them|her|him|the\s+way)\s+(?:to|towards?|into|where)\b)",
    re.IGNORECASE,
)
# TASK-013.4: what a staged answer says comes after the player's act (EXP-031.F1: The Orison's reproducer, "refuse
# her: tell her the crew is going down to the core"; Leo ch. 1, "…, and let him write it in the file")
_AFTER_ACT = re.compile(
    r",\s*and\s+that\b"
    r"|,?\s+and\s+let(?:s|ting)?\s+(?!(?:it|them|things)\s+(?:be|go|lie|stand|ride)\b)(?:\S+\s+){1,3}?\w+"
    r"|,?\s+(?:so\s+that|after\s+which|which\s+(?:means|leaves|lets|sends|ends))\b"
    r"|\s*[:;,]\s*(?:and\s+)?tells?\s+(?:\S+\s+){1,2}?(?:that\s+)?the\s+\w+\s+"
    r"(?:(?:is|are)\s+\w+ing|will|would|gets?|goes?)\b"
    r"|\s*[,;]\s*and\s+the\s+\w+\s+(?:(?:is|are)\s+\w+ing|will|would|gets?|goes?)\b",
    re.IGNORECASE,
)
# an answer that hands the decision to someone else (EXP-028: "let the colonel settle it", the Orison's purge that is
# the captain's to order)
_OTHERS_DECIDE = re.compile(
    r"\blet(?:s|ting)?\s+(?:\S+\s+){1,3}?(?:decide|settle|choose|judge|rule|sort)\b|\bleaves?\s+it\s+(?:to|with)\b",
    re.IGNORECASE,
)
_NAMED_GROUPS = "crew|captain|court|council"
_GROUPS = f"{_NAMED_GROUPS}|house|they|he|she|others"
_NAME_TOKEN = re.compile(r"\b(?:\d[\d,.:]*\d|\d|[A-Z][A-Za-z'-]{2,})\b")
_SENTENCE_START = re.compile(r"(?:^|[.!?:;\"“(]\s*|\(answers?:\s*)$")
# an outcome that says the question was not answered
_LEFT_OPEN = re.compile(
    r"\b(?:left|remains?|stays?|stayed|was|is|still)\s+(?:open|unanswered|unresolved|undecided|unsettled)\b"
    r"|\bnot\s+(?:yet\s+)?(?:answered|settled|decided|resolved)\b",
    re.IGNORECASE,
)
_PLAIN_WORDS = re.compile(r"[a-z0-9']+")
_LITTLE_WORDS = frozenset(
    _PLAIN_WORDS.findall(
        "the and but for with her his their its him them she they this that from into onto upon over out off "
        "who whom what which whether will would does did has have had are was were been being own any all one "
        "there here then than now just"
    )
)
_WORD_CHARS = 3  # words shorter than this do not count
_ANSWERS = 2  # a restaged question is put with at least this many answers
ANSWERED = (FinaleAnswer.DECIDED, FinaleAnswer.REFUSED)  # the player answered the finale's question
_TYPOGRAPHIC_APOSTROPHE = chr(0x2019)
_QUOTED = re.compile(r'"[^"\n]*"|“[^”]*”')
# a beat that jumps ahead in time on its own (devel/docs/experiments/0.4.x-phase0-final-run.md: "the scene cuts to
# Tuesday morning" while the player was in a cab on her way across town)
_TIME_JUMP = re.compile(
    r"\b(?:scene|story|narrative|action|time)\s+(?:then\s+|now\s+)?(?:cuts?|jumps?|skips?|fast[- ]forwards?|shifts?)"
    r"\s+(?:ahead\s+|forward\s+)?(?:to|until|past)\b|\b(?:jumps?|skips?|fast[- ]forwards?)\s+(?:ahead|forward)\b"
    r"|\bcut(?:s|ting)?\s+(?:away\s+)?to\s+(?:the\s+)?(?:next|following|later)\b"
    r"|\b(?:hours|days|weeks|an hour|a day)\s+later\b|\btime[- ](?:skip|jump)\b|\btime passes\b|\bovernight\b"
    r"|(?:^|[.;:]\s+)(?:the\s+)?(?:next|following)\s+(?:morning|day|evening|night|afternoon|dawn)\b",
    re.IGNORECASE,
)
# the director's examples are taken as facts by the actor and the writer (the same report: "e.g. three secrets, safe
# passage" became Thistle's debt terms, and a later beat named different ones)
_EXAMPLES = re.compile(r"\be\.\s?g\.|\bfor (?:example|instance)\b", re.IGNORECASE)
_CITED_TURN = re.compile(r"\bturns?\s+(\d+)\b", re.IGNORECASE)
_CITED_WORDS = (
    2  # a milestone's note shares at least this many words with the record of the turn it cites
)
# a scene object that waits for a trigger is a beat in disguise: the adjudicator re-emits it every turn (the same
# report: Thistle's starling "head turning to follow whichever voice says 'owe'", five turns running)
_TRIGGER = re.compile(
    r"\b(?:whenever|whichever|each time|every time|as soon as|at the (?:sound|mention) of"
    r"|if (?:anyone|anybody|someone|somebody)|when(?:ever)? (?:anyone|anybody|someone|somebody|a voice))\b",
    re.IGNORECASE,
)
_DASHES = chr(0x2014) + chr(0x2013) + "-"
_OBJECT_PARTS = re.compile(rf",\s*|;\s*|\s+[{_DASHES}]\s+")  # a comma, a semicolon or a dash
# an event that is a silent NPC's speech: quoted words, or a verb of speech right after the speaker's name ("MARGUERITE
# answers: …"); an event in which they act ("Abara closes the talk, folds her schematics away …") stays
_SPEECH = re.compile(
    rf"[\"“”]|^\W*(?:[\w.'{_TYPOGRAPHIC_APOSTROPHE}-]+\s+){{1,4}}?(?:\w+ly,?\s+)?(?:says?|said|asks?|asked|tells?"
    r"|told|repl(?:y|ies|ied)"
    r"|answer(?:s|ed)?|whisper(?:s|ed)?|shout(?:s|ed)?|mutter(?:s|ed)?|warn(?:s|ed)?|insist(?:s|ed)?|calls? out"
    r"|called out)\b",
    re.IGNORECASE,
)
# TASK-021: speech inside a longer description ("crosses to the readout bank, finds the shutdown column, and reads off
# that …", "notes on the open record that … and asks", "answers without a flicker"), reported or cued (EXP-034.F5, and
# the fz games of EXP-023 read for this task). A verb of speech used as a noun ("gives the order to cut") is not it
_SAYS = re.compile(
    r"(?<!the )(?<!an )(?<!no )"
    r"\b(?:says?|said|saying|ask(?:s|ed|ing)?|tells?|told|telling|answer(?:s|ed|ing)?|repl(?:y|ies|ied|ying)"
    r"|whisper\w*|shout\w*|mutter\w*|murmur\w*|warn(?:s|ed|ing)?|insist\w*|call(?:s|ed|ing)?|speak(?:s|ing)?|spoke"
    r"|not(?:es|ed|ing)|orders|ordered|report(?:s|ed|ing)?|explain\w*|confirm\w*|repeat\w*|restat\w*"
    r"|announc\w*|declar\w*|admit\w*|promis\w*|remind\w*|mention\w*|names|named|naming|lets? slip|aloud"
    r"|(?:her|his|their|its) voice|in a voice|reads?(?:\s+[\w']+){0,3}?\s+(?:off|out)|reading(?:\s+[\w']+){0,3}?"
    r"\s+(?:off|out))\b",
    re.IGNORECASE,
)
# silence that names speech: "says nothing", "does not answer", "rather than saying it aloud", "gives no answer"
_SILENCE = re.compile(
    r"\b(?:rather than|instead of|without)\b[^,;.]*|\b(?:does|did|do)\s+not\s+\w+(?:\s+at once)?"
    r"|\b(?:says?|said|saying|speaks?|spoke)\s+(?:nothing|not a word|no word)\b",
    re.IGNORECASE,
)
# the clauses of a description: after a comma (with and/then/but), a semicolon or a dash, or at "and"/"then" before a
# verb and its object ("closes the door and tells Kael to sit"; not "name and address in full")
_SPEECH_CLAUSES = re.compile(
    rf"(,\s+(?:and\s+|then\s+|but\s+)?|;\s*|\s+[{_DASHES}]\s+"
    r"|\s+(?:and|then)\s+(?=[a-z]+s\s+(?:the|a|an|her|his|their|its|to|that|[A-Z])))"
)
_SENTENCES = re.compile(r"(?<=[.!?])\s+")
# a clause that starts a new action after a dropped one: a subject, or a verb ("then holds position", "leaves it
# to Ines …"); anything else ("whether this is the only copy", "still kindly, that …") is the dropped speech's content
_NEW_ACTION = re.compile(
    r"^(?:(?:and|then|but)\s+)*(?:(?:she|he|they|it|[A-Z][\w'-]+)\s+)?(?!as\b|is\b|was\b|has\b|his\b|its\b|this\b|thus\b|unless\b|less\b)"
    r"[a-z]+(?:s|ed)\b(?:\s+\S+){1,}"
)
_MIN_WORDS = 3  # a remainder shorter than this is no action ("Voss.")


def _spoken(clause: str) -> bool:
    return bool(_SAYS.search(_SILENCE.sub("", clause)))


def unspoken(text: str, *, subject_first: bool = False) -> str:
    """``text`` without the clauses in which a silent actor NPC speaks, and the content of that speech (TASK-021):
    what they still do, or "" if nothing is left. A silent actor may act, but every way the adjudicator gives them
    words, reported or cued, goes. ``subject_first``: an event, whose first clause names who acts; if that clause is
    speech, the whole sentence goes, since what follows has no subject of its own."""
    if not _spoken(text):
        return text
    out = []
    for sentence in _SENTENCES.split(text.strip()):
        parts = _SPEECH_CLAUSES.split(sentence)  # clause, separator, clause, ...
        if subject_first and _spoken(parts[0]):
            continue
        kept: list[str] = []
        dropping = False
        for i in range(0, len(parts), 2):
            clause = parts[i].strip()
            if _spoken(clause):
                dropping = True
                continue
            if dropping and not _NEW_ACTION.match(clause):
                continue
            dropping = False
            if kept:
                kept.append(parts[i - 1])
            kept.append(clause)
        rest = "".join(kept).strip(" ,;" + _DASHES)
        if len(rest.split()) >= _MIN_WORDS:
            out.append(rest[0].upper() + rest[1:] + ("" if rest[-1] in ".!?" else "."))
    return " ".join(out)


def strip_triggers(objects: list[str]) -> tuple[list[str], list[str]]:
    """Drop the part of each object's description that waits for a trigger ("…, head turning whenever someone says
    'owe'"); in the first part, which names the thing, only the trigger itself goes ("a bell that rings whenever
    someone lies" keeps "a bell that rings"). Returns (the objects, the ones that were changed)."""
    out, changed = [], []
    for o in objects:
        if not _TRIGGER.search(o):
            out.append(o)
            continue
        first, *rest = [p for p in _OBJECT_PARTS.split(o) if p.strip()]
        if m := _TRIGGER.search(first):
            first = first[: m.start()].rstrip(" ,;")
        kept = [p for p in [first, *rest] if p and not _TRIGGER.search(p)]
        if text := ", ".join(kept).strip(" ,;"):
            out.append(text)
        changed.append(o)
    return out, changed


def fix_objects(res: Adjudication) -> list[str]:
    """The scene's objects carry no triggers (``strip_triggers``)."""
    res.scene_update.objects, changed = strip_triggers(res.scene_update.objects)
    return [f"cut triggers from objects: {'; '.join(changed)}"] if changed else []


def _quoted(read: FinaleRead) -> str:
    words = f"“{read.words.strip()}”" if read.words.strip() else ""
    matches = read.matches.strip()
    return ", ".join(x for x in (words, matches) if x) or "as read"


def _settled_this_turn(game: GameState, res: Adjudication) -> bool:
    """The climax is resolved on this turn (by the director's update or the adjudicator's), not on an earlier one."""
    return (
        game.arc_state == ArcState.FINALE
        and climax(game) is not None
        and climax_resolved(game, res.milestone_updates)
        and game.climax_resolved_turn in (0, game.turn)
    )


def _present_after(game: GameState, res: Adjudication) -> set[str]:
    return (
        set(game.scene.present_character_ids)
        | set(resolve(game, res.scene_update.add_present_ids, allow_player=False))
        | set(OL.resolved(game, res.scene_update.on_line))  # TASK-122
    )


def _finale_problems(
    game: GameState, res: Adjudication, action: PlayerAction | None, read: FinaleRead | None = None
) -> list[str]:
    """In the finale the scene stays in the present until the climax is resolved: only the player moves it on.
    ``read``: the player's answer this turn as read on its own (``stages.adjudicator.read_answer``); it stands for
    the adjudicator's own label."""
    top = climax(game)
    if game.arc_state != ArcState.FINALE or top is None:
        return []
    which = f"its climax ({top.id} '{top.title}')"
    if climax_resolved(game, res.milestone_updates):
        reached = any(
            u.milestone_id == top.id and u.status == MilestoneStatus.REACHED
            for u in res.milestone_updates
        )
        # an answer read this turn (TASK-013.2's restaging turn, TASK-111's staging turn) settles it: the check
        # otherwise sent the adjudicator back both ways, to leave it active and to mark it reached
        answered = read is not None and read.answer in ANSWERED
        if reached and game.climax_restaged_turn == game.turn and not answered:
            early = (
                f"{which} is marked reached on the turn the director brought it to the player: the player has not "
                "answered it yet. Leave it active; it is reached on a later turn, by what the player then does"
            )
            return [early]
        if res.scene_closed and not player_moves_on(action):
            if _settled_this_turn(game, res):
                abrupt = (
                    f"scene_closed is set on the turn {which} is settled: the player gets to act on the outcome. "
                    "Leave the scene open and end the beat on the outcome"
                )
                return [abrupt]
            if not time_is_players(action):
                theirs = (
                    f"scene_closed is set, but {which} is settled and the chapter's end is the player's to take: "
                    "the scene plays on until the player leaves it, lets time pass or ends the chapter. Leave the "
                    "scene open"
                )
                return [theirs]
        return []
    problems = []
    if read is not None and read.answer in ANSWERED:
        problems.append(
            f"the player {read.answer} the chapter's question this turn ({_quoted(read)}), but {which} is left "
            "open: their answer settles it on the turn it is given. Mark the climax reached in milestone_updates "
            "(abandoned only if they walked away from the question or someone settled it without them) and give "
            "finale_outcome"
        )
    elif read is None and res.finale_answer in ANSWERED:
        problems.append(
            f"finale_answer says the player {res.finale_answer} the chapter's question, but {which} is left open: "
            "if their answer settles the question, mark the climax in milestone_updates (reached when they gave "
            "one of the answers put or one of their own, a refusal included; abandoned when they walked away from "
            "it or someone settled it without them) and give finale_outcome; if it does not settle it yet, set "
            "finale_answer to none"
        )
    if res.scene_closed and not time_is_players(action):
        problems.append(
            f"scene_closed is set, but the chapter is in its finale and {which} is still open: keep the scene "
            "running in the present, with no jump in time or place the player did not make. If this beat does "
            "settle the chapter's question, mark the climax reached or abandoned in milestone_updates"
        )
    if res.finale_outcome.strip():
        problems.append(
            f"finale_outcome is set, but {which} is still open: mark it reached or abandoned in "
            "milestone_updates if this beat settles the chapter's question, else clear finale_outcome"
        )
    return problems


def _unknown_people(
    game: GameState,
    fields: list[tuple[str, list[str]]],
    newcomers: frozenset[str] | set[str] = frozenset(),
    new_hint: str = "A named person who is new to the story goes in new_people and is then used by that name",
) -> list[str]:
    """Character ids in ``fields`` that nothing resolves (``newcomers``: the names and ids this answer brings in).
    A moment's ``who`` may also be a passer-by's label: only what looks like an id is checked there."""
    bad = []
    for field, raws in fields:
        for raw in raws:
            r = (raw or "").strip()
            if (
                not r
                or r.lower() in newcomers
                or resolve_one(game, r, allow_player=True) is not None
            ):
                continue
            if field.endswith(".who") and not _ID_LIKE.match(r):
                continue
            bad.append(f"{field} names '{r}'")
    if not bad:
        return []
    ids = ", ".join([PLAYER_ID, *(c.id for c in cast(game))])
    return [
        (
            f"{'; '.join(dict.fromkeys(bad))}: no character has that id. Use only these ids: {ids}. {new_hint}"
        )
    ]


def _newcomers(names: list[str]) -> set[str]:
    return {k for n in names for k in (n.strip().lower(), slugify(n, "_")) if k}


def unknown_id_problems(game: GameState, res: Adjudication) -> list[str]:
    """Every id the adjudicator names is a known one (TASK-035.4): characters, the place it moves the player to and
    the entities it says are the same. An unknown id is refused, with the ids it may use."""
    new = _newcomers([p.name for p in res.new_people])
    su = res.scene_update
    problems = _unknown_people(
        game,
        [
            *(
                (f"accepted_events[{i}].actor_ids", ev.actor_ids)
                for i, ev in enumerate(res.accepted_events)
            ),
            *(
                (f"accepted_events[{i}].witness_ids", ev.witness_ids)
                for i, ev in enumerate(res.accepted_events)
            ),
            ("scene_update.add_present_ids", su.add_present_ids),
            ("scene_update.remove_present_ids", su.remove_present_ids),
            *(
                (f"scene_update.on_line[{i}].character_id", [o.character_id])
                for i, o in enumerate(su.on_line)
            ),
            *(
                (f"npc_updates[{i}].character_id", [u.character_id])
                for i, u in enumerate(res.npc_updates)
            ),
            *(
                (f"beat_sheet.moments[{i}].who", [m.who])
                for i, m in enumerate(res.beat_sheet.moments)
            ),
        ],
        new,
    )
    if (pid := su.place_id.strip()) and E.find(game, EntityKind.PLACE, pid) is None:
        listed = ", ".join(f"{e.id} ({e.name})" for e in E.listed_places(game)) or "none yet"
        problems.append(
            f"scene_update.place_id is '{pid}', which is no listed place. Give a listed place's id ({listed}), or "
            "leave place_id empty and give a new place's short name in scene_update.location"
        )
    for i, sa in enumerate(res.same_as):
        a, b = E.get(game, sa.id), E.get(game, sa.same_as)
        if a is None or b is None or a.kind != b.kind or a.id == b.id:
            problems.append(
                f"same_as[{i}] joins '{sa.id}' and '{sa.same_as}': both must be listed ids of the same kind (two "
                "places, or two things) and not the same id. Leave same_as empty unless that holds"
            )
    return problems


def _destination(game: GameState, res: Adjudication) -> str:
    """The place the scene is in after this answer: a listed id it moves to, a known place it names, else here
    ('' for a new place)."""
    su = res.scene_update
    if su.place_id.strip() and (pid := E.find(game, EntityKind.PLACE, su.place_id)):
        return pid
    if su.location.strip():
        return E.find(game, EntityKind.PLACE, su.location) or ""
    return game.scene.place_id


def place_problems(game: GameState, res: Adjudication) -> list[str]:
    """TASK-037: one home for a thing (TASK-037.3), the ids of the ways and of the place a new one is part of
    (TASK-037.5), and an entrance for a character brought in from where they were last seen (TASK-037.7)."""
    su = res.scene_update
    problems: list[str] = []
    dest = _destination(game, res)
    parted = {
        found.id for ref in su.player_loses if (found := find_item(game.inventory, ref)) is not None
    }
    lines = [(i, part) for i, raw in enumerate(su.objects) for part in PL.split_lines([raw])]
    for i, line in lines:
        tid, _ = PL.split_id(line)
        if not tid:
            continue
        t = E.get(game, tid)
        if t is None or t.kind != EntityKind.ITEM:
            continue  # an id nothing has: a new thing (``places.set_things``); not worth a retry (EXP-075)
        was = PL.where(game, t.id)
        if was == PL.CARRIED and t.id not in parted:
            problems.append(
                f"scene_update.objects[{i}] lists [{t.id}] '{t.name}', which the player carries: list it here only "
                "if the player puts it down in this beat, and then also in player_loses; else leave it out"
            )
        elif (
            was not in (PL.CARRIED, PL.GONE, "", dest)
            and not (dest != game.scene.place_id and was == game.scene.place_id)
        ):  # on a move, a thing of the place left stays there (``places.set_things``): no retry for it
            problems.append(
                f"scene_update.objects[{i}] lists [{t.id}] '{t.name}', which is in {E.title(game, was)} [{was}]: a "
                "thing is in one place. Leave it out of this list, unless someone brings it here in this beat"
            )
    for i, w in enumerate(su.ways):
        if w.to.strip() and E.find(game, EntityKind.PLACE, w.to) is None:
            problems.append(
                f"scene_update.ways[{i}].to is '{w.to}', which is no listed place: give a listed place's id, or "
                "leave the way out"
            )
    if (inside := su.inside.strip()) and E.find(game, EntityKind.PLACE, inside) is None:
        problems.append(
            f"scene_update.inside is '{inside}', which is no listed place: give the listed place the new one is "
            "part of, or leave it empty"
        )
    # TASK-122: one on the line who is added arrives in body, and needs an entrance
    present = set(OL.in_body(game))
    chars = characters(game)
    for cid in resolve(game, su.add_present_ids, allow_player=False):
        seen = game.last_seen.get(cid, "")
        if cid in present or not seen or seen == dest or E.get(game, seen) is None:
            continue
        if any(resolve_one(game, m.who, allow_player=True) == cid for m in res.beat_sheet.moments):
            continue
        who = chars[cid].name if cid in chars else cid
        problems.append(
            f"scene_update.add_present_ids brings in {who} ({cid}), who was last seen in "
            f"{E.title(game, seen)}: give them an entrance in the beat (a moment where {who} arrives), or leave "
            "them out of add_present_ids"
        )
    return problems


def adjudication_problems(
    game: GameState,
    proposals: dict[str, ActorProposal],
    res: Adjudication,
    action: PlayerAction | None = None,
    read: FinaleRead | None = None,
) -> list[str]:
    """``action``: the player's interpreted input (None: a beat without one). ``read``: the player's answer to the
    finale's open question this turn, read on its own (None: not read)."""
    player = game.player.name
    sheet = res.beat_sheet
    problems = _finale_problems(game, res, action, read)
    named = [
        ("outcome", sheet.outcome),
        *((f"moments[{i}].does", m.does) for i, m in enumerate(sheet.moments)),
        *((f"may_state[{i}]", f) for i, f in enumerate(sheet.may_state)),
        ("closing_hook", sheet.closing_hook),
    ]
    for field, text in named:
        if text and (hit := names_player(text, player)):
            problems.append(
                f'beat_sheet.{field} calls the player "{player}" ("…{hit}…"): the prose is in the second person, '
                'so write "you"'
            )
    chars = characters(game)
    present = _present_after(game, res)
    for i, m in enumerate(sheet.moments):
        cid = resolve_one(game, m.who, allow_player=True)
        if cid == PLAYER_ID and (m.says or m.does):
            problems.append(
                f"beat_sheet.moments[{i}] scripts the player: what {player} says and does is theirs alone; "
                "put what they perceive in outcome"
            )
        elif cid in chars:
            c = chars[cid]
            if cid not in present and cid not in proposals:
                problems.append(
                    f"beat_sheet.moments[{i}] is {c.name} ({cid}), who is not present: list them in "
                    "scene_update.add_present_ids if they arrive in this beat, else drop the moment"
                )
    problems += unknown_id_problems(game, res)
    problems += place_problems(game, res)
    problems += SC.problems(game, res, action)  # TASK-042: the clock
    problems += _player_act_problems(game, res, action)
    problems += _belongings_problems(game, res, action)
    # TASK-034: the card's calendar (none of these apply to a card without one)
    problems += cal.update_problems(game, res.milestone_updates)
    problems += cal.played_problems(game, res.calendar_played)
    problems += G.change_problems(
        game, res
    )  # TASK-036: the card's gauges (none on a card without them)
    return (
        problems  # lines for an actor who made no proposal: ``fix_silent_lines``, without a retry
    )


# --- TASK-004: the player's acts are the player's ---
_ACT_SHARE = (
    0.6  # an event or outcome that carries this share of an act's content words is that act
)
_ACT_MIN_WORDS = 2  # ... and at least this many of them (one shared word is any answer to the act)
_SUFFIXES = ("ing", "ed", "es", "s")
# The player's own stated act takes them somewhere, with leaves_scene false (a move inside one ship or building is not
# leaving a scene). EXP-062: "boards the lift", "enters the room". TASK-038 (EXP-071.F3): "follows Ivo down the
# ladder", "climbs the ladder up to the cargo junction", "walks back toward Airlock C", "walks on beside Abara",
# "starts for the ladder". Still not a move: a step or a perch where they stand, which the adjudicator had turned
# into being led or taken on (EXP-062.F2: "takes the first step down", "climbs the stoop"; "steps onto one humming
# stone" became crossing to the rowan), a gesture ("runs her glove along the seal", "follows his gaze to the door").
_WAY = (
    r"(?:in|into|inside|out|outside|through|back|down|up|on|onward|ahead|forward|along|across|over|past|after|"
    r"toward|towards|to|beside|alongside|behind|with|away)"
)
# a look or a limb gone along is a gesture ("follows his gaze to the door", "crosses her arms")
_BODY = (
    r"(?:his|her|their|its|my|your|the)\s+(?:gaze|eyes?|look|glance|finger|line|hand|arm|leg)s?\b"
)
_WORD = r"[\w'\N{RIGHT SINGLE QUOTATION MARK}-]+"
# up to three words between the verb and the way, none of them a look or a limb
_ALONG = r"(?:\s+(?!" + _BODY + r")" + _WORD + r"){0,3}?\s+"
_GOES = re.compile(
    r"\b(?:enter(?:s|ed|ing)?|board(?:s|ed|ing)?|leav(?:es|ing)|exit(?:s|ed|ing)?|"
    # a step goes through, in or out (a step down, up to or onto something is a step where they stand); "steps past
    # Marrin into the room"
    r"(?:steps?|stepp(?:ed|ing))" + _ALONG + r"(?:in|into|inside|out|outside|through)|"
    r"(?:steps?|stepp(?:ed|ing))\s+(?:back|over|across)\s+to|"
    # going: the way may come after what is gone along ("climbs the ladder up to", "follows Ivo down")
    r"(?:go(?:es|ing)?|went|walk(?:s|ed|ing)?|head(?:s|ed|ing)?|climb(?:s|ed|ing)?|follow(?:s|ed|ing)?|"
    r"lead(?:s|ing)?|led|hurr(?:y|ies|ied|ying)|return(?:s|ed|ing)?|descend(?:s|ed|ing)?|ascend(?:s|ed|ing)?|"
    r"mak(?:e|es|ing)\s+(?:her|his|their|my|your)\s+way|wad(?:e|es|ed|ing)|crawl(?:s|ed|ing)?|"
    r"march(?:es|ed|ing)?|wander(?:s|ed|ing)?|strides?|strode|striding|creep(?:s|ing)?|crept)"
    + _ALONG
    + _WAY
    + r"|"
    # crossing a threshold into somewhere ("crosses the velvet rope into the warm red room", not "crosses her arms")
    r"cross(?:es|ed|ing)?"
    + _ALONG
    + r"(?:in|into|inside|out|through|to|toward|towards|past|behind)|"
    # running, slipping, ducking: only straight on the way ("runs out", not "runs her glove along")
    r"(?:run(?:s|ning)?|ran|slip(?:s|ped|ping)?|duck(?:s|ed|ing)?)\s+" + _WAY + r"|"
    # moving or drifting, likewise and never "to" ("moves ahead of Adelaide toward the library", "drift into the
    # dressing room"; not "moves the chair toward the fire", "drifts the candle flame toward the shelf", nor "moves to
    # return Mr. Gong's jack", EXP-062's SOLSTICE t18, read as a railroad)
    r"(?:mov(?:e|es|ed|ing)|drift(?:s|ed|ing)?)\s+(?:in|into|inside|out|outside|through|back|on|onward|ahead|along|"
    r"across|past|after|toward|towards|away)|"
    # setting off for a place
    r"(?:start(?:s|ed|ing)?|set(?:s|ting)?\s+off|mak(?:e|es|ing)|head(?:s|ed|ing)?|go(?:es|ing)?)\s+for|"
    # falling in with someone
    r"f(?:alls?|ell|alling)\s+(?:in|into)\s+(?:on|with|beside|behind|alongside|step))\b",
    re.IGNORECASE,
)
# a word before the verb that makes it a noun or someone else's doing ("the first step down", "her head toward the
# door", "is led out")
_GOES_NOUN = re.compile(
    r"\b(?:a|an|the|his|her|their|its|my|your|first|next|last|one|is|are|being|gets?)\s+$",
    re.IGNORECASE,
)
# ... or the act only put off or refused ("refuses to follow", "does not go in")
_NOT_GOING = re.compile(
    r"\b(?:not|never|refuses?|refused|declines?|declined|won't|doesn't|didn't|can't|cannot|pretends?|offers?)"
    r"(?:\s+to)?\s+$",
    re.IGNORECASE,
)
# the player tells someone to lead or take them, aloud or privately ("Lead on, Mr. Marrin", "Take us to Mercer
# Street now")
_LED = re.compile(
    r"\b(?:lead\s+on|lead\s+the\s+way|lead\s+us|after\s+you|"
    r"take\s+(?:me|us)\s+(?:"
    + _WORD
    + r"\s+){0,2}?(?:to|out|in|inside|back|down|up|home|there|through|away|by)|"
    r"show\s+(?:me|us)\s+the\s+way)\b",
    re.IGNORECASE,
)


def player_goes(action: PlayerAction) -> bool:
    """The player's own act or words this turn take them somewhere: they go, climb, follow, walk on, or tell someone
    to lead or take them (TASK-038). A move the player leaves to someone else, or only announces, is not theirs."""
    for act in action.physical_actions:
        for m in _GOES.finditer(act):
            before = act[: m.start()]
            if not _GOES_NOUN.search(before) and not _NOT_GOING.search(before):
                return True
    return any(_LED.search(s) for s in (action.speech, action.private_speech) if s)


# a text that names the act only to answer it, ask it or put it off does not carry it out
_NOT_DONE = re.compile(
    r"\b(?:not|never|no|nor|refuses?|refused|declines?|declined|forbids?|won't|doesn't|didn't|can't|cannot|asks?|"
    r"asked|wants?|offers?|offered|proposes?|proposed|suggests?|whether|if|until|before|lets?|allows?|permits?)\b",
    re.IGNORECASE,
)
_PUT = {
    PendingKind.ANNOUNCED: "announced",
    PendingKind.CONDITIONAL: "made conditional",
    PendingKind.PROPOSED: "proposed",
    PendingKind.ASKED: "asked leave for",
    PendingKind.OFFERED: "offered",
}


def _stems(text: str) -> set[str]:
    """Content words with a plain ending cut, so "opens" and "opened" are "open" and "shoes" is "shoe"."""
    out = set()
    for w in _words(text):
        for s in _SUFFIXES:
            if w.endswith(s) and len(w) - len(s) >= _WORD_CHARS:
                w = w[: -len(s)]  # noqa: PLW2901 - the word, stemmed
                break
        out.add(w)
    return out - {"you", "your", "yours", "player"}


def does_act(act: str, text: str) -> bool:
    """``text`` (an event, the outcome, a moment) carries most of the act's content words: it plays the act out."""
    if _NOT_DONE.search(text):
        return False
    words = _stems(act)
    shared = words & _stems(text)
    return len(shared) >= _ACT_MIN_WORDS and len(shared) >= _ACT_SHARE * len(words)


def _player_act_problems(
    game: GameState, res: Adjudication, action: PlayerAction | None
) -> list[str]:
    """The player's open acts stay undone and the player is not moved (an NPC doing the player's act is left to the
    prompt's rule: EXP-062 found no word-overlap test that tells it from an NPC's answer)
    (TASK-004.1, TASK-004.3; EXP-034.F1: on 21 % of turns the adjudicator acted for the player, mainly by moving them
    and by carrying out what they only announced or asked)."""
    if action is None:
        return []
    problems = []
    for a in open_acts(game):
        done = [
            f"accepted_events[{i}]"
            for i, ev in enumerate(res.accepted_events)
            if does_act(a.act, ev.description)
        ]
        if does_act(a.act, res.beat_sheet.outcome):
            done.append("beat_sheet.outcome")
        if done:
            problems.append(
                f'{" and ".join(done)} carry out "{a.act}", which the player only {_PUT[a.kind]} (OPEN ACTS): it stays '
                "undone in this beat, by the player and by anyone else. Say how the others answer it (allow, refuse, "
                "wait), and leave the act to the player's next input"
            )
    su = res.scene_update
    target = E.find(game, EntityKind.PLACE, su.place_id) if su.place_id.strip() else None
    if target is None and su.location.strip():
        target = E.find(game, EntityKind.PLACE, su.location) or "new"
    new = E.name(game, target or "") or su.location.strip()
    if (
        target
        and game.scene.place_id
        and target != game.scene.place_id
        and not player_moves_on(action)
        and not _skip_is_players(game, action)
        and not player_goes(action)
    ):
        problems.append(
            f"scene_update moves the player to '{new}', but the player has not left: they go only where "
            "they choose. Keep the location, unless the player's own act this turn takes them there; someone may "
            "ask them to come along, or go without them"
        )
    return problems


def _mentioned(name: str, action: PlayerAction) -> bool:
    said = " ".join(
        [action.summary, action.speech, action.private_speech, *action.physical_actions]
    )
    return bool(_stems(name) & _stems(said))


def _unstated_losses(
    game: GameState, res: Adjudication, action: PlayerAction | None
) -> list[tuple[str, CarriedItem]]:
    """The entries of player_loses, with their items, that the player's input does not mention (TASK-004.2)."""
    if action is None:
        return []
    return [
        (ref, item)
        for ref in res.scene_update.player_loses
        if (item := find_item(game.inventory, ref)) is not None
        and not _mentioned(item.name, action)
    ]


def _belongings_problems(
    game: GameState, res: Adjudication, action: PlayerAction | None
) -> list[str]:
    return [
        f"scene_update.player_loses takes '{item.name}' ({ref}) from the player, "
        "who did not give, drop or use it this turn: what they carry changes only by their own stated act. Keep "
        "it (someone may ask for it)"
        for ref, item in _unstated_losses(game, res, action)
    ]


def fix_belongings(game: GameState, res: Adjudication, action: PlayerAction | None) -> list[str]:
    """After the retry: a carried item the player did not part with stays carried (TASK-004.2; the state sides with
    the player, as on what they state about their own character)."""
    kept = [ref for ref, _ in _unstated_losses(game, res, action)]
    if not kept:
        return []
    res.scene_update.player_loses = [r for r in res.scene_update.player_loses if r not in kept]
    return [f"kept carried: {', '.join(kept)} (the player did not part with it)"]


def fix_silent_lines(
    game: GameState, proposals: dict[str, ActorProposal], res: Adjudication
) -> list[str]:
    """Drop the lines a beat sheet gives an actor NPC who made no proposal this beat (they may still act silently;
    a moment left with nothing in it goes). This was the check's most common retry: about two thirds of its flags on
    2026-11-17's games, on 12 % of turns, and the retry only ever asked for exactly this."""
    chars = characters(game)
    dropped, kept = [], []
    for m in res.beat_sheet.moments:
        cid = resolve_one(game, m.who, allow_player=False)
        c = chars.get(cid or "")
        if c and cid not in proposals and not is_adhoc(c):
            # a cue to speak ("answers without a flicker") is a line too (TASK-021.1)
            does = unspoken(m.does)
            if m.says or m.exact_words or m.key_phrase or does != m.does:
                m.says = m.exact_words = m.key_phrase = ""
                # their silence is said: without it the writer voices a fact they are seen to read (TASK-021 rung 1,
                # Orison fz T11: Abara spoke the board's line in 2 of 3 replies without it, 0 of 5 with it)
                m.does = does and does.rstrip(" .") + ", saying nothing."
                dropped.append(c.name)
        if m.says or m.does or m.exact_words or m.key_phrase:
            kept.append(m)
    res.beat_sheet.moments = kept
    # their words do not come in through the record either (the same report: an actor whose call failed had a line in
    # the accepted events, and the line reached the prose)
    events = []
    for ev in res.accepted_events:
        actors = [chars.get(cid) for cid in resolve(game, ev.actor_ids, allow_player=False)]
        silent = bool(actors) and all(
            c is not None and c.id not in proposals and not is_adhoc(c) for c in actors
        )
        if silent and _SPEECH.search(ev.description):
            dropped.extend(c.name for c in actors if c is not None)
            continue
        if silent:  # speech further in ("…, finds the shutdown column, and reads off that …"): its actions stay
            rest = unspoken(ev.description, subject_first=True)
            if rest != ev.description:
                dropped.extend(c.name for c in actors if c is not None)
                if not rest:
                    continue
                ev.description = rest
        events.append(ev)
    res.accepted_events = events
    # nor through the outcome: a sentence a silent actor is the subject of and speaks in goes ("Abara, reading the same
    # board, finds the shutdown column and reads off that …", Orison fz T11: the writer gave her the line word for
    # word). A sentence with another subject ("You ask Abara …") is not theirs to lose
    silent_names = {  # each capitalised part of a silent actor's name -> the name
        part: c.name
        for c in chars.values()
        if c.id not in proposals and not is_adhoc(c)
        for part in re.findall(r"[A-Z][\w'-]{2,}", c.name)
    }
    if silent_names and _spoken(res.beat_sheet.outcome):
        sentences = []
        for sentence in _SENTENCES.split(res.beat_sheet.outcome.strip()):
            first = re.match(
                r"(?:(?:And|Then|But)\s+)?(?:Captain\s+|The\s+)?([A-Z][\w'-]+)", sentence
            )
            if first and first[1] in silent_names and _spoken(sentence):
                dropped.append(
                    silent_names[first[1]]
                )  # the acts are in the moments; the outcome is a summary
                continue
            sentences.append(sentence)
        res.beat_sheet.outcome = " ".join(sentences)
    return (
        [f"dropped lines of NPCs who made no proposal: {', '.join(dict.fromkeys(dropped))}"]
        if dropped
        else []
    )


def fix_finale(
    game: GameState,
    res: Adjudication,
    action: PlayerAction | None = None,
    read: FinaleRead | None = None,
) -> list[str]:
    """Once the climax is settled the chapter's end is the player's to take (``chapter_end_offered``): the scene
    never closes on the turn the climax is settled unless the player moves on, and after it only when the player
    leaves or lets time pass (devel/docs/experiments/0.4.x-chapter-pacing-live.md: a close decided by the
    adjudicator was judged early in 5 of 10 and 5 of 9 chapters).

    The answer and the outcome line are given once, on the turn the climax is settled: after it they are cleared
    (the fourth run: rewritten on post-climax turns in 6 of 11 games).

    ``read``: the player's answer read on its own while the climax is open; the label follows it, and an answer
    that settles the question marks the climax reached, never abandoned (the fifth run: both Orison chapters filed
    a staged refusal as abandoned). When the climax is settled on a read of none, the label follows the mark."""
    fixed = []
    settled_before = game.arc_state == ArcState.FINALE and 0 < game.climax_resolved_turn < game.turn
    if settled_before and (res.finale_answer != FinaleAnswer.NONE or res.finale_outcome.strip()):
        res.finale_answer, res.finale_outcome = FinaleAnswer.NONE, ""
        fixed.append(
            "cleared finale_answer/finale_outcome: the climax was settled on an earlier turn"
        )
    if read is not None and not settled_before:
        fixed += _follow_read(game, res, read)
    return fixed + _keep_open(game, res, action)


def _follow_read(game: GameState, res: Adjudication, read: FinaleRead) -> list[str]:
    top = climax(game)
    if game.arc_state != ArcState.FINALE or top is None:
        return []
    fixed = []
    if read.answer in ANSWERED:
        for u in res.milestone_updates:
            if u.milestone_id == top.id and u.status == MilestoneStatus.ABANDONED:
                u.status = MilestoneStatus.REACHED
                fixed.append(
                    f"marked the climax reached, not abandoned: the player {read.answer} it"
                )
    label = read.answer
    if label not in ANSWERED and _settled_this_turn(game, res):
        label = res.finale_answer if res.finale_answer in ANSWERED else FinaleAnswer.DECIDED
    if res.finale_answer != label:
        fixed.append(f"finale_answer {res.finale_answer} → {label} (the answer as read)")
        res.finale_answer = label
    return fixed


def fix_early_climax(game: GameState, updates: list[MilestoneUpdate]) -> list[str]:
    """While the arc is active its climax stays open: the finale stages it (0.4.x chapter-pacing-live, regression
    check: marked reached on its original condition before the finale in 2 of 6 finales, which then had no question
    to stage). Removes such updates from ``updates`` in place."""
    top = climax(game)
    if game.arc_state != ArcState.ACTIVE or top is None:
        return []
    early = [u for u in updates if u.milestone_id == top.id and u.status in DONE_MILESTONES]
    for u in early:
        updates.remove(u)
    return (
        [f"kept the climax ({top.id}) open: it is settled in the finale, not before"]
        if early
        else []
    )


def _keep_open(game: GameState, res: Adjudication, action: PlayerAction | None) -> list[str]:
    if game.arc_state != ArcState.FINALE or not res.scene_closed or player_moves_on(action):
        return []
    if not climax_resolved(game, res.milestone_updates):
        return []
    if _settled_this_turn(game, res):
        res.scene_closed, res.scene_summary = False, ""
        return [
            "kept the scene open: the climax is settled this turn, the player acts on the outcome first"
        ]
    if not time_is_players(action):
        res.scene_closed, res.scene_summary = False, ""
        return ["kept the scene open: the chapter's end is the player's to take"]
    return []


def fix_witnesses(game: GameState, res: Adjudication) -> list[str]:
    """Whoever does something perceives it: add each event's actors to its witnesses."""
    added = []
    for e in res.accepted_events:
        have = {resolve_one(game, w) or w.strip().lower() for w in e.witness_ids}
        for a in e.actor_ids:
            key = resolve_one(game, a) or a.strip().lower()
            if key and key not in have:
                e.witness_ids.append(a)
                have.add(key)
                added.append(a)
    return (
        [f"added actors to their events' witnesses: {', '.join(dict.fromkeys(added))}"]
        if added
        else []
    )


def _absent(game: GameState, d: DirectorTurn) -> tuple[set[str], list[str], list[str]]:
    """(who is present or entering, absent ids given directions, absent ids marked urgent)."""
    here = (
        set(game.scene.present_character_ids)
        | set(resolve(game, d.enter_character_ids, allow_player=False))
        | set(OL.resolved(game, d.on_line))  # TASK-122.1
    )
    directed = [
        cid
        for a in d.actor_directions
        if (cid := resolve_one(game, a.character_id, allow_player=False)) and cid not in here
    ]
    urgent = [c for c in resolve(game, d.urgent_character_ids, allow_player=False) if c not in here]
    return here, directed, urgent


def _words(text: str) -> set[str]:
    return {
        w
        for w in _PLAIN_WORDS.findall(text.lower())
        if len(w) >= _WORD_CHARS and w not in _LITTLE_WORDS
    }


def _restaging_problems(game: GameState, d: DirectorTurn, action: PlayerAction | None) -> list[str]:
    """A restaged climax is the chapter's decision with every answer an act, not one the player is already making
    (0.4.x finale play-through, fourth run: 9 of 11 restaged questions were smaller than the chapter's, three close
    to a choice already made, and one with a do-nothing branch never ended). A word check for an answer the player
    was already giving never fired in the fifth run and was dropped: the director is shown the answers read so far
    (``prompts.finale_note``) instead."""
    condition = d.finale_climax.strip()
    if not may_change_question(game, condition, d.finale_answers, action):
        return []
    problems = []
    answers = [a.strip() for a in d.finale_answers if a.strip()]
    if len(answers) < _ANSWERS:
        problems.append(
            "finale_climax restages the climax but finale_answers does not list its answers: give the 2-3 "
            "answers it is put with, each an act the player character can do here"
        )
    if m := _NO_ACT_BRANCH.search(condition):
        problems.append(
            f'finale_climax has a branch that is no act ("…{m.group(0)}…"): every answer is something the player '
            "character does — say what the other choice does instead (refuses aloud, gives it to someone else, "
            "walks out with it)"
        )
    passive = [a for a in answers if _NO_ACT_ANSWER.search(a)]
    if passive:
        problems.append(
            f"finale_answers has an answer that is no act ({'; '.join(passive)}): each answer is something the "
            "player character does"
        )
    steps = [a for a in answers if _STEP_ANSWER.search(a)]
    if steps:
        problems.append(
            f"finale_answers has an answer that is a step towards the decision, not the decision ({'; '.join(steps)}): "
            "going in, sitting down, meeting or hearing someone out settles nothing. Each answer is the decision "
            "itself, taken one way"
        )
    problems += _others_problems(game, condition, answers)
    problems += _unseen_problems(game, condition, answers)
    return problems


def _npc_names(game: GameState) -> list[str]:
    """The words that name the other characters: each name's parts long enough to count, and the ids."""
    names = set()
    for cid, c in characters(game).items():
        names.add(cid)
        names.update(p for p in re.split(r"[\s,.]+", c.name) if len(p) >= MIN_NAME_PART)
    return sorted(names, key=len, reverse=True)


def _others_problems(game: GameState, condition: str, answers: list[str]) -> list[str]:
    """TASK-002.3: every answer is the player character's own act, never what another character decides or does
    (EXP-028: "let the colonel settle it"; "refuse it and the crew purges the core", the captain's call)."""
    names = "|".join(re.escape(n) for n in _npc_names(game))
    who = rf"(?:the\s+)?(?:{names + '|' if names else ''}{_GROUPS})"
    # a named character or a group (not a pronoun, which may be the player) that "will" act, anywhere: "tells her the
    # crew will be at her core" (EXP-031's reproducer, The Orison ch. 2)
    named = rf"(?:the\s+)?(?:{names + '|' if names else ''}{_NAMED_GROUPS})"
    acting = re.compile(
        rf"\b(?:and|so|while|then)\s+(?:that\s+)?{who}\s+(?:will\s+\w+|\w+s)\b|^\s*{who}\s+(?:will\s+\w+|\w+s)\b"
        rf"|\b{named}\s+(?:will|would|is to|are to|must)\s+\w+"
    )
    others = [a for a in answers if _OTHERS_DECIDE.search(a) or acting.search(a)]
    if _OTHERS_DECIDE.search(condition) or acting.search(condition):
        others.append(condition)
    if not others:
        return []
    return [
        (
            f"finale_answers has an answer that is another character's decision or act ({'; '.join(others)}): each "
            "answer is what the player character does with their own means. Name the act that is theirs (refuse "
            "aloud, give the order if it is theirs to give, hand it over) and leave what the others do to the beats "
            "after it"
        )
    ]


def _seen_text(game: GameState) -> str:
    """Everything the player has read or written in the story, the names of the people in it and the scene's place
    and time (shown with the story), lowercased."""
    text = [e.text for e in game.transcript if e.kind in STORY_KINDS and e.text]
    text += [c.name for c in characters(game).values()] + [
        game.player.name,
        game.scene.location,
        game.scene.time,
    ]
    places = [
        (e.step.data or {}).get("scene_update") or {} for e in game.transcript if e.step is not None
    ]
    text += [p.get("location") or "" for p in places if isinstance(p, dict)]
    if game.base.scene is not None:
        text.append(game.base.scene.location)
    return " ".join(text).lower()


def _unseen_problems(game: GameState, condition: str, answers: list[str]) -> list[str]:
    """TASK-002.3: the question rests only on what the player has been shown (EXP-028: The Orison ch. 2's "212
    sleepers", a figure only the planner knew). A name or figure in the question that never appeared in the story the
    player has read is shown back once; a capitalised word at the start of a sentence is not taken for a name."""
    seen = _seen_text(game)
    seen_words = {re.sub(r"'s$", "", w).strip("'") for w in _PLAIN_WORDS.findall(seen)}
    unseen = []
    for text in [condition, *answers]:
        for m in _NAME_TOKEN.finditer(text):
            token = m.group(0)
            if token[0].isupper() and _SENTENCE_START.search(text[: m.start()]):
                continue
            plain = re.sub(rf"['{_TYPOGRAPHIC_APOSTROPHE}]s$", "", token.lower().strip(".,:"))
            known = (
                plain in seen
                if plain[0].isdigit() or "-" in plain
                else plain.strip("'") in seen_words
            )
            if not known and token not in unseen:
                unseen.append(token)
    if not unseen:
        return []
    return [
        (
            f"finale_climax or finale_answers name what the player has never been shown in the story "
            f"({', '.join(unseen)}): the question rests only on what the player character has seen or been told. "
            "Leave it out, or have someone present say it in this beat"
        )
    ]


def _asker_problems(game: GameState, d: DirectorTurn, chosen: BeatCandidate | None) -> list[str]:
    """TASK-002.1: the beat that puts the question has someone present say it with its answers (EXP-028: Leo ch. 2's
    and Thistle ch. 2's answers were never voiced, and Thistle's finale ran 14 turns)."""
    if (
        chosen is None
        or chosen.finale_move != FinaleMove.QUESTION
        or game.arc_state != ArcState.FINALE
    ):
        return []
    present = [c for c in game.scene.present_character_ids if c != PLAYER_ID]
    entering = [
        c
        for c in [
            *resolve(game, d.enter_character_ids, allow_player=False),
            *OL.resolved(game, d.on_line),  # TASK-122: one on the line may put the question
        ]
        if c not in present
    ]
    if not present and not entering:
        return []
    asker = (
        resolve_one(game, d.finale_asker_id, allow_player=False)
        if d.finale_asker_id.strip()
        else None
    )
    if asker in present or asker in entering:
        return []
    choices = ", ".join(f"{name_of(game, c)} ({c})" for c in [*present, *entering])
    return [
        (
            "the chosen beat puts the chapter's question to the player (finale_move question), but finale_asker_id does "
            f"not name who present puts it: name one of {choices}, who asks it in their own words and names every answer"
        )
    ]


def _open_milestones(game: GameState) -> set[str]:
    """The open milestones a beat may move toward: not those of a later day (TASK-034)."""
    return {
        m.id
        for m in cal.due_milestones(game, game.arc.milestones)
        if game.milestone_status.get(m.id, MilestoneStatus.PENDING) in OPEN_MILESTONES
    }


def _director_ids(d: DirectorTurn) -> list[tuple[str, list[str]]]:
    return [
        ("enter_character_ids", d.enter_character_ids),
        *((f"on_line[{i}].character_id", [o.character_id]) for i, o in enumerate(d.on_line)),
        ("exit_character_ids", d.exit_character_ids),
        ("urgent_character_ids", d.urgent_character_ids),
        *(
            (f"actor_directions[{i}].character_id", [a.character_id])
            for i, a in enumerate(d.actor_directions)
        ),
        ("finale_asker_id", [d.finale_asker_id]),
    ]


def director_problems(
    game: GameState, d: DirectorTurn, chapter_turns: int = 0, action: PlayerAction | None = None
) -> list[str]:
    """``chapter_turns``: the chapter's turn budget (0: none). Behind it, the chosen beat must move an open milestone,
    or the answer must close one (reached or abandoned). ``action``: the player's interpreted input. In the finale
    the chosen beat stays in the present unless the player moves the scene on."""
    _, directed, urgent = _absent(game, d)
    problems = _unknown_people(
        game,
        _director_ids(d),
        new_hint="Someone not yet in the story has no id: say in the chosen beat's description who comes in, and the "
        "Game Master brings them in by name",
    )
    problems += [
        f"{name_of(game, cid)} ({cid}) is not present but is in {field}: add them to enter_character_ids if they "
        "should come in now, else leave them out"
        for field, ids in (("actor_directions", directed), ("urgent_character_ids", urgent))
        for cid in dict.fromkeys(ids)
    ]
    problems += _restaging_problems(game, d, action)
    chosen = (
        d.candidates[max(0, min(d.chosen_index, len(d.candidates) - 1))] if d.candidates else None
    )
    if (
        chosen
        and chosen.skips_time
        and game.arc_state == ArcState.FINALE
        and not d.arc_revision_reason
        and not time_is_players(action)
    ):
        problems.append(
            "the chosen beat skips time or moves the player (skips_time), but the chapter is in its finale and the "
            "player has not asked to move on: the climax comes to the player where and when they are now. Choose a "
            "beat in the present scene; if the climax was planned for another time or place, restage it "
            "(finale_climax)"
        )
    if (
        chosen
        and game.arc_state == ArcState.FINALE
        and climax(game) is not None
        and not climax_resolved(game, d.milestone_updates)
        and not d.arc_revision_reason
        and not player_moves_on(
            action
        )  # the beat follows the player out; the question follows in the new scene
        and not game.pending_ooc  # a scene the player asked for opens gently
        and not held(game)  # nor is the finale pressed while a standing wish holds it (TASK-020)
    ):
        if not game.finale_staged and chosen.finale_move != FinaleMove.QUESTION:
            # TASK-013.1: only a beat that puts the question stages the finale
            problems.append(
                "the chapter has come to its finale and its question has not been put yet: the chosen beat puts it "
                "to the player now (finale_move question), said by someone present (finale_asker_id) with every "
                "answer named; restage the climax (finale_climax, finale_answers) if it is not yet a decision the "
                "player can make here"
            )
        elif (
            game.finale_staged
            and chosen.kind == BeatKind.SURPRISE
            and chosen.finale_move != FinaleMove.QUESTION
        ):
            problems.append(
                "the chosen beat is a surprise, but the chapter's question has been put: a new discovery, place or "
                "thing to examine widens the question instead of pressing it. Choose a beat that raises the price of one of the answers or makes someone act on it "
                "(consequence, opposition or stakes)"
            )
        elif chosen.finale_move == FinaleMove.NONE:
            problems.append(
                "the chapter is in its finale with its climax open, and the chosen beat changes nothing "
                "(finale_move none): choose a beat in which a consequence that was threatened lands or a deadline "
                "runs out (consequence), someone with a stake acts without waiting for the player (opposition), or "
                "a new fact or cost changes the question (stakes), and label it. Never restate a demand"
            )
        elif (
            chosen.finale_move == FinaleMove.STAKES
            and game.finale_staged
            and game.current_beat is not None
            and game.current_beat.finale_move == FinaleMove.STAKES
        ):
            problems.append(
                "the chosen beat adds a new fact or cost (finale_move stakes), and so did the last one: facts "
                "alone widen the question without pressing it. Choose a beat in which something that was "
                "threatened happens or a deadline runs out (consequence), or someone with a stake acts without "
                "waiting for the player (opposition)"
            )
        elif (
            chosen.finale_move == FinaleMove.QUESTION
            and not may_restage(game, action)
            and not may_change_question(game, d.finale_climax, d.finale_answers, action)
        ):  # TASK-013.2: a new decision may be put in the same scene, the same one not again
            problems.append(
                "the chosen beat puts the chapter's question to the player (finale_move question), but it has "
                "already been put in this scene: choose a beat that changes something instead (consequence, "
                "opposition or stakes). If the beat changes the decision itself, restate it (finale_climax, "
                "finale_answers)"
            )
    problems += _asker_problems(game, d, chosen)
    problems += _player_time_problems(game, d, chosen, action)
    problems += _reached_problems(game, d, action)
    if (
        chosen
        and game.arc_state == ArcState.ACTIVE
        and not held(game)  # a standing wish is not to be pressed through (TASK-020)
        and behind_budget(game, chapter_turns)
        and not slows_down(
            action
        )  # the player asked to slow down: the budget does not push this beat
    ):
        required = {m.id for m in required_milestones(game)} & _open_milestones(game)
        # only closing a main milestone helps a chapter behind its budget: a minor one ticked off on the way is the
        # press TASK-020 removes (EXP-040 rung 2, Leo: a minor milestone chosen and marked reached in one answer)
        closes = any(
            u.status in (MilestoneStatus.REACHED, MilestoneStatus.ABANDONED)
            and u.milestone_id in required
            for u in d.milestone_updates
        )
        if chosen.milestone_id not in required and not closes:
            problems.append(
                "the arc is behind its chapter budget (PACING): choose a beat that moves an open main milestone and "
                "set its milestone_id, or abandon a milestone the story has moved past (milestone_updates)"
            )
        elif not closes and (unmoved := _unmoved_milestone(game, chosen)):
            problems.append(
                f"the chosen beat is tagged {chosen.milestone_id} ('{unmoved}'), but nothing in it moves that "
                "milestone: tag a beat only with the milestone it plays toward, through what the player is doing "
                "here, and choose such a beat (PACING), or abandon a milestone the story has moved past"
            )
    # TASK-034: the card's calendar (none of these apply to a card without one)
    problems += cal.update_problems(game, d.milestone_updates)
    problems += cal.beat_problems(game, chosen.milestone_id if chosen else "")
    if d.arc_revision_reason and d.new_milestones:
        problems += cal.plan_problems(cal.active(game), game.calendar_day, d.new_milestones)
    return problems


def _unmoved_milestone(game: GameState, chosen: BeatCandidate) -> str:
    """The title of the milestone the chosen beat is tagged with when the beat shares no word with it (its title,
    summary or completion condition; people's names aside), else "" (0.4.x-phase0-final-run.md, Leo g31c t12: the
    pacing retry tagged m2 "Kettle Street, Tossed" onto a beat that sent the player home)."""
    m = next((m for m in game.arc.milestones if m.id == chosen.milestone_id), None)
    if m is None:
        return ""
    names = _words(" ".join([game.player.name, *(c.name for c in characters(game).values())]))
    milestone = _words(f"{m.title} {m.summary} {m.completion_condition}") - names
    return "" if milestone & (_words(chosen.description) - names) else m.title


def _skip_is_players(game: GameState, action: PlayerAction | None) -> bool:
    """The player chose to let time pass, or asked (out of character) to skip ahead, this turn or just before."""
    return cal.players_skip(game, action)


def _player_time_problems(
    game: GameState, d: DirectorTurn, chosen: BeatCandidate | None, action: PlayerAction | None
) -> list[str]:
    """Only the player sends the player away or lets the hours pass (devel/docs/experiments/0.4.x-phase0-final-run.md:
    Leo's director sent Evelyn home four times while she stayed, and cut to the next morning while she was in a cab
    on her way across town)."""
    problems = []
    leaving = any(
        resolve_one(game, raw, allow_player=True) == PLAYER_ID for raw in d.exit_character_ids
    )
    if leaving and not player_moves_on(action):
        problems.append(
            "exit_character_ids sends the player away, but the player is staying: only the player decides when "
            "they leave. Choose a beat that plays on with the player here (someone may still ask them to go)"
        )
    text = _QUOTED.sub("…", chosen.description) if chosen else ""
    waits = _skip_is_players(game, action)
    if (
        chosen
        and chosen.skips_time
        and game.arc_state != ArcState.FINALE  # the finale's own check (director_problems)
        and not (
            waits or time_is_players(action)
        )  # leaving lets the beat move them, not cut the hours
    ):
        # strict (0.4.x-phase0-final-run.md, live games: Thistle was carried to the Boundary Stone mid-talk, Leo's
        # Evelyn walked to Kettle Street on a pacing fix): the director offers the jump, the player takes it
        problems.append(
            "the chosen beat skips time or moves the player (skips_time), but the player has not left, chosen to "
            "wait, rest or sleep, or asked to skip ahead: the scene goes on in the present, where the player is. "
            "To move the story on, put the choice to them: someone proposes going, or sets a time to meet, and the "
            "player decides"
        )
    elif (jump := _TIME_JUMP.search(text)) and not waits:
        problems.append(
            f'the chosen beat jumps ahead in time ("…{jump.group(0)}…"), but the player has not chosen to wait, '
            "rest or sleep (lets_time_pass) or asked to skip ahead: the scene goes on in the present, with the "
            "player, and follows them where they are going"
        )
    lines = [chosen.description] if chosen else []
    lines += [a.note for a in d.actor_directions]
    if example := next((m for t in lines if (m := _EXAMPLES.search(t))), None):
        problems.append(
            f'the beat or a direction gives examples ("{example.group(0)}"): the actor and the writer take '
            "examples as facts. Decide the specifics (the price, the terms, the name) or leave them to the NPC"
        )
    return problems


def _turn_record(game: GameState, turn: int, action: PlayerAction | None) -> str:
    """What the story records for ``turn``: its summary, events and the player's input (this turn: the action)."""
    if turn == game.turn and action is not None:
        return " ".join([action.summary, action.speech, *action.physical_actions])
    said = " ".join(
        e.text for e in game.transcript if e.turn == turn and e.kind == EntryKind.PLAYER
    )
    events = " ".join(e.description for e in game.ledger if e.turn == turn)
    return f"{game.turn_summaries.get(turn, '')} {events} {said}"


def _reached_problems(game: GameState, d: DirectorTurn, action: PlayerAction | None) -> list[str]:
    """A milestone the director marks reached cites the turn that showed it, and that turn's record bears it out
    (the same report: The Quiet House's director marked a milestone reached on events that never happened, which
    started the finale)."""
    problems = []
    first = game.chapter_start_turn + 1
    for u in d.milestone_updates:
        if u.status != MilestoneStatus.REACHED:
            continue
        cited = [int(n) for n in _CITED_TURN.findall(u.note) if first <= int(n) <= game.turn]
        if not any(
            len(_words(u.note) & _words(_turn_record(game, t, action))) >= _CITED_WORDS
            for t in cited
        ):
            problems.append(
                f"milestone_updates marks {u.milestone_id} reached: say in its note on which turn the story showed "
                "its completion condition met and what happened then ('turn 31: she signs the docket'; this turn "
                f"is turn {game.turn}). If that has not happened yet, leave it active and choose a beat that moves "
                "toward it"
            )
    return problems


def _drop_step_answers(d: DirectorTurn) -> list[str]:
    """A staged answer that is still a step after the director's retry is dropped, when two answers that are acts
    remain (EXP-032: on Gemma 2 of 3 finales kept a step answer, and the answer read matched the player's words to it,
    once closing the chapter on a non-answer)."""
    answers = [a for a in d.finale_answers if a.strip()]
    steps = [a for a in answers if _STEP_ANSWER.search(a)]
    if not steps or len(answers) - len(steps) < _ANSWERS:
        return []
    d.finale_answers = [a for a in answers if a not in steps]
    return [f"dropped staged answers that are steps: {'; '.join(steps)}"]


def _cut_after_act(d: DirectorTurn) -> list[str]:
    """TASK-013.4: a staged answer names the player's act and nothing after it; what others do in reply is the beats'
    job. A clause after the act (", and let him write it in the file", ": tell her the crew is going down to the
    core", ", and that …") is cut, with no call: on the 59 staged answers on record it would have sent half the
    stagings back for a retry, and the act before it stands on its own. An answer that would be left empty is
    kept."""
    cut = []
    answers = []
    for a in d.finale_answers:
        m = _AFTER_ACT.search(a)
        act = a[: m.start()].rstrip(" ,;:-") if m else a
        if m and _words(act):
            cut.append(a[m.start() :].strip(" ,;:"))
            answers.append(act)
        else:
            answers.append(a)
    d.finale_answers = answers
    return [f"cut what follows the act from staged answers: {'; '.join(cut)}"] if cut else []


# TASK-013 (EXP-063): the player's words, as the read quotes them, only agree to hear, talk or come in
_HEARING_OUT = re.compile(
    r"^(?:(?:yes|well|all right|alright|fine|very well|ok(?:ay)?)[,.!]?\s+)?"
    r"(?:i(?:'d| would| will|'ll)?\s+(?:be\s+(?:glad|happy|willing)\s+to\s+|like\s+to\s+)?|let(?:'s| me| us)\s+)"
    r"(?:hear|listen|talk|discuss|sit|come\s+in|go\s+in|step\s+in|meet)\b",
    re.IGNORECASE,
)
_REFUSING = re.compile(r"\bbut\b|\bno\b|\bnot\b|n't\b|\brefuse", re.IGNORECASE)


def fix_read(read: FinaleRead) -> list[str]:
    """A read of "decided" whose quoted words only agree to hear someone out, talk or come in is no answer: a step
    towards the decision is none (EXP-063, Katya ch. 2 t40 on Gemma: "I'd be glad to hear what you'd like to say"
    read as "Agree to stay with the colonel", a false answer that settled the climax, in 3 of 6 samples; EXP-032.R1:
    "I'll come in and listen"). Words that also refuse are left to the read. On the 88 reads recorded in EXP-028,
    EXP-031 and EXP-032 it changes none."""
    words = read.words.strip().strip("\"'“”" + chr(0x2018) + chr(0x2019)).strip()
    if (
        read.answer != FinaleAnswer.DECIDED
        or not _HEARING_OUT.search(words)
        or _REFUSING.search(words)
    ):
        return []
    read.answer, read.matches = FinaleAnswer.NONE, ""
    return [f"the read's decision is a step (“{words[:80]}”): read as none"]


def outcome_problems(game: GameState, res: ChapterOutcome) -> list[str]:
    """The outcome of a chapter whose question was settled does not say it was left open (EXP-032: Gemma wrote "The
    question was left open." though its prompt marked the settled turn and gave the player's refusal)."""
    if not game.climax_resolved_turn or not _LEFT_OPEN.search(res.outcome):
        return []
    read = game.finale_reads.get(game.climax_resolved_turn)
    said = (
        f" (the player: “{read.words.strip()}”)" if read is not None and read.words.strip() else ""
    )
    return [
        (
            f"the outcome says the question was left open, but it was settled on turn {game.climax_resolved_turn}"
            f"{said}: say how the player answered it"
        )
    ]


def fix_director(game: GameState, d: DirectorTurn) -> list[str]:
    """Drop directions and urgency for characters who are neither present nor entering, and milestone ids that are
    not open milestones."""
    fixed = fix_early_climax(game, d.milestone_updates) + _drop_step_answers(d) + _cut_after_act(d)
    fixed += cal.fix_updates(
        game, d.milestone_updates
    )  # TASK-034: nothing of a later day moves today
    if d.arc_revision_reason and d.new_milestones:
        fixed += cal.fix_plan(cal.active(game), game.calendar_day, d.new_milestones)
    open_ids = _open_milestones(game)
    bad = [
        c.milestone_id for c in d.candidates if c.milestone_id and c.milestone_id not in open_ids
    ]
    if bad:
        for c in d.candidates:
            if c.milestone_id not in open_ids:
                c.milestone_id = ""
        fixed.append(
            f"dropped milestone ids that are not open milestones: {', '.join(dict.fromkeys(bad))}"
        )
    unknown = [
        r.strip()
        for _, raws in _director_ids(d)
        for r in raws
        if r.strip() and resolve_one(game, r, allow_player=True) is None
    ]
    if unknown:  # left out by the stages that read them: said here, never dropped without a word (TASK-035.4)
        fixed.append(f"left out ids no character has: {', '.join(dict.fromkeys(unknown))}")
    here, directed, urgent = _absent(game, d)
    if not directed and not urgent:
        return fixed
    d.actor_directions = [
        a
        for a in d.actor_directions
        if resolve_one(game, a.character_id, allow_player=False) not in directed
    ]
    d.urgent_character_ids = [
        raw
        for raw in d.urgent_character_ids
        if (cid := resolve_one(game, raw, allow_player=False)) is None or cid in here
    ]
    dropped = ", ".join(name_of(game, c) for c in dict.fromkeys([*directed, *urgent]))
    return [*fixed, f"dropped directions for absent characters: {dropped}"]


def actor_problems(game: GameState, cid: str, p: ActorProposal) -> list[str]:
    """The actor makes the player the subject of its action or events: it is deciding what the player does."""
    player = game.player.name
    names = sorted({player, *player.split()}, key=len, reverse=True)  # the full name first
    parts = [re.escape(x) for x in names if len(x) >= MIN_NAME_PART]
    # "Mira's bag falls" is about the bag: a possessive (straight or typographic apostrophe) is not the subject
    subject = re.compile(
        rf"^(?:you|the player|{'|'.join(parts)})\b(?!['{_TYPOGRAPHIC_APOSTROPHE}]s)", re.IGNORECASE
    )
    problems = []
    for field, text in [("action", p.action), *(("proposed_events", e) for e in p.proposed_events)]:
        for clause in _CLAUSES.split(_QUOTED.sub("…", text or "")):
            if subject.match(clause.strip(" *-…")):
                problems.append(
                    f'{field} has the player act ("{clause.strip()[:80]}"): propose only what '
                    f"{name_of(game, cid)} does; what {player} does, says or feels is the player's to decide"
                )
                break
    return problems + restated_problems(game, cid, p)


# TASK-115.3: a speech that says again one of the character's own earlier lines, by EXP-124.F1's measure (8 words or
# more; this share of them in three-word runs of one earlier line, and this share of its content words in it). The
# mark and the rule (TASK-115.1, .2) moved the actor little on Haiku; the check sends such a speech back once.
RESTATED_MIN, RESTATED_RUN3, RESTATED_CONTENT = 8, 0.35, 0.6
_SUMMARY_SPEECH = re.compile(
    r"(?:^|\s)says: (.*?)(?:\s\*[^*]*\*)?$", re.DOTALL
)  # in an actor step's summary


def own_lines(game: GameState, cid: str) -> list[tuple[int, str]]:
    """What ``cid``'s actor said on earlier turns: the speech in its steps' summaries (``stages.actors``), which saves
    keep."""
    out = []
    for e in game.transcript:
        st = e.step
        if (
            e.turn < game.turn
            and st
            and st.name == f"actor:{cid}"
            and (m := _SUMMARY_SPEECH.search(st.summary))
        ):
            out.append((e.turn, m.group(1).strip()))
    return out


def restated_problems(game: GameState, cid: str, p: ActorProposal) -> list[str]:
    said = (p.speech_intent or "").strip()
    if len(W.words(said)) < RESTATED_MIN:
        return []
    for turn, line in reversed(own_lines(game, cid)):
        sh = W.shares(said, line)
        if sh.run3 >= RESTATED_RUN3 and sh.content >= RESTATED_CONTENT:
            return [
                (
                    f"speech_intent says again what {name_of(game, cid)} already said at T{turn} "
                    f'("{line[:160]}"): that stands, and those present heard it. Do not say it again: point to it '
                    "in a few words and say only what is new, or act on it; if you were asked for it again, answer "
                    "in one short line"
                )
            ]
    return []
