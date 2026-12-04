"""The writer: turns the planner's beat sheet into prose, as plain text, with a roleplay-style chat prompt.

The writer model is expected to be a roleplay finetune: good at voice and atmosphere, weak at JSON and long
instructions. So everything here is plain text, short, and shaped like the chats such models were trained on:
the history is player messages and narrator messages, and the planner's decisions arrive as a narrator note
appended to the player's latest message.

Epistemic safety: the writer never sees secrets, goals, fears or inner thoughts — only how characters look and
sound, the public scene, the story so far and the beat sheet. It cannot leak what it was never told.
"""

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING

from agentic_tavern.cards import render_macros
from agentic_tavern.models import PLAYER_ID

from . import budget as B
from . import gauges as G
from . import prompts as P
from .enums import STORY_KINDS, EntryKind, ProseLength, Purpose
from .ids import is_adhoc, resolve_one

if TYPE_CHECKING:
    from .llm_schemas import BeatSheet
    from .state import GameState

WRITER_HISTORY_MIN = 3  # the writer always sees at least this many previous turns verbatim ...
WRITER_HISTORY_CHUNK = (
    4  # ... and the window's start only moves every CHUNK turns (stable prefix for the KV cache)
)
STORY_SO_FAR_TURNS = 8  # turn summaries shown just before the window
FIRST_MES_SAMPLE_CHARS = 1500
# The cap of a beat, the same for every length: the model never sees it, and the length it is asked for is
# LENGTH_HINT. The cap only stops a runaway, so it is set above the longest beats in the archives, thinking included
# (2,992 tokens: DeepSeek Flash with its default reasoning); a cut would lose the beat's end, where its hook is
# (TASK-049.1). It was 300/600/900 by length.
MAX_TOKENS = 4096
LENGTH_HINT = {
    ProseLength.SHORT: "one paragraph",
    ProseLength.MEDIUM: "two or three paragraphs",
    ProseLength.LONG: "four or five paragraphs",
}
AVOID_LIMIT = P.AVOID_LIMIT

# Prompt layout (design doc §12): a local writer server reuses its KV cache for the longest common prefix with the
# previous request, so everything is ordered from static to volatile:
#   system      static for the whole game: rules, style, world, player, every character's voice sheet, flavour sample
#   story so far  changes only when the history window moves (or a scene closes)
#   history     a window of whole turns whose start moves in chunks, not every turn
#   final note  everything volatile: the scene now, moods, phrases to avoid, the beat sheet


# --- prompt -------------------------------------------------------------------------------


def _character_sheet(game: GameState, cid: str) -> str:
    """How a character looks and sounds. Static: no mood, no goals, no secrets."""
    c = P.characters(game)[cid]
    parts = [f"## {c.name}"]
    if c.appearance:
        parts.append(f"Looks: {c.appearance}")
    if c.traits:
        parts.append(f"Manner: {', '.join(c.traits)}")
    if c.voice.speech_patterns or c.voice.vocabulary:
        parts.append(
            f"Speech: {'; '.join(c.voice.speech_patterns)}{' ' + c.voice.vocabulary if c.voice.vocabulary else ''}"
        )
    if c.voice.sample_lines:
        parts.append("Sounds like: " + " / ".join(c.voice.sample_lines[:3]))
    return "\n".join(parts)


def sheet_speakers(game: GameState, sheet: BeatSheet) -> list[str]:
    chars = P.characters(game)
    out = []
    for m in sheet.moments:
        cid = resolve_one(game, m.who, allow_player=False)
        if cid in chars and cid not in out:
            out.append(cid)
    return out


def _label(game: GameState, raw: str) -> str:
    """A moment's speaker outside the cast ("the archivist"); the player and the world have none."""
    label = (raw or "").strip()
    if label.lower() in (PLAYER_ID, game.player.name.lower(), "world", "environment", "narrator"):
        return ""
    return label


def sheeted(game: GameState) -> list[str]:
    """TASK-076: the characters whose sheets the writer's system prompt carries, as the director's full profiles
    (``prompts.director_profiles``): the card's, and of the people promoted in play those present or who acted since
    the scene began and the few who acted just before it. Fixed for a scene but for someone who enters or acts."""
    return [c.id for c in P.director_profiles(game)[0]]


