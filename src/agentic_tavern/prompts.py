"""Prompt builders for each ingestion stage.

Stages 2-3 are player-independent (cacheable): ``{{user}}`` is kept as a literal placeholder
for the player character. Stages 4-5 receive the concrete player profile.
"""

import json
from typing import TYPE_CHECKING

from .cards import NormalizedCard, render_macros
from .game.card_calendar import plan_section
from .models import PLAYER_ID, CardAnalysis, CharacterRecord, PlayerIntegration, PlayerProfile
from .util import USER_PLACEHOLDER

if TYPE_CHECKING:
    from pydantic import BaseModel

PROMPT_VERSION = "v1"  # bump to invalidate cached player-independent stages

_CARD_FIELDS = (
    ("description", "DESCRIPTION"),
    ("personality", "PERSONALITY"),
    ("scenario", "SCENARIO"),
    ("system_prompt", "CARD SYSTEM PROMPT"),
    ("post_history_instructions", "POST-HISTORY INSTRUCTIONS"),
    ("creator_notes", "CREATOR NOTES"),
    ("depth_prompt", "DEPTH PROMPT"),
    ("first_mes", "FIRST MESSAGE"),
    ("mes_example", "EXAMPLE DIALOGUE"),
)


def card_text(card: NormalizedCard) -> str:
    def r(text: str) -> str:
        return render_macros(text, card.name, USER_PLACEHOLDER)

    parts = [f"=== CARD: {card.name} ===", f"TAGS: {', '.join(card.tags) or '(none)'}"]
    for field, title in _CARD_FIELDS:
        value = getattr(card, field)
        if value:
            parts.append(f"--- {title} ---\n{r(value)}")
    for i, greeting in enumerate(card.alternate_greetings, 1):
        parts.append(f"--- ALTERNATE GREETING {i} ---\n{r(greeting)}")
    parts.extend(
        f"--- LORE: {entry.name or ', '.join(entry.keys)} ---\n{r(entry.content)}"
        for entry in card.character_book
        if entry.enabled
    )
    return "\n\n".join(parts)


def _dump(model: BaseModel | list[BaseModel]) -> str:
    if isinstance(model, list):
        return json.dumps([m.model_dump() for m in model], ensure_ascii=False, indent=1)
    return model.model_dump_json(indent=1)


_PLACEHOLDER_NOTE = (
    "In the card, {{user}} denotes the player character, who is NOT part of the card's cast. "
    "Keep '{{user}}' verbatim wherever you need to refer to the player."
)

# --- stage 2 -----------------------------------------------------------------

ANALYZE_SYSTEM = f"""You are the Archivist of an interactive-fiction engine. You ingest a roleplay character card \
(SillyTavern format) and extract a neutral, structured understanding of it. You do not write fiction.

Rules:
- Separate fiction (world, characters, events) from out-of-character instructions (writing style, formatting, \
"never break character", reply-length rules); the latter go to style_directives only.
- A card may describe one character, several characters (a group card), or a narrator/world. Classify it.
- List every named character in the cast. Characters the card is designed to portray are 'primary'.
- List the places, particular things and factions (groups, houses, guilds, crews) the card names in places, things \
and factions, each under the name the card uses, word for word; leave out what the card does not name.
- Stick to what the card establishes; do not invent canon. Use well-known franchise canon only to clarify, briefly.
- {_PLACEHOLDER_NOTE}"""


def analyze_user(card: NormalizedCard) -> str:
    return f"Analyze this character card.\n\n{card_text(card)}"


# --- stage 3 -----------------------------------------------------------------

CHARACTER_SYSTEM = f"""You are the Casting agent of an interactive-fiction engine. You build the PRIVATE record for \
exactly one character, from that character's own perspective, so an actor model can later portray them faithfully \
and without knowing things they shouldn't.

Rules:
- Only describe the target character. Other characters appear only in relationships.
- Knowledge is epistemic: list what THIS character knows; put important blind spots in knowledge_limits.
- Mark facts stated by the card as provenance 'card'; your reasonable extrapolations as 'inferred'.
- Voice sample lines should be quoted or closely adapted from the card's example dialogue / first message.
- Do not describe the relationship with {{{{user}}}} here; that is handled later.
- {_PLACEHOLDER_NOTE}"""


