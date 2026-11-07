"""The writer: turns the planner's beat sheet into prose, as plain text, with a roleplay-style chat prompt.

The writer model is expected to be a roleplay finetune: good at voice and atmosphere, weak at JSON and long
instructions. So everything here is plain text, short, and shaped like the chats such models were trained on:
the history is player messages and narrator messages, and the planner's decisions arrive as a narrator note
appended to the player's latest message.

Epistemic safety: the writer never sees secrets, goals, fears or inner thoughts — only how characters look and
sound, the public scene, the story so far and the beat sheet. It cannot leak what it was never told.
"""

import re
from typing import TYPE_CHECKING

from agentic_tavern.cards import render_macros
from agentic_tavern.models import PLAYER_ID

from . import prompts as P

if TYPE_CHECKING:
    from collections.abc import Iterable

    from .models import BeatSheet, GameState

WRITER_HISTORY_MIN = 3  # the writer always sees at least this many previous turns verbatim ...
WRITER_HISTORY_CHUNK = (
    4  # ... and the window's start only moves every CHUNK turns (stable prefix for the KV cache)
)
STORY_SO_FAR_TURNS = 8  # turn summaries shown just before the window
FIRST_MES_SAMPLE_CHARS = 1500
MAX_TOKENS = {"short": 300, "medium": 600, "long": 900}
LENGTH_HINT = {
    "short": "one paragraph",
    "medium": "two or three paragraphs",
    "long": "four or five paragraphs",
}
AVOID_LIMIT = 12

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
        cid = _resolve(game, m.who)
        if cid in chars and cid not in out:
            out.append(cid)
    return out


def _resolve(game: GameState, raw: str) -> str | None:
    key = (raw or "").strip().lower()
    for c in game.base.characters:
        if key and key in (
            c.id,
            c.name.lower(),
            c.name.lower().split()[0] if c.name.strip() else c.id,
        ):
            return c.id
    return None


def _label(game: GameState, raw: str) -> str:
    """A moment's speaker outside the cast ("the archivist"); the player and the world have none."""
    label = (raw or "").strip()
    if label.lower() in (PLAYER_ID, game.player.name.lower(), "world", "environment", "narrator"):
        return ""
    return label


def writer_system(game: GameState) -> str:
    """Static for the whole game, so it is always a cache hit."""
    player = game.player
    a = game.base.analysis
    style = "\n".join(f"- {s}" for s in (a.style_directives if a else []))
    sheets = (
        "\n\n".join(_character_sheet(game, c.id) for c in game.base.characters)
        or "(no other characters)"
    )
    world = ""
    if a:
        s = a.setting
        world = f"{s.name} — {s.genre}; {s.era}. {s.tone}\n{s.summary}"
    sample = render_macros(game.card_first_mes, game.base.card_name, player.name).strip()
    if len(sample) > FIRST_MES_SAMPLE_CHARS:
        sample = sample[:FIRST_MES_SAMPLE_CHARS].rsplit(" ", 1)[0] + " …"
    looks = f", {player.appearance}" if player.appearance else ""
    return f"""You are the narrator of an interactive story written together with {player.name}, the player. \
You write what {player.name} sees and hears, and what the other characters do and say.

How to write:
- Second person, present tense: "you" is {player.name}. Outside dialogue, never call {player.name} by name.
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
uses, you write in the second person, present tense)
{sample}""".replace("\n\n\n", "\n\n")


OOC_PATTERN = re.compile(
    r"\(\([^)]*(?:\)(?!\))[^)]*)*\)\)|\[\s*OOC\b[^\]]*\]|\bOOC:[^\n]*", re.IGNORECASE
)


def strip_ooc(text: str) -> str:
    """The player's input without out-of-character remarks: ((…)), [OOC …], OOC: … (the writer never sees them)."""
    return re.sub(r"[ \t]{2,}", " ", OOC_PATTERN.sub("", text)).strip()