def writer_system(game: GameState) -> str:
    """Static for a scene (so almost always a cache hit): a promoted person's sheet joins when they enter or act and
    leaves when a later scene starts without them (``sheeted``); each change misses the cache once. A speaker whose
    sheet is not here gets it in the narrator note (``_note``)."""
    player = game.player
    a = game.base.analysis
    # TASK-036: on a card with gauges the engine writes the status line, and the writer is told so
    style = "\n".join(
        [
            *(f"- {s}" for s in G.directives(game, a.style_directives if a else [])),
            *([rule] if (rule := G.writer_rule(game)) else []),
        ]
    )
    sheets = (
        "\n\n".join(_character_sheet(game, cid) for cid in sheeted(game)) or "(no other characters)"
    )
    world = ""
    if a:
        s = a.setting
        world = f"{s.name} — {s.genre}; {s.era}. {s.tone}\n{s.summary}"
    sample = G.strip(  # TASK-036: the opening's own status line is the engine's
        game, render_macros(game.card_first_mes, game.base.card_name, player.name)
    ).strip()
    if len(sample) > FIRST_MES_SAMPLE_CHARS:
        sample = sample[:FIRST_MES_SAMPLE_CHARS].rsplit(" ", 1)[0] + " …"
    looks = f", {player.appearance}" if player.appearance else ""
    voice = narration_voice(game)
    return f"""You are the narrator of an interactive story written together with {player.name}, the player. \
You write what {player.name} sees and hears, and what the other characters do and say.

How to write:
- {voice.rule(player.name)}
- Put every spoken word in "double quotes". Use *italics* for thoughts, emphasis and sounds.
- Concrete, sensory, in-the-moment. Let the characters' own voices carry the scene.
- Never write {player.name}'s words, actions, decisions, thoughts or feelings beyond what they wrote themselves. \
Stop when it is {player.name}'s turn.
- Follow the narrator note at the end of {player.name}'s message, but never mention or quote it.
{style}

# The world
{world}

# {player.name} (the player)
{player.pronouns}{looks}

# Characters
{sheets}

# Flavour sample (the story's original opening — match its feel, not its content; whatever person and tense it \
uses, you write in {voice.label})
{sample}""".replace("\n\n\n", "\n\n")


_PERSON = re.compile(r"\b(first|second|third)[- ]person\b", re.IGNORECASE)
_TENSE = re.compile(r"\b(past|present)[- ]tense\b", re.IGNORECASE)


@dataclass(frozen=True)
class NarrationVoice:
    """The prose's point of view and tense: second person, present tense unless the card's style directives ask for
    another (0.4.0-default-cards recommendation 1: Leo Marrin's first-person, past-tense narration was ignored)."""

    person: str = "second"
    tense: str = "present"

    @property
    def label(self) -> str:
        return f"the {self.person} person, {self.tense} tense"

    @property
    def second_person(self) -> bool:
        return self.person == "second"

    def rule(self, player: str) -> str:
        if self.second_person:
            return f'Second person, {self.tense} tense: "you" is {player}. Outside dialogue, never call {player} by name.'
        who = (
            "the narrating character the style directives name (never "
            f"{player}); a scene the narrator is not in is told in the third person"
            if self.person == "first"
            else "an outside narrator"
        )
        return (
            f"{self.person.capitalize()} person, {self.tense} tense, as the card's style directives below ask: the "
            f"narrator is {who}. {player} appears by name or pronoun, as the narrator sees them; the narrator note calls "
            f'{player} "you".'
        )


_NEGATED = re.compile(r"\b(?:never|not|no|avoid|don't|without)\b[^.;]*$", re.IGNORECASE)


def _asked(pattern: re.Pattern[str], directives: list[str]) -> str | None:
    """The first value ``pattern`` finds in a directive that asks for it ("never in the first person" does not)."""
    for d in directives:
        for m in pattern.finditer(d):
            if not _NEGATED.search(d[: m.start()]):
                return m.group(1).lower()
    return None


def narration_voice(game: GameState) -> NarrationVoice:
    """The card's point of view and tense, from the first style directive that asks for one (each on its own)."""
    a = game.base.analysis
    directives = list(a.style_directives) if a else []
    return NarrationVoice(
        _asked(_PERSON, directives) or "second", _asked(_TENSE, directives) or "present"
    )


_NARRATOR_PART = 4  # a shorter part of a name ("Leo") matches too much in a directive's text


def narrator(game: GameState) -> str:
    """The id of the card character who narrates in the first person: the one a first-person style directive names
    ("Write Leo Marrin's replies as his first-person, past-tense narration"), else ""."""
    a = game.base.analysis
    if a is None or narration_voice(game).person != "first":
        return ""
    for d in a.style_directives:
        if not (m := _PERSON.search(d)) or m.group(1).lower() != "first":
            continue
        low = d.lower()
        for c in game.base.characters:
            parts = [c.name, *(p for p in c.name.split() if len(p) >= _NARRATOR_PART)]
            if any(re.search(rf"(?<!\w){re.escape(p.lower())}(?!\w)", low) for p in parts):
                return c.id
    return ""