def character_user(card: NormalizedCard, analysis: CardAnalysis, target: str) -> str:
    cast = "\n".join(f"- {c.name} ({c.role}): {c.summary}" for c in analysis.cast)
    return (
        f"TARGET CHARACTER: {target}\n\nCAST OVERVIEW:\n{cast}\n\nSETTING:\n{_dump(analysis.setting)}\n\n"
        f"SOURCE CARD:\n{card_text(card)}"
    )


# --- stage 4 -----------------------------------------------------------------

PLAYER_SYSTEM = """You are the Integration agent of an interactive-fiction engine. You fit the player's character \
into a story world defined by a character card, and decide what each NPC initially knows and feels about them.

Rules:
- Respect the world's rules: translate anachronistic or out-of-setting player details into setting-appropriate \
equivalents and note it in friction_points.
- If the card implies a role for {{user}} (e.g. a sibling, a stranger being followed), honour it unless it \
contradicts the player profile; explain any reconciliation in friction_points.
- NPC beliefs must be epistemically plausible: a stranger knows only what they can observe.
- Never decide the player's actions, feelings, or choices. Hooks are situations and opportunities, not decisions.
- Never invent the player's possessions, injuries or past beyond the player profile and what the card states \
about {{user}}; only the player establishes those.
- Produce exactly one npc_views entry per listed character, using their ids."""


def _opening_label(greeting: int) -> str:
    return f"ALTERNATE OPENING {greeting}" if greeting else "FIRST MESSAGE"


def player_profile_text(player: PlayerProfile) -> str:
    fields = player.model_dump()
    return "\n".join(f"{k}: {v}" for k, v in fields.items() if v)


def player_user(
    card: NormalizedCard,
    analysis: CardAnalysis,
    characters: list[CharacterRecord],
    player: PlayerProfile,
    greeting: int = 0,
) -> str:
    chars = "\n".join(
        f"- id={c.id} | {c.name} ({c.role}): {c.summary} Goals now: {'; '.join(c.goals.immediate)}"
        for c in characters
    )
    return (
        f"PLAYER PROFILE ({{{{user}}}} in the card refers to this person):\n{player_profile_text(player)}\n\n"
        f"CARD ANALYSIS:\n{_dump(analysis)}\n\nCHARACTERS:\n{chars}\n\n"
        f"CARD {_opening_label(greeting)} (opening situation):\n"
        f"{render_macros(card.greeting(greeting), card.name, player.name)}"
    )


# --- stage 5 -----------------------------------------------------------------

# TASK-020: how the planners weigh milestones; also the arc planner's (game/prompts.py). Checked on four arcs
# (EXP-040, rung 2): a looser first wording marked 13 of 16 milestones main; this one marks one or two before each
# climax and agrees with a ranking made by hand against the card on each fork's milestone in 12 of 12 samples.
MILESTONE_WEIGHT_RULE = (
    "Weigh each milestone against the card. Mark main only what the story the card tells cannot do without: its "
    "premise coming to a head, or its central relationship turning. Most chapters have one main milestone before "
    "the climax, two at most; every other milestone is minor, however well it fits the story, and so is anything "
    "invented beyond the card. The climax is always main. A minor milestone may wait or lapse, and the chapter does "
    "not need it."
)

