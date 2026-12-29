"""
Tests for the `poethepoet.schema.write_schema` entry point, and the schema
committed to the docs that `poe schema-build` generates with it.
"""

from __future__ import annotations

import json
from pathlib import Path

from poethepoet.schema import build_schema, write_schema


def test_write_schema_emits_valid_json_at_output_path(tmp_path: Path) -> None:
    """
    write_schema() writes valid schema JSON to the path it's given.
    """
    output_file = tmp_path / "partial-poe.json"

    assert write_schema(str(output_file)) == 0
    assert output_file.exists()

    content = output_file.read_text()
    assert content.endswith("\n")
    schema = json.loads(content)
    assert schema["$schema"] == "http://json-schema.org/draft-07/schema#"


def test_write_schema_output_is_deterministic(tmp_path: Path) -> None:
    """
    Calling write_schema() twice produces byte-identical output.
    Underlying invariant the drift check relies on.
    """
    output_file = tmp_path / "partial-poe.json"

    write_schema(str(output_file))
    first = output_file.read_bytes()

    write_schema(str(output_file))
    second = output_file.read_bytes()

    assert first == second


def test_committed_schema_is_up_to_date() -> None:
    """
    The schema in the docs matches the one generated from the source. Its formatting is
    checked by `poe schema-check-drift`.
    """
    committed_schema = Path(__file__).parents[2] / "docs/_static/partial-poe.json"
    assert json.loads(committed_schema.read_bytes()) == build_schema(), (
        "The committed schema is out of date, run `poe schema-build` to update it"
    )
