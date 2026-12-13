"""How much of one text is another's wording, with no model (TASK-115.3; the count of ``harness/speech_share.py`` in
the development repository, which measured the repeats).

``shares(later, earlier)``: the later text's words inside a run of three or more words that the earlier text has word
for word, with persons levelled (I, he, she, you, my, his ... count as one word; so do the forms of be, have, do, will
and can, and a plural -s), so that a reported line ("says that he keeps things") and the line spoken ("I keep things")
match; and the share of its words other than function words that are anywhere in the earlier text.
"""

import re
from dataclasses import dataclass

_PERSONS = (
    "i he she you we they me him her us them my his your our their mine yours hers ours theirs "
    "myself himself herself yourself"
)
_LEVEL = (
    dict.fromkeys(_PERSONS.split(), "P")
    | dict.fromkeys(("am", "is", "are", "was", "were", "be", "been"), "BE")
    | dict.fromkeys(("have", "has", "had"), "HAVE")
    | dict.fromkeys(("do", "does", "did"), "DO")
    | dict.fromkeys(("will", "would", "ll", "won"), "WILL")
    | dict.fromkeys(("can", "could"), "CAN")
)
_FUNCTION_WORDS = (
    "a an the and or but if then so that this these those there here it its of to in on at by for from with without "
    "as not no nor n t s d m re ve than too very just only now when what which who whom how why where all any some "
    "one out up down off over into about after before again once more most such own same also yet still even ever "
    "never always say says said tell tells told"
)
_FUNCTION = set(_FUNCTION_WORDS.split()) | set(_LEVEL)
_WORD = re.compile(r"[a-z\u0430-\u044f\u04510-9]+")  # Latin and Cyrillic letters, digits
_APOSTROPHE = "\u2019"
_GRAM = 3
_PLURAL_MIN = 4  # a word this long ending in -s (not -ss) counts as its singular


def words(text: str) -> list[str]:
    return _WORD.findall((text or "").lower().replace(_APOSTROPHE, "'"))


def _level(w: str) -> str:
    if w in _LEVEL:
        return _LEVEL[w]
    return w[:-1] if len(w) >= _PLURAL_MIN and w.endswith("s") and not w.endswith("ss") else w


@dataclass(frozen=True)
class Shares:
    words: int
    run3: float  # the later text's words in three-word runs of the earlier one
    content: float  # its content words found in the earlier one


def shares(later: str, earlier: str) -> Shares:
    ew = [_level(w) for w in words(earlier)]
    grams = {tuple(ew[i : i + _GRAM]) for i in range(len(ew) - _GRAM + 1)}
    vocab = set(ew)
    lw = words(later)
    lv = [_level(w) for w in lw]
    hit = [False] * len(lv)
    for i in range(len(lv) - _GRAM + 1):
        if tuple(lv[i : i + _GRAM]) in grams:
            hit[i : i + _GRAM] = [True] * _GRAM
    content = [w for w in lw if w not in _FUNCTION]
    return Shares(
        len(lw),
        sum(hit) / len(lw) if lw else 0.0,
        sum(_level(w) in vocab for w in content) / len(content) if content else 0.0,
    )