def window_start(before_turn: int) -> int:
    """First turn of the history window; moves only every WRITER_HISTORY_CHUNK turns."""
    return max(0, (before_turn - WRITER_HISTORY_MIN) // WRITER_HISTORY_CHUNK * WRITER_HISTORY_CHUNK)


def _story_so_far(game: GameState, start: int) -> str:
    """Summaries up to the window's start: only changes when the window moves or a scene closes."""
    if start <= 0 and not game.scene_summaries and not game.chapters:
        return ""
    turns = [
        f"[turn {t}] {s}"
        for t, s in sorted(game.turn_summaries.items())
        if start - STORY_SO_FAR_TURNS <= t < start
    ]
    parts = ["# The story so far", P.scene_history(game)]
    if turns:
        parts.append("Most recently:\n" + "\n".join(turns))
    return "\n".join(parts)


def _note(sheet: BeatSheet, game: GameState, correction: str = "") -> str:
    lines = [f"Where we are: {P.public_scene(game, viewer=PLAYER_ID).replace(chr(10), '; ')}"]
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
            cid = _resolve(game, m.who)
            who = P.name_of(game, cid) if cid else _label(game, m.who)
            bits = [
                f"{who}{f' ({m.tone})' if m.tone else ''}:"
                if who
                else (f"({m.tone})" if m.tone else "")
            ]
            if m.does:
                bits.append(m.does)
            if m.says:
                bits.append(f"— says, in their own words: {m.says}")
            if m.key_phrase:
                bits.append(f'— must say exactly: "{m.key_phrase}"')
            lines.append("- " + " ".join(b for b in bits if b))
    if sheet.may_state:
        lines.append("You may state: " + "; ".join(sheet.may_state))
    if sheet.closing_hook:
        lines.append(
            f"Stop at this moment — show it, do not sum it up or restate it: {sheet.closing_hook}"
        )
    lines.append(f"Length: {LENGTH_HINT.get(sheet.length, LENGTH_HINT['medium'])}.")
    if correction:
        lines.append(f"Important: {correction}")
    return "[Narrator note — follow it, never mention it]\n" + "\n".join(lines)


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
        if e.turn < start or e.turn >= before_turn or not e.text or e.kind not in P.STORY_KINDS:
            continue
        if e.kind == "player":
            pending = strip_ooc(e.text)
        elif e.kind == "prose":
            user = e.prompt or pending
            if user:
                add("user", user)
            add("assistant", e.text)
            pending = ""
        else:  # 0.1.0 saves: narration / dialogue entries
            if pending:
                add("user", pending)
                pending = ""
            add(
                "assistant",
                f'{P.name_of(game, e.speaker_id)}: "{e.text.strip(chr(34))}"'
                if e.kind == "dialogue"
                else e.text,
            )
    if pending:  # that turn's prose failed
        add("user", pending)
    return messages


def writer_messages(
    game: GameState, player_text: str, sheet: BeatSheet, correction: str = "", purpose: str = "turn"
) -> list[dict]:
    before = game.turn if purpose == "turn" else game.turn + 1
    start = window_start(before)
    story = _story_so_far(game, start)
    system = writer_system(game) + (f"\n\n{story}" if story else "")
    messages = _history(game, start, before)
    if messages and messages[0]["role"] == "assistant":  # strict chat templates want user first
        messages.insert(0, {"role": "user", "content": "[Begin the story.]"})
    opener = {
        "turn": player_text or f"[{game.player.name} continues.]",
        "opening": "[Begin the story.]",
        "chapter": "[Begin the next chapter.]",
        "epilogue": "[Write the epilogue: the story ends here.]",
    }[purpose]
    final = f"{opener}\n\n{_note(sheet, game, correction)}"
    if messages and messages[-1]["role"] == "user":
        messages[-1] = {"role": "user", "content": messages[-1]["content"] + "\n\n" + final}
    else:
        messages.append({"role": "user", "content": final})
    return [{"role": "system", "content": system}, *messages]


def writer_stops(game: GameState) -> tuple[str, ...]:
    return (f"\n{game.player.name}:", "\n[Narrator note", f"\n**{game.player.name}:**")


# --- checks ----------------------------------------------------------------------------------

_STRONG_VERBS = (
    "say",
    "said",
    "reply",
    "replie",
    "answer",
    "tell",
    "told",
    "ask",
    "decide",
    "agree",
    "choose",
    "chose",
    "accept",
    "refuse",
    "realize",
    "nod",
    "smile",
    "grin",
    "laugh",
    "shrug",
    "sigh",
    "kiss",
    "promise",
)
_WEAK_VERBS = (
    "reach",
    "step",
    "grab",
    "walk",
    "turn",
    "lean",
    "take",
    "took",
    "hand",
    "give",
    "gave",
    "follow",
    "draw",
    "pull",
    "want",
    "feel",
    "felt",
)


def agency_violations(
    text: str, player_name: str, player_input: str, *, strong_only: bool = False
) -> list[str]:
    """Prose fragments where the player seems to act/speak/decide beyond what they typed."""
    verbs = "|".join(_STRONG_VERBS if strong_only else _STRONG_VERBS + _WEAK_VERBS)
    pattern = re.compile(
        rf"\b(you|{re.escape(player_name)})\s+(?:\w+ly\s+)?((?:{verbs})\w*)", re.IGNORECASE
    )
    text = _QUOTES.sub(
        '"…"', text
    )  # what NPCs *say* ("you took the job") is not narration acting for the player
    typed = player_input.lower()
    hits = []
    for m in pattern.finditer(text):
        verb = m.group(2).lower()
        if verb[:4] not in typed:
            hits.append(text[max(0, m.start() - 30) : m.end() + 30].strip())
    return hits


_QUOTES = re.compile(r'"[^"\n]{2,}"|“[^”]{2,}”')


def quote_issues(text: str, sheet: BeatSheet) -> list[str]:
    issues = []
    if text.count('"') % 2 or text.count("“") != text.count("”"):
        issues.append("unbalanced quotation marks")
    if any(m.says or m.key_phrase for m in sheet.moments) and not _QUOTES.search(text):
        issues.append("characters speak in the beat, but the prose has no quoted speech")
    return issues


THIRD_PERSON = "third person"
ECHO = "repeats the player's input"
ECHO_WORDS = 8  # a run this long copied from the player's input is pasted, not narrated


def _name_parts(name: str) -> list[str]:
    parts = [name.strip(), *name.split()]
    return list(dict.fromkeys(p for p in parts if len(p) >= MIN_NAME_PART))


def pov_issues(text: str, player_name: str) -> list[str]:
    """The narration names the player (outside quoted speech): it has slipped into the third person."""
    narration = _QUOTES.sub('"…"', text)
    for part in _name_parts(player_name):
        m = re.search(rf"(?<!\w){re.escape(part)}(?!\w)", narration)
        if m:
            context = narration[max(0, m.start() - 30) : m.end() + 30].strip()
            return [f"{THIRD_PERSON}: the narration calls {player_name} by name: “…{context}…”"]
    return []


def echoes_player(text: str, player_text: str) -> list[str]:
    """A long run of the player's own input copied into the prose (a rewrite artefact)."""
    runs = repeated_phrases(text, [player_text], n=ECHO_WORDS, limit=1) if player_text else []
    return [f"{ECHO}: “{runs[0]}”"] if runs else []


_APOSTROPHE = chr(0x2019)  # typographic apostrophe, normalised to '
_TOKEN = re.compile(r"[\w'-]+")
_SENTENCE = re.compile(r"(?<=[.!?…:;])\s+|\n+|[\"“”«»]")
_NOT_NAMES = {"i", "i'm", "i'll", "i've", "i'd", "ok"}


def proper_nouns(text: str, exclude: Iterable[str] = ()) -> list[str]:
    """Capitalised words that are not at the start of a sentence (likely names), minus the ``exclude`` names.

    A one-word name at a sentence start is missed; that is the price of not needing a dictionary.
    """
    text = text.replace(_APOSTROPHE, "'")
    names = " ".join(exclude).replace(_APOSTROPHE, "'")
    skip = _NOT_NAMES | {w.lower() for w in _TOKEN.findall(names)}
    found: list[str] = []
    for sentence in _SENTENCE.split(text):
        words = _TOKEN.findall(sentence)
        for w in words[1:]:
            if w[0].isupper() and w.lower() not in skip and w not in found:
                found.append(w)
    return found


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z']+", text.lower())


def repeated_phrases(text: str, previous: list[str], n: int = 5, limit: int = 6) -> list[str]:
    """n-word phrases in ``text`` that already appeared in earlier prose (merged into maximal runs)."""
    seen = set()
    for prev in previous:
        w = _words(prev)
        seen.update(tuple(w[i : i + n]) for i in range(len(w) - n + 1))
    words = _words(text)
    runs, start = [], None
    for i in range(len(words) - n + 1):
        hit = tuple(words[i : i + n]) in seen
        if hit and start is None:
            start = i
        if not hit and start is not None:
            runs.append(" ".join(words[start : i - 1 + n]))
            start = None
    if start is not None:
        runs.append(" ".join(words[start:]))
    return runs[:limit]


MIN_NAME_PART = 3  # shorter name fragments ("al", "de") match too much


_NAME_PART = re.compile(r"[^\s()\"“”]+")


def _mentioned(name: str, text: str) -> bool:
    """Any part of the name (first, last, a nickname in parentheses or quotes) appears as a word in the prose.

    A part is split off only at spaces, parentheses and quotes, so "D.Va" counts as a whole; the letter runs inside
    a part also count on their own ("Jean-Luc" is mentioned by "Jean").
    """
    low = text.lower()
    words = set(_words(low))
    for raw in _NAME_PART.findall(name.lower()):
        part = raw.strip(".,;:!?'")
        if sum(ch.isalnum() for ch in part) >= MIN_NAME_PART and re.search(
            rf"(?<!\w){re.escape(part)}(?!\w)", low
        ):
            return True
        if any(len(t) >= MIN_NAME_PART and t in words for t in re.findall(r"[a-z']+", part)):
            return True
    return False


def missing_speakers(game: GameState, text: str, sheet: BeatSheet) -> list[str]:
    return [
        P.name_of(game, cid)
        for cid in sheet_speakers(game, sheet)
        if not _mentioned(P.name_of(game, cid), text)
    ]


def prose_speakers(game: GameState, text: str, sheet: BeatSheet) -> list[str]:
    named = [c.id for c in game.base.characters if _mentioned(c.name, text)]
    planned = sheet_speakers(game, sheet)
    return [c for c in planned if c in named] + [
        c for c in named if c not in planned and c in game.scene.present_character_ids
    ]