def voice_reminder(game: GameState) -> str:
    """For a card told in another voice than the second person: the beat sheet says "you", the prose must not
    (devel/docs/experiments/0.4.x-phase0-final-run.md: Leo's closing lines pasted the beat sheet's second-person,
    present-tense hook on 27 of 41 turns, and two passages followed Evelyn as "you")."""
    voice = narration_voice(game)
    if voice.second_person:
        return ""
    by = P.name_of(game, cid) if (cid := narrator(game)) else ""
    return (
        f'(This note is written to {game.player.name} as "you", in the present tense. The prose is told in '
        f"{voice.label}"
        + (f", by {by}" if by else "")
        + ": retell every line of this note in that voice, the "
        "closing moment too, and never paste a line of it.)"
    )


OOC_PATTERN = re.compile(
    r"\(\([^)]*(?:\)(?!\))[^)]*)*\)\)|\[\s*OOC\b[^\]]*\]|\bOOC:[^\n]*", re.IGNORECASE
)


# a word that cannot end a sentence: a remark right after it is part of the player's sentence ("Perhaps both of us
# could ((skip to the next morning)), after a proper sleep"), so its words stay (TASK-023)
_NEEDS_MORE = re.compile(
    r"\b(?:could|would|should|can|will|might|may|must|shall|to|let's|let us)\s*$", re.IGNORECASE
)
_CONNECTOR = r"(?:and|but|or|then|so)"
_TIDY = [
    (re.compile(r"[\"“]\s*[\"”]"), ""),  # quotes left empty
    (
        re.compile(rf"\s+{_CONNECTOR}\s*(?=[\"”]?\s*$)", re.IGNORECASE),
        "",
    ),  # "… bar? And" at the end
    (
        re.compile(rf"\s+{_CONNECTOR}\s+(?=[\"”](?:\s|$))", re.IGNORECASE),
        "",
    ),  # "… bar? And " before the quote
    (re.compile(r":\s*(?=[.!?]|$)"), ""),  # "If nothing shows: ."
    (re.compile(r":\s+(?=and\b)"), " "),  # "then whisper: and ease the door"
    (re.compile(r",(?:\s*,)+"), ","),  # "Then, , I wait."
    (re.compile(r",\s*(?=[.!?])"), ""),
    (re.compile(r"[ \t]+([,.;:!?])"), r"\1"),  # "could , after"
    (re.compile(r"([.!?,])[ \t]+([\"”])(?=\s|$)"), r"\1\2"),  # 'supper? "' closing a quote
    (re.compile(r"[ \t]{2,}"), " "),
]


def strip_ooc(text: str) -> str:
    """The player's input without out-of-character remarks: ((…)), [OOC …], OOC: … (the writer never sees them).

    What is left reads as a sentence the player could have written (TASK-023: a remark in mid-sentence left "both of
    us could , after a proper sleep", and the actor read the gap as a proposal to run away). A remark the sentence
    needs, after a word such as "could" or "to", keeps its words without the brackets; the rest go, and so do the
    empty quotes, hanging "and", doubled commas and stray spaces they leave."""
    out, last = [], 0
    for m in OOC_PATTERN.finditer(text):
        before = text[last : m.start()]
        out.append(before)
        inner = m.group(0)
        if inner.startswith("((") and _NEEDS_MORE.search("".join(out)):
            out.append(inner[2:-2].strip().rstrip(".!?"))
        last = m.end()
    out.append(text[last:])
    result = "".join(out)
    if result == text:
        return text.strip()
    for pattern, repl in _TIDY:
        result = pattern.sub(repl, result)
    return result.strip()


