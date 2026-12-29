"""
Unit tests for SchemaContext.
"""

from __future__ import annotations

import pytest

from poethepoet.schema.context import SchemaContext


def test_register_rejects_duplicate_name_with_different_body() -> None:
    ctx = SchemaContext(version="0.46.0")
    ctx.register("name", {"type": "string"})

    with pytest.raises(ValueError, match="already registered"):
        ctx.register("name", {"type": "integer"})


def test_register_idempotent_for_identical_body() -> None:
    ctx = SchemaContext(version="0.46.0")
    ref1 = ctx.register("name", {"type": "string"})
    ref2 = ctx.register("name", {"type": "string"})
    assert ref1 == ref2
    assert ctx.definitions == {"name": {"type": "string"}}
