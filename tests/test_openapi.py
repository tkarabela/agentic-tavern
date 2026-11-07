"""The committed openapi.json matches the app, and every JSON response has a declared schema."""

import json
from pathlib import Path

from agentic_tavern.api.app import create_app
from agentic_tavern.api.openapi import spec_text

SPEC = Path(__file__).parent.parent / "openapi.json"
REGENERATE = "uv run python -m agentic_tavern.api.openapi"


def test_committed_spec_is_up_to_date():
    assert SPEC.exists(), f"openapi.json is missing; run `{REGENERATE}`"
    committed = json.loads(SPEC.read_text(encoding="utf-8"))
    assert committed == json.loads(spec_text()), f"openapi.json is out of date; run `{REGENERATE}`"


def test_every_json_response_is_typed():
    """A handler returning a plain dict shows up as an empty or free-form schema: the GUI gets no types."""
    untyped = []
    for path, operations in create_app().openapi()["paths"].items():
        for method, op in operations.items():
            for status, response in op["responses"].items():
                if not status.startswith("2"):
                    continue
                schema = response.get("content", {}).get("application/json", {}).get("schema")
                if schema is None:
                    continue
                target = schema.get("items", schema) if schema.get("type") == "array" else schema
                if "$ref" not in target:
                    untyped.append(f"{method.upper()} {path} {status}: {schema}")
    assert not untyped


def test_operation_ids_are_handler_names():
    ops = [
        op["operationId"]
        for operations in create_app().openapi()["paths"].values()
        for op in operations.values()
    ]
    assert len(ops) == len(set(ops)) and "get_game" in ops and "take_turn" in ops
