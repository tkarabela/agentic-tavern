"""Deterministic character-card parsing (SillyTavern / Tavern card V1, V2 and V3).

PNG cards embed the card JSON as base64 in a text chunk: ``chara`` (V1/V2) or
``ccv3`` (V3, preferred when both are present). Plain ``.json`` cards are accepted too.
"""

import base64
import hashlib
import json
import re
import struct
import zlib
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, ConfigDict, Field

from .util import slugify

if TYPE_CHECKING:
    from pathlib import Path

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
CARD_SUFFIXES = (".png", ".json")
EXTENSION = (
    "agentic_tavern"  # the card's extension field this engine reads (``extensions.agentic_tavern``)
)


DEPTH_PROMPT_DEPTH = 4
DEPTH_PROMPT_ROLES = ("system", "user", "assistant")


class CardParseError(ValueError):
    pass


class LoreEntry(BaseModel):
    model_config = ConfigDict(
        json_schema_serialization_defaults_required=True
    )  # see models.BaseModel

    keys: list[str] = Field(default_factory=list)
    content: str = ""
    name: str = ""
    enabled: bool = True
    constant: bool = False


class NormalizedCard(BaseModel):
    model_config = ConfigDict(
        json_schema_serialization_defaults_required=True
    )  # see models.BaseModel

    card_id: str
    source_file: str
    spec: str
    name: str
    description: str = ""
    personality: str = ""
    scenario: str = ""
    first_mes: str = ""
    alternate_greetings: list[str] = Field(default_factory=list)
    mes_example: str = ""
    system_prompt: str = ""
    post_history_instructions: str = ""
    creator_notes: str = ""
    creator: str = ""
    tags: list[str] = Field(default_factory=list)
    character_book: list[LoreEntry] = Field(default_factory=list)
    depth_prompt: str = ""
    # TASK-047: where the depth prompt goes in the chat (SillyTavern's defaults: 4 messages from the end, as system)
    depth_prompt_depth: int = 4
    depth_prompt_role: str = "system"
    # TASK-034: the card's calendar as its author set it (``extensions.agentic_tavern.calendar``, in the form of
    # ``models.CardCalendar``); ingestion takes it in place of extracting one. None: not set
    calendar: dict[str, Any] | None = None
    # TASK-036: the same for its gauges (``extensions.agentic_tavern.gauges``, in the form of ``models.CardGauges``)
    gauges: dict[str, Any] | None = None

    @property
    def greetings(self) -> list[str]:
        """The card's openings: the first message, then the alternate greetings."""
        return [self.first_mes, *self.alternate_greetings]

    def greeting(self, index: int) -> str:
        """Opening ``index`` (0 = the first message); IndexError if the card has no such opening."""
        if index < 0:
            raise IndexError(index)
        return self.greetings[index]

    def char_counts(self) -> dict[str, int]:
        fields = (
            "description",
            "personality",
            "scenario",
            "first_mes",
            "mes_example",
            "system_prompt",
            "post_history_instructions",
            "creator_notes",
            "depth_prompt",
        )
        counts = {f: len(getattr(self, f)) for f in fields}
        counts["alternate_greetings"] = sum(len(g) for g in self.alternate_greetings)
        counts["character_book"] = sum(len(e.content) for e in self.character_book)
        return counts

    def total_chars(self) -> int:
        return sum(self.char_counts().values())


def _png_text_chunks(data: bytes) -> dict[str, bytes]:
    if not data.startswith(PNG_SIGNATURE):
        raise CardParseError("not a PNG file")
    chunks: dict[str, bytes] = {}
    pos = len(PNG_SIGNATURE)
    while pos + 8 <= len(data):
        (length,) = struct.unpack(">I", data[pos : pos + 4])
        ctype = data[pos + 4 : pos + 8]
        body = data[pos + 8 : pos + 8 + length]
        pos += 12 + length
        if ctype == b"tEXt":
            key, _, value = body.partition(b"\0")
            chunks[key.decode("latin-1")] = value
        elif ctype == b"zTXt":
            key, _, rest = body.partition(b"\0")
            chunks[key.decode("latin-1")] = zlib.decompress(rest[1:])
        elif ctype == b"iTXt":
            key, _, rest = body.partition(b"\0")
            compressed, rest = rest[0], rest[2:]
            _lang, _, rest = rest.partition(b"\0")
            _translated, _, text = rest.partition(b"\0")
            chunks[key.decode("latin-1")] = zlib.decompress(text) if compressed else text
        elif ctype == b"IEND":
            break
    return chunks


def _decode_text(raw: bytes) -> str:
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("cp1252", errors="replace")


def _card_json_from_png(data: bytes) -> str:
    chunks = _png_text_chunks(data)
    for key in ("ccv3", "chara"):
        if key in chunks:
            try:
                return _decode_text(base64.b64decode(chunks[key]))
            except ValueError as exc:
                raise CardParseError(f"invalid base64 in '{key}' chunk") from exc
    raise CardParseError("PNG has no 'chara' or 'ccv3' text chunk")