DIRECTOR_SYSTEM = f"""You are the Director of an interactive-fiction engine. You do not write prose. You design the \
hidden story structure for a roleplay that the player has not started yet: active threads, the opening scene \
snapshot, a flexible arc, and the seed event log.

Principles:
- The arc is a set of possibilities, not a railroad. Milestones have preconditions and observable completion \
conditions, and must never require a specific player decision.
- {MILESTONE_WEIGHT_RULE}
- The arc covers the first chapter, about 20 turns of play. Plan 4 milestones (at most 5), each a step the story can \
reach in a few turns, not a whole investigation; the last is the chapter's climax, which its finale stages. \
The climax is a confrontation, demand or decision that can come to the player wherever they are in the chapter's \
present (someone arrives, a deadline falls due, a secret comes out), never an appointment at a later date or in \
another place, and never a place to reach or a truth to uncover. Its completion condition is that the player \
character answers the chapter's central question, whichever way, by something they can do, give, say or refuse \
with the means they have in this story (one who cannot speak or be seen answers by an act); whatever the answer \
needs known is known by someone who can be there. The possible endings are its answers.
- Every surprise must alter an existing thread or NPC plan, be plausible from established facts (state the cause \
and how to foreshadow it), carry a cost, leave an observable consequence, and offer the player a meaningful choice. \
Reject pure novelty.
- Drive the story from the NPCs' own goals, secrets and fears.
- The opening scene should follow the card's opening (given last), adapted to the player integration. An \
alternate opening may start somewhere other than the card analysis and canon facts describe: for the opening scene \
and the seed events, it takes precedence.
- Seed events record what already happened (backstory) and what starts the story (opening), with witnesses \
(who knows it first-hand).
- Use character ids exactly as given; use '{PLAYER_ID}' for the player. Thread ids like t1, milestones m1, surprises s1, events e1.
- Respect the player's tone preferences and content boundaries."""


def director_user(
    card: NormalizedCard,
    analysis: CardAnalysis,
    characters: list[CharacterRecord],
    integration: PlayerIntegration,
    player: PlayerProfile,
    greeting: int = 0,
) -> str:
    char_view = [
        c.model_dump(
            include={
                "id",
                "name",
                "role",
                "summary",
                "traits",
                "backstory",
                "goals",
                "fears",
                "secrets",
                "relationships",
                "stance_toward_player",
                "history_with_player",
            }
        )
        for c in characters
    ]
    return (
        f"PLAYER (id='{PLAYER_ID}'):\n{player_profile_text(player)}\n\n"
        f"PLAYER INTEGRATION:\n{_dump(integration)}\n\n"
        f"WORLD:\n{_dump(analysis.setting)}\n\nCANON FACTS:\n"
        + "\n".join(f"- {f}" for f in analysis.canon_facts)
        + f"\n\nCONTENT NOTES: {'; '.join(analysis.content_notes) or '(none)'}\n\n"
        f"CHARACTERS:\n{json.dumps(char_view, ensure_ascii=False, indent=1)}\n\n"
        + (f"{calendar}\n\n" if (calendar := _plan_calendar(analysis)) else "")  # TASK-034
        + f"CARD OPENING ({_opening_label(greeting).lower()}):\n"
        f"{render_macros(card.greeting(greeting), card.name, player.name)}"
    )


def _plan_calendar(analysis: CardAnalysis) -> str:
    """TASK-034: the card's calendar for the first chapter's arc ("" when the card states none)."""
    text = plan_section(analysis.calendar, 0)
    if not text:
        return ""
    return (
        f"{text}\nThe story opens on the calendar's first day unless the card's opening is set on another day; the "
        "opening scene's time names its day."
    )


# --- TASK-034: the card's calendar -----------------------------------------------------------------------------------

CALENDAR_SYSTEM = f"""You read a character card for an interactive-fiction engine and extract its calendar, if it \
states one. A calendar is the card setting out its story day by day: an ordered list of days, each with its own \
events to be played on that day ("Monday: … Tuesday: …", "Day 1: … Day 2: …"). Most cards have none: a backstory \
with dates, a single date, a deadline, a countdown, a daily routine or opening hours is not a calendar. When the card \
states none, answer with empty lists.

When it states one:
- days: every day, in the card's order, with its name as the card writes it, and its events: the card's own \
sentences, copied word for word, split where the card moves from one happening to the next. A conditional event \
("If {{{{user}}}} has been honest …") stays whole with its condition. Leave nothing of a day's text out and add \
nothing; never summarise or reword.
- part: the part of the day an event falls in when the card says so ("That night he visits …": night), else empty.
- parts: the parts every day has, when the card names them.
- rules: the card's sentences that say how its calendar is played ("Never skip a day …"), word for word.
{_PLACEHOLDER_NOTE}"""


