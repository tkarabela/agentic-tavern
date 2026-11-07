"""Write the API's OpenAPI spec: ``uv run python -m agentic_tavern.api.openapi [path]`` (default: openapi.json).

The spec is committed so the GUI's types can be generated from it; ``tests/test_openapi.py`` fails when it is
out of date.
"""

import json
import sys
from pathlib import Path

from .app import create_app


def spec_text() -> str:
    return json.dumps(create_app().openapi(), indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def main() -> None:
    path = Path(sys.argv[1] if len(sys.argv) > 1 else "openapi.json")
    path.write_text(spec_text(), encoding="utf-8", newline="\n")
    sys.stdout.write(f"wrote {path}\n")


if __name__ == "__main__":
    main()