def _str(value: object) -> str:
    return value.strip() if isinstance(value, str) else ""


def _lore_entries(book: object) -> list[LoreEntry]:
    if not isinstance(book, dict):
        return []
    entries = book.get("entries") or []
    if isinstance(entries, dict):  # SillyTavern world-info export uses a dict keyed by uid
        entries = list(entries.values())
    result = []
    for e in entries:
        if not isinstance(e, dict):
            continue
        keys = e.get("keys") or e.get("key") or []
        result.append(
            LoreEntry(
                keys=[k for k in keys if isinstance(k, str)],
                content=_str(e.get("content")),
                name=_str(e.get("name") or e.get("comment")),
                enabled=bool(e.get("enabled", not e.get("disable", False))),
                constant=bool(e.get("constant", False)),
            )
        )
    return result


def normalize_card(card_json: str, source_file: str) -> NormalizedCard:
    try:
        raw = json.loads(card_json)
    except json.JSONDecodeError as exc:
        raise CardParseError(f"card JSON is invalid: {exc}") from exc
    if not isinstance(raw, dict):
        raise CardParseError("card JSON is not an object")

    spec = raw.get("spec") or "chara_card_v1"
    data = raw["data"] if isinstance(raw.get("data"), dict) else raw
    name = _str(data.get("name"))
    if not name:
        raise CardParseError("card has no name")

    extensions = data.get("extensions") if isinstance(data.get("extensions"), dict) else {}
    depth = extensions.get("depth_prompt")
    depth = depth if isinstance(depth, dict) else {}
    depth_prompt = _str(depth.get("prompt"))
    depth_at = depth.get("depth")
    depth_role = depth.get("role")
    ours = extensions.get(EXTENSION)
    calendar = ours.get("calendar") if isinstance(ours, dict) else None
    gauges = ours.get("gauges") if isinstance(ours, dict) else None

    digest = hashlib.sha256(card_json.encode("utf-8")).hexdigest()[:10]
    return NormalizedCard(
        card_id=f"{slugify(name)[:32] or 'card'}-{digest}",
        source_file=source_file,
        spec=f"{spec} {raw.get('spec_version', '')}".strip(),
        name=name,
        description=_str(data.get("description")),
        personality=_str(data.get("personality")),
        scenario=_str(data.get("scenario")),
        first_mes=_str(data.get("first_mes")),
        alternate_greetings=[_str(g) for g in data.get("alternate_greetings") or [] if _str(g)],
        mes_example=_str(data.get("mes_example")),
        system_prompt=_str(data.get("system_prompt")),
        post_history_instructions=_str(data.get("post_history_instructions")),
        creator_notes=_str(data.get("creator_notes")),
        creator=_str(data.get("creator")),
        tags=[t for t in data.get("tags") or [] if isinstance(t, str)],
        character_book=_lore_entries(data.get("character_book")),
        depth_prompt=depth_prompt,
        depth_prompt_depth=depth_at
        if isinstance(depth_at, int) and not isinstance(depth_at, bool) and depth_at >= 0
        else DEPTH_PROMPT_DEPTH,
        depth_prompt_role=depth_role if depth_role in DEPTH_PROMPT_ROLES else "system",
        calendar=calendar if isinstance(calendar, dict) else None,
        gauges=gauges if isinstance(gauges, dict) else None,
    )


def load_card(path: Path) -> NormalizedCard:
    data = path.read_bytes()
    card_json = _card_json_from_png(data) if path.suffix.lower() == ".png" else _decode_text(data)
    return normalize_card(card_json, path.name)


def load_cards(directory: Path) -> tuple[list[NormalizedCard], dict[str, str]]:
    """Load every card in ``directory``. Returns (cards, {filename: error})."""
    cards: list[NormalizedCard] = []
    errors: dict[str, str] = {}
    for path in sorted(directory.iterdir()):
        if path.suffix.lower() not in CARD_SUFFIXES or not path.is_file():
            continue
        try:
            cards.append(load_card(path))
        except (CardParseError, OSError) as exc:
            errors[path.name] = str(exc)
    return cards, errors


class CardLibrary:
    """The cards in a directory, read again on every call so cards added while the server runs show up."""

    def __init__(self, directory: Path) -> None:
        self.directory = directory

    def load(self) -> tuple[list[NormalizedCard], dict[str, str]]:
        return load_cards(self.directory)

    def by_id(self) -> dict[str, NormalizedCard]:
        cards, _ = self.load()
        return {c.card_id: c for c in cards}

    def get(self, card_id: str) -> NormalizedCard | None:
        return self.by_id().get(card_id)

    def file(self, card: NormalizedCard) -> Path:
        return self.directory / card.source_file


_MACROS = [
    (re.compile(r"\{\{\s*char\s*\}\}|<BOT>", re.IGNORECASE), "char"),
    (re.compile(r"\{\{\s*user\s*\}\}|<USER>", re.IGNORECASE), "user"),
]


def render_macros(text: str, char: str, user: str) -> str:
    for pattern, kind in _MACROS:
        text = pattern.sub(char if kind == "char" else user, text)
    return text