def calendar_user(card: NormalizedCard) -> str:
    return card_text(card)


LAYOUT_SYSTEM = f"""You read a character card for an interactive-fiction engine and extract its layout, if it \
states one. A layout is the card setting out places and where they are: the decks of a ship and what is on each, \
the floors and rooms of a house, a list of a town's places each with what is there (a diner, a speakeasy behind a \
florist's, City Hall), streets and addresses. Most cards have none: a card that names a place or two in passing \
states no layout. When it states none, answer with empty lists.

When it states one:
- places: every place it lays out, in the card's order, each under the name the card uses, word for word; also any \
other place the card describes with what is there or where it is (a character's office on a named street), and the \
place the opening scene is in when the card names it (an opening's status line counts). A place the card puts inside \
another (a galley on a deck, a room in a house, an airlock on a docking ring of the ship) names that one in inside; \
the whole (the ship, the house, the town) is a place too when the card names it.
- contents: the card's own words on what is in the place, copied word for word; never summarise or reword.
- note: the card's own words on what the player does not know about the place at the start (who is really there, \
what it hides), copied word for word; else empty.
- ways: only the ways the card itself gives between listed places (a ladder, a hatch, a street); never invent one.
- opening_in: the listed place the card's opening scene is in, or part of, if the card says so.
- rulings: the one part that is not the card's words. Where the card lays out places but leaves open how they sit \
to each other, and play will need it, settle it once with the most plausible reading of the card: which of the \
numbered decks or floors is the top and which the bottom, so which way is up; which floor is the ground floor; which \
way a street runs. One short sentence each, naming the listed places it is about in places; at most four, and most \
layouts need none or one. Never contradict the card, and never rule on what it states (that goes in the fields \
above). No rulings without listed places.
{_PLACEHOLDER_NOTE}"""


def layout_user(card: NormalizedCard) -> str:
    return card_text(card)


# --- TASK-036: the card's gauges -------------------------------------------------------------------------------------

GAUGES_SYSTEM = f"""You read a character card for an interactive-fiction engine and extract its gauges, if it \
states any. A gauge is a number the card asks to keep in a status line on every reply ("End every reply with \
[HP: 00 | Mana: 00]"), or a number it gives a range and a rule of its own ("Trust goes from 0 to 10 and rises when \
…"). The engine keeps these numbers itself and writes the status line. Most cards have none: a count, a date, a \
price, an age or a number in the story's text is not a gauge. When the card states none, answer with empty fields.

When it states some:
- format: the status line's format, copied word for word from the card.
- gauges: each number in it, in its order, under its label exactly as written. A place, a time or a name in the \
line is not a gauge. minimum and maximum: the card's range, else the natural one (0 to 100 for a percentage). start: \
the value in the first message's own status line.
- measures: one line on what the number is in the story, one thing only (the ship's air, the suit's battery), in \
the card's terms.
- driver: the card's own sentence that says what moves this number, copied word for word, and driver_direction: \
which way it moves it. A number with no rule of its own has no driver; never invent one.
- thresholds: only for a gauge with a driver, 2 or 3 points where it starts to matter in the story, the last at its \
floor, each with one short line on what it changes while it holds, drawn from the card. The floor's line says what \
the floor means, playable in the story (the party cannot stay; someone collapses), never the end of the game.
- perceived_by: who in the story can read the number, if the card limits it.
- card_sentences: every sentence of the card about the status line or its values, word for word.
{_PLACEHOLDER_NOTE}"""


def gauges_user(card: NormalizedCard) -> str:
    return card_text(card)
