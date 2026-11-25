"""The card's layout (TASK-037.4): the places a card lays out, what each is part of and the ways between them, kept
word for word from the card; seeded into the registry when a game starts (``places.seed_layout``). Its rulings
(TASK-037.8) are the one part that is not the card's words: what it leaves open, settled once for every game.

Most cards state none: then the layout has no places and nothing is seeded (TASK-034.1's pattern)."""

from agentic_tavern.models import CardLayout, LayoutPlace, LayoutRuling, LayoutWay

from .card_calendar import _norm
from .entities import key

RULINGS = 4


def _names(layout: CardLayout) -> set[str]:
    return {key(p.name) for p in layout.places if p.name.strip()}


def layout_problems(layout: CardLayout, card_text: str) -> list[str]:
    """An extracted layout: every place named as the card writes it, its contents and note word for word, what it
    is part of and where its ways lead among the listed places."""
    text = _norm(card_text)
    names = _names(layout)
    problems = []
    for p in layout.places:
        if not p.name.strip() or _norm(p.name) not in text:
            problems.append(
                f"the place '{p.name[:60]}' is not named so in the card: give its name word for word"
            )
        for field in ("contents", "note"):
            value = getattr(p, field).strip()
            if value and _norm(value) not in text:
                problems.append(
                    f"the {field} of '{p.name[:40]}' is not word for word from the card: copy the card's own words "
                    f"('{value[:80]}'), or leave it empty"
                )
        if p.inside.strip() and key(p.inside) not in names:
            problems.append(
                f"'{p.name[:40]}' is inside '{p.inside[:40]}', which is not a listed place: list it too"
            )
        problems += [
            f"a way from '{p.name[:40]}' leads to '{w.to[:40]}', which is not a listed place"
            for w in p.ways
            if key(w.to) not in names
        ]
    if layout.opening_in.strip() and key(layout.opening_in) not in names:
        problems.append(f"opening_in names '{layout.opening_in[:40]}', which is not a listed place")
    if layout.rulings and not names:
        problems.append("rulings are given with no listed places: leave rulings empty")
    elif len(layout.rulings) > RULINGS:
        problems.append(
            f"{len(layout.rulings)} rulings: give at most {RULINGS}, the ones play will need"
        )
    for r in layout.rulings if names else []:
        if not r.ruling.strip():
            problems.append("a ruling is empty: give it as one short sentence, or leave it out")
        if not any(key(n) in names for n in r.places):
            problems.append(
                f"the ruling '{r.ruling[:60]}' names no listed place in places: name the places it is about"
            )
    return problems


def clean_layout(layout: CardLayout, card_text: str) -> CardLayout:
    """The extracted layout with what ``layout_problems`` still finds after the retry left out: a place not named
    in the card, contents or a note not word for word, a parent or a way to an unlisted place, a ruling about no
    listed place. A layout of one place lays out nothing and is none."""
    text = _norm(card_text)
    kept = [p for p in layout.places if p.name.strip() and _norm(p.name) in text]
    names = {key(p.name) for p in kept}
    places = [
        LayoutPlace(
            name=" ".join(p.name.split()),
            inside=p.inside
            if p.inside.strip() and key(p.inside) in names and key(p.inside) != key(p.name)
            else "",
            contents=p.contents if p.contents.strip() and _norm(p.contents) in text else "",
            note=p.note if p.note.strip() and _norm(p.note) in text else "",
            ways=[
                LayoutWay(to=w.to, how=w.how)
                for w in p.ways
                if key(w.to) in names and key(w.to) != key(p.name)
            ],
        )
        for p in kept
    ]
    if len(places) < 2:  # noqa: PLR2004 - a layout puts at least two places together
        return CardLayout()
    opening = layout.opening_in if key(layout.opening_in) in names else ""
    rulings = [
        LayoutRuling(
            ruling=" ".join(r.ruling.split()), places=[n for n in r.places if key(n) in names]
        )
        for r in layout.rulings
        if r.ruling.strip() and any(key(n) in names for n in r.places)
    ][:RULINGS]
    return CardLayout(places=places, opening_in=opening, rulings=rulings)
