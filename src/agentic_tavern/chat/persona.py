"""The player's persona as SillyTavern's persona description (``{{persona}}``), written from their profile."""

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from agentic_tavern.models import PlayerProfile

# the profile's fields after the name and pronouns, in the order they are written
_FIELDS = (
    "appearance",
    "background",
    "personality",
    "motivations",
    "tone_preferences",
    "content_boundaries",
)


def persona_text(profile: PlayerProfile) -> str:
    """'Name (pronouns)', then a line for each field that is filled ('Tone preferences: …'): the text EXP-037 and
    EXP-066 gave SillyTavern for the same players."""
    lines = [f"{profile.name} ({profile.pronouns})"]
    for name in _FIELDS:
        value = getattr(profile, name).strip()
        if value:
            lines.append(f"{name.replace('_', ' ').capitalize()}: {value}")
    return "\n".join(lines)
