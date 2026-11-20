"""File helpers shared by the stores."""

import re
import uuid
from datetime import datetime
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path

    from pydantic import BaseModel

_ID = re.compile(r"[\w-]+")


def checked_id(value: str) -> str:
    """``value`` if it is safe as a file or folder name (letters, digits, ``_``, ``-``), else FileNotFoundError."""
    if not _ID.fullmatch(value):
        raise FileNotFoundError(value)
    return value


def timestamp_id() -> str:
    """A local-time id that sorts by creation, with a random suffix: ``20261106-142530-3f9a``."""
    return f"{datetime.now().astimezone():%Y%m%d-%H%M%S}-{uuid.uuid4().hex[:4]}"


def write_atomic(path: Path, text: str) -> None:
    """Write ``text`` to ``path`` so a reader (or a crash) never sees half a file."""
    write_atomic_bytes(path, text.encode("utf-8"))


def write_atomic_bytes(path: Path, data: bytes) -> None:
    """Write ``data`` to ``path`` so a reader (or a crash) never sees half a file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.tmp")
    tmp.write_bytes(data)
    tmp.replace(path)


def write_model(path: Path, model: BaseModel, *, indent: int | None = None) -> None:
    write_atomic(path, model.model_dump_json(indent=indent))


def read_model[M: BaseModel](path: Path, cls: type[M]) -> M | None:
    """The model saved at ``path``; None if there is none (ValueError if it does not parse)."""
    if not path.exists():
        return None
    return cls.model_validate_json(path.read_text(encoding="utf-8"))
