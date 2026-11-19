"""Deterministic checks of the writer's prose: does it act for the player, keep quotes balanced, stay in the second
person, paste the player's input, repeat earlier phrasing, name the planned speakers? Plus ``proper_nouns``, the
names in a text (also used on the player's speech). The continuity review and Validate report what these find."""

import re
from typing import TYPE_CHECKING

from .ids import cast, resolve_one
from .prompts import name_of
from .writer import sheet_speakers

if TYPE_CHECKING:
    from collections.abc import Iterable

    from .llm_schemas import BeatSheet
    from .state import GameState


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
    if any(m.says or m.key_phrase or m.exact_words for m in sheet.moments) and not _QUOTES.search(
        text
    ):
        issues.append("characters speak in the beat, but the prose has no quoted speech")
    return issues


EXACT_WORDS = "exact words missing"
_WORD = re.compile(r"\w+")


def _word_run(text: str) -> str:
    return " " + " ".join(_WORD.findall(text.lower())) + " "


def exact_words_issues(game: GameState, text: str, sheet: BeatSheet) -> list[str]:
    """A character with constrained speech (``exact_words``) does not say their exact words in the prose.

    Words are compared, not characters, so punctuation and line breaks inside the quote do not matter."""
    prose = _word_run(text)
    return [
        f"{EXACT_WORDS}: {name_of(game, resolve_one(game, m.who, allow_player=False) or m.who) if m.who else 'the speaker'} must say exactly "
        f"“{m.exact_words}”, as it is, and the narration must not translate or explain it"
        for m in sheet.moments
        if m.exact_words.strip() and _word_run(m.exact_words) not in prose
    ]


THIRD_PERSON = "third person"
ECHO = "repeats the player's input"
ECHO_WORDS = 8  # a run this long copied from the player's input is pasted, not narrated


def _name_parts(name: str) -> list[str]:
    parts = [name.strip(), *name.split()]
    return list(dict.fromkeys(p for p in parts if len(p) >= MIN_NAME_PART))


def names_player(text: str, player_name: str) -> str:
    """Where ``text`` calls the player by name outside quoted speech (the name with some context), else ""."""
    narration = _QUOTES.sub('"…"', text)
    for part in _name_parts(player_name):
        m = re.search(rf"(?<!\w){re.escape(part)}(?!\w)", narration)
        if m:
            return narration[max(0, m.start() - 30) : m.end() + 30].strip()
    return ""


def pov_issues(text: str, player_name: str) -> list[str]:
    """The narration names the player (outside quoted speech): it has slipped into the third person."""
    if context := names_player(text, player_name):
        return [f"{THIRD_PERSON}: the narration calls {player_name} by name: “…{context}…”"]
    return []


HOOK_COPIED = "closing line copied"
NARRATOR_NAMED = "narrator named"
NO_NARRATOR = "no narrator"
HOOK_WORDS = 5  # a run of the beat sheet's closing hook this long ...
HOOK_SHARE = 0.8  # ... that is this share of the hook's words is a copy, not a retelling
_YOU = re.compile(r"(?<![\w'])(?:you|your|yours|yourself)(?![\w'])", re.IGNORECASE)
_I = re.compile(r"(?<![\w'])(?:I|I'm|I'd|I'll|I've|me|my|mine|myself)(?![\w'])")
# a verb in the past tense: a regular one, or a common irregular one (a closing line without any is not in it)
_PAST = re.compile(
    r"\b(?:\w{2,}ed|was|were|had|did|stood|sat|lay|laid|took|gave|made|came|went|said|held|kept|left|felt|saw|knew|"
    r"thought|brought|found|told|got|ran|set|put|let|shut|hung|struck|rose|fell|drew|grew|threw|wore|broke|spoke|"
    r"woke|caught|fought|bought|led|meant|sent|spent|built|lit|slid|hid|shook|swung|stuck|rang|sank|began|became|"
    r"stole|tore|bent|dug|spun|split|cut|hit|burst|cast|crept|swept|slept|wept|knelt|leapt|dealt|heard|paid|sold|"
    r"stayed|ate|drank|chose|froze|blew|flew|wrote|rode|drove|smelled|smelt)\b",
    re.IGNORECASE,
)


def voice_issues(
    text: str,
    hook: str = "",
    narrator_name: str = "",
    *,
    first_person: bool = False,
    past_tense: bool = False,
    narrator_present: bool = False,
) -> list[str]:
    """A card told in another voice than the second person (``writer.narration_voice``): where the prose slips out of
    it (devel/docs/experiments/0.4.x-phase0-final-run.md: Leo Marrin's closing lines pasted from the beat sheet in the
    second person or present tense, Marrin named in the third person, and passages told to "you" with Marrin gone).

    - past tense: the beat sheet's closing hook copied into the prose with no verb in the past tense (a hook already
      in the story's voice may stand as it is);
    - first person: the narrator named outside quoted speech while they are in the scene (they are "I");
    - first person: narration that calls the player "you" with no first-person narrator in it at all.

    A narrator who says "I … you" to the player is a voice of its own, and not flagged."""
    narration = _QUOTES.sub('"…"', text)
    problems: list[str] = []
    runs = repeated_phrases(text, [hook], n=HOOK_WORDS) if hook and past_tense else []
    copied = max(runs, key=lambda r: len(r.split()), default="")
    if (
        copied
        and len(copied.split()) >= HOOK_SHARE * len(_words(hook))
        and not _PAST.search(_sentence_of(text, copied))
    ):
        problems.append(
            f"{HOOK_COPIED}: the passage ends on the narrator note's closing line as it stands, out of the past "
            f"tense: “…{copied}…”"
        )
    if not first_person:
        return problems
    if _YOU.search(narration) and not _I.search(narration):
        problems.append(
            f"{NO_NARRATOR}: the passage follows the player as “you”, and the narrator is gone"
        )
    if narrator_name and narrator_present:
        for part in _name_parts(narrator_name):
            m = re.search(rf"(?<!\w){re.escape(part)}(?!\w)", narration)
            if m:
                context = narration[max(0, m.start() - 30) : m.end() + 30].strip()
                problems.append(
                    f"{NARRATOR_NAMED}: the narration names {narrator_name} in the third person: “…{context}…”"
                )
                break
    return problems


_SENTENCE_END = re.compile(r"[.!?…\n]")


def _sentence_of(text: str, run: str) -> str:
    """The sentence of ``text`` that holds ``run`` (lower-case words, as ``repeated_phrases`` gives them), else the
    run itself. The verb that puts a copied hook in the past tense often comes before the copied words: "I took a
    slow sip of the coffee, waiting…" (0.4.x-phase0-final-run.md, Leo g31c: four needless rewrites)."""
    found = re.search(r"[^a-z']+".join(map(re.escape, run.split())), text.lower())
    if not found:
        return run
    ends = [m.end() for m in _SENTENCE_END.finditer(text, 0, found.start())]
    after = _SENTENCE_END.search(text, found.end())
    return text[ends[-1] if ends else 0 : after.end() if after else len(text)]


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
        name_of(game, cid)
        for cid in sheet_speakers(game, sheet)
        if not _mentioned(name_of(game, cid), text)
    ]


def prose_speakers(game: GameState, text: str, sheet: BeatSheet) -> list[str]:
    named = [c.id for c in cast(game) if _mentioned(c.name, text)]
    planned = sheet_speakers(game, sheet)
    return [c for c in planned if c in named] + [
        c for c in named if c not in planned and c in game.scene.present_character_ids
    ]