def window_start(before_turn: int) -> int:
    """First turn of the history window; moves only every WRITER_HISTORY_CHUNK turns."""
    return max(0, (before_turn - WRITER_HISTORY_MIN) // WRITER_HISTORY_CHUNK * WRITER_HISTORY_CHUNK)


def _story_so_far(game: GameState, start: int, cut: int = 0) -> str:
    """Summaries up to the window's start: only changes when the window moves or a scene closes. ``cut``: the
    oldest lines of the story before this scene left out to meet a budget."""
    if start <= 0 and not game.scene_summaries and not game.chapters:
        return ""
    turns = [
        f"[turn {t}] {s}"
        for t, s in sorted(game.turn_summaries.items())
        if start - STORY_SO_FAR_TURNS <= t < start
    ]
    history = P.history_section(game, head="")
    history.priority, history.keep, history.dropped = 1, 0, cut
    parts = ["# The story so far", history.render().removesuffix("\n\n")]
    if turns:
        parts.append("Most recently:\n" + "\n".join(turns))
    return "\n".join(parts)


def _note(sheet: BeatSheet, game: GameState, correction: str = "") -> str:
    lines = [f"Where we are: {P.public_scene(game, viewer=PLAYER_ID).replace(chr(10), '; ')}"]
    if reminder := voice_reminder(game):
        lines.insert(0, reminder)
    moods = []
    for cid in [
        c for c in game.scene.present_character_ids if c in P.characters(game)
    ] + sheet_speakers(game, sheet):
        rt = game.npc_state.get(cid)
        line = (
            f"{P.name_of(game, cid)}: {rt.mood or 'unremarkable mood'}; toward you: {rt.stance_toward_player or 'neutral'}"
            if rt
            else ""
        )
        if line and line not in moods:
            moods.append(line)
    if moods:
        lines.append("Right now — " + " | ".join(moods))
    chars = P.characters(game)
    newcomers = [
        f"{c.name} — {c.summary}"
        for cid in dict.fromkeys([*game.scene.present_character_ids, *sheet_speakers(game, sheet)])
        if (c := chars.get(cid)) and is_adhoc(c) and c.summary
    ]
    if newcomers:
        lines.append("Who they are — " + " | ".join(newcomers))
    # TASK-076: a promoted speaker whose sheet the system prompt does not carry (out of the scene lately)
    sheets = set(sheeted(game))
    voices = [
        _character_sheet(game, cid).replace("\n", "; ").removeprefix("## ")
        for cid in sheet_speakers(game, sheet)
        if cid not in sheets and not is_adhoc(chars[cid])
    ]
    if voices:
        lines.append("How they look and sound — " + " | ".join(voices))
    lines += G.writer_note(game)  # TASK-036: the conditions in force, and the readings
    if game.avoid_phrases:
        lines.append(
            "Do not reuse these recent phrases: "
            + "; ".join(f'"{x}"' for x in game.avoid_phrases[-AVOID_LIMIT:])
        )
    if sheet.outcome:
        lines.append(f"Outcome: {sheet.outcome}")
    if sheet.moments:
        lines.append("Then:")
        for m in sheet.moments:
            cid = resolve_one(game, m.who, allow_player=False)
            who = P.name_of(game, cid) if cid else _label(game, m.who)
            bits = [
                f"{who}{f' ({m.tone})' if m.tone else ''}:"
                if who
                else (f"({m.tone})" if m.tone else "")
            ]
            if m.does:
                bits.append(m.does)
            # constrained speech (another language, single words): the writer never learns its meaning
            if m.exact_words:
                bits.append(
                    f'— says exactly this, as it is; the narration never translates or explains it: "{m.exact_words}"'
                )
            elif m.says:
                bits.append(f"— says, in their own words: {m.says}")
            if m.key_phrase and m.key_phrase not in m.exact_words:
                bits.append(f'— must say exactly: "{m.key_phrase}"')
            lines.append("- " + " ".join(b for b in bits if b))
    if sheet.may_state:
        lines.append(
            "Facts this beat may reveal — through what is seen, said and done, never as a summary: "
            + "; ".join(sheet.may_state)
        )
    # the length and where to stop in one instruction (roadmap §4.3); a beat sheet may leave the hook out
    # a hook that says a moment again is not a second ending: the writer wrote both (EXP-054.F3, TASK-031.1)
    voice = narration_voice(game)
    if sheet.closing_hook and hook_restates(sheet):
        stop = (
            f"The beat ends on what the moments above already say ({sheet.closing_hook}): write it once, then stop. "
            "Do not say that line or act a second time, and add no closing image, scenery or still moment after it."
        )
    elif not sheet.closing_hook:
        stop = (
            f"Stop where it is {game.player.name}'s turn, on the last thing said or done: add no closing image, "
            "scenery or still moment of your own."
        )
    elif voice.second_person:
        stop = (
            "End on this, said once, then stop; show it, do not sum it up, and add no still image after it: "
            f"{sheet.closing_hook}"
        )
    else:
        stop = (
            f"End on this, said once, then stop; retell it in {voice.label}, in your own words, never copying this "
            f"line, and add no still image after it: {sheet.closing_hook}"
        )
    lines.append(f"Length: {LENGTH_HINT[sheet.length]}, then stop. {stop}")
    if correction:
        lines.append(f"Important: {correction}")
    return "[Narrator note — follow it, never mention it]\n" + "\n".join(lines)


HOOK_RESTATED = (
    0.5  # this share of the hook's words in one moment, and at least two: the hook says it again
)


def _hook_words(text: str) -> set[str]:
    """The motif counter's words (roadmap §4.3)."""
    return set(P.HOOK_WORD.findall(text.lower())) - P.HOOK_STOP


def hook_restates(sheet: BeatSheet) -> bool:
    """Whether the closing hook repeats one of the beat's moments (half its words or more, and at least two, in
    that moment's words).

    EXP-054: about half the hooks did, and the writer then wrote the line twice."""
    words = _hook_words(sheet.closing_hook)
    for m in sheet.moments:
        common = words & _hook_words(f"{m.does} {m.says} {m.key_phrase} {m.exact_words}")
        if len(common) >= max(2, HOOK_RESTATED * len(words)):
            return True
    return False


def _history(game: GameState, start: int, before_turn: int) -> list[dict]:
    """Whole turns ``start <= turn < before_turn`` as a user/assistant chat.

    The user side of each turn is the exact message the writer answered back then (player text + narrator note),
    so each request extends the previous one and the server's KV cache covers everything but the new note.
    """
    messages: list[dict] = []

    def add(role: str, text: str) -> None:
        if messages and messages[-1]["role"] == role:
            messages[-1] = {"role": role, "content": messages[-1]["content"] + "\n\n" + text}
        else:
            messages.append({"role": role, "content": text})

    pending = ""
    for e in game.transcript:
        if e.turn < start or e.turn >= before_turn or not e.text or e.kind not in STORY_KINDS:
            continue
        if e.kind == EntryKind.PLAYER:
            pending = strip_ooc(e.text)
        elif e.kind == EntryKind.PROSE:
            user = e.prompt or pending
            if user:
                add("user", user)
            add(
                "assistant", G.strip(game, e.text)
            )  # TASK-036: the engine's line is not the writer's
            pending = ""
        else:  # 0.1.0 saves: narration / dialogue entries
            if pending:
                add("user", pending)
                pending = ""
            add(
                "assistant",
                f'{P.name_of(game, e.speaker_id)}: "{e.text.strip(chr(34))}"'
                if e.kind == EntryKind.DIALOGUE
                else e.text,
            )
    if pending:  # that turn's prose failed
        add("user", pending)
    return messages


def writer_messages(
    game: GameState,
    player_text: str,
    sheet: BeatSheet,
    correction: str = "",
    purpose: Purpose = Purpose.TURN,
    budget: int = 0,
) -> list[dict]:
    """``budget``: the prompt's token budget (``[game] writer_prompt_tokens``; 0: none). Over it, the story before
    this scene gives way, oldest lines first, down to ``P.KEEP_HISTORY`` lines; the verbatim turns always stay."""
    messages = _messages(game, player_text, sheet, correction, purpose)
    if budget > 0:
        lines = len(P.turn_history_items(game))
        cut = 0
        while _tokens(messages) > budget and cut < lines - P.KEEP_HISTORY:
            cut += 1
            messages = _messages(game, player_text, sheet, correction, purpose, cut)
    return messages


def _tokens(messages: list[dict]) -> int:
    return sum(B.tokens(m["content"]) for m in messages)


def _messages(
    game: GameState,
    player_text: str,
    sheet: BeatSheet,
    correction: str,
    purpose: Purpose,
    cut: int = 0,
) -> list[dict]:
    before = game.turn if purpose == Purpose.TURN else game.turn + 1
    start = window_start(before)
    story = _story_so_far(game, start, cut)
    system = writer_system(game) + (f"\n\n{story}" if story else "")
    messages = _history(game, start, before)
    if messages and messages[0]["role"] == "assistant":  # strict chat templates want user first
        messages.insert(0, {"role": "user", "content": "[Begin the story.]"})
    opener = {
        Purpose.TURN: player_text or f"[{game.player.name} continues.]",
        Purpose.OPENING: "[Begin the story.]",
        Purpose.CHAPTER: "[Begin the next chapter.]",
        Purpose.EPILOGUE: "[Write the epilogue: the story ends here.]",
    }[purpose]
    final = f"{opener}\n\n{_note(sheet, game, correction)}"
    if messages and messages[-1]["role"] == "user":
        messages[-1] = {"role": "user", "content": messages[-1]["content"] + "\n\n" + final}
    else:
        messages.append({"role": "user", "content": final})
    return [{"role": "system", "content": system}, *messages]


def writer_stops(game: GameState) -> tuple[str, ...]:
    return (f"\n{game.player.name}:", "\n[Narrator note", f"\n**{game.player.name}:**")
