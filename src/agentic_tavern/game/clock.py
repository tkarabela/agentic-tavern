"""Reading the scene's time, which is free text ("Monday night, later", "9:40 p.m."): the day it names and its part
of the day. The adjudicator's time checks (``planner_checks``) and the card's calendar (``calendar``) read it."""

import re

WEEKDAY = re.compile(r"\b(mon|tues|wednes|thurs|fri|satur|sun)day\b", re.IGNORECASE)
NEXT_DAY = re.compile(
    r"\b(?:next|following)\s+(?:day|morning|afternoon|evening|night)\b|\btomorrow\b|\bovernight\b|\bwakes?\b",
    re.IGNORECASE,
)
# a part of the day, by its words; the first that matches names it ("pre-dawn" is dawn, "near midnight" night)
_DAY_PARTS = (
    ("dawn", re.compile(r"\b(?:dawn|daybreak|sunrise|first light)\b", re.IGNORECASE)),
    ("morning", re.compile(r"\bmorning\b", re.IGNORECASE)),
    ("noon", re.compile(r"\b(?:noon|midday)\b", re.IGNORECASE)),
    ("afternoon", re.compile(r"\bafternoon\b", re.IGNORECASE)),
    ("evening", re.compile(r"\b(?:evening|dusk|sunset|twilight|nightfall)\b", re.IGNORECASE)),
    ("night", re.compile(r"\b(?:night|midnight|small hours)\b", re.IGNORECASE)),
)
DAY_PARTS = tuple(part for part, _ in _DAY_PARTS)  # in the order of the day
_CLOCK_TIME = re.compile(r"\b(\d{1,2})(?::\d{2})?\s*([ap])\.?\s?m\b", re.IGNORECASE)
# hours of the day (24 h) at which each part begins; the last part runs on past midnight
_PART_STARTS = (
    (5, "dawn"),
    (7, "morning"),
    (12, "noon"),
    (13, "afternoon"),
    (17, "evening"),
    (21, "night"),
)
_NOON = 12


def day_part(text: str) -> str:
    """The part of the day a scene time names ("Monday night, later": night; "9:40 p.m.": night), else ""."""
    for part, words in _DAY_PARTS:
        if words.search(text):
            return part
    if m := _CLOCK_TIME.search(text):
        hour = int(m[1]) % _NOON + (_NOON if m[2].lower() == "p" else 0)
        return next((p for start, p in reversed(_PART_STARTS) if hour >= start), "night")
    return ""


def earlier_part(now: str, new: str) -> bool:
    """``new`` names a part of the day before the one ``now`` names (night, then morning): a day has turned between
    them. The small hours count as the night before."""
    part_now, part_new = day_part(now), day_part(new)
    return bool(part_now and part_new) and DAY_PARTS.index(part_new) < DAY_PARTS.index(part_now)
