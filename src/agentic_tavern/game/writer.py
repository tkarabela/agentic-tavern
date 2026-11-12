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
from .enums import STORY_KINDS, EntryKind, ProseLength, Purpose
from .ids import cast, is_adhoc, resolve_one

if TYPE_CHECKING:
    from .llm_schemas import BeatSheet
    from .state import GameState

WRITER_HISTORY_MIN = 3  # the writer always sees at least this many previous turns verbatim ...
WRITER_HISTORY_CHUNK = (
    4  # ... and the window's start only moves every CHUNK turns (stable prefix for the KV cache)
)
STORY_SO_FAR_TURNS = 8  # turn summaries shown just before the window
FIRST_MES_SAMPLE_CHARS = 1500
MAX_TOKENS = {ProseLength.SHORT: 300, ProseLength.MEDIUM: 600, ProseLength.LONG: 900}
LENGTH_HINT = {
    ProseLength.SHORT: "one paragraph",
    ProseLength.MEDIUM: "two or three paragraphs",
    ProseLength.LONG: "four or five paragraphs",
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


def writer_system(game: GameState) -> str:
    """Static for the whole game, so it is always a cache hit."""
    player = game.player
    a = game.base.analysis
    style = "\n".join(f"- {s}" for s in (a.style_directives if a else []))
    # people introduced in play join once promoted to actors (rarely: the cache misses once each time)
    sheets = (
        "\n\n".join(_character_sheet(game, c.id) for c in cast(game) if not is_adhoc(c))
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
    chars = P.characters(game)
    newcomers = [
        f"{c.name} — {c.summary}"
        for cid in dict.fromkeys([*game.scene.present_character_ids, *sheet_speakers(game, sheet)])
        if (c := chars.get(cid)) and is_adhoc(c) and c.summary
    ]
    if newcomers:
        lines.append("Who they are — " + " | ".join(newcomers))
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
    if sheet.closing_hook:
        lines.append(
            f"Stop at this moment — show it, do not sum it up or restate it: {sheet.closing_hook}"
        )
    lines.append(f"Length: {LENGTH_HINT[sheet.length]}.")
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
        if e.turn < start or e.turn >= before_turn or not e.text or e.kind not in STORY_KINDS:
            continue
        if e.kind == EntryKind.PLAYER:
            pending = strip_ooc(e.text)
        elif e.kind == EntryKind.PROSE:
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
) -> list[dict]:
    before = game.turn if purpose == Purpose.TURN else game.turn + 1
    start = window_start(before)
    story = _story_so_far(game, start)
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
