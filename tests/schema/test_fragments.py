"""
Tests for cross-cutting schema fragments — task_def union and executor
partials.
"""

from __future__ import annotations

import pytest

from poethepoet.schema.context import SchemaContext
from poethepoet.schema.fragments import (
    task_def_schema,
    task_def_with_case_schema,
)


@pytest.fixture
def ctx() -> SchemaContext:
    return SchemaContext(version="0.0.0")


def test_task_def_includes_forward_compat_fallback(ctx: SchemaContext) -> None:
    """
    The fallback branch accepts any object that doesn't contain a known
    discriminator key — forward compatibility with future task types.
    """
    from poethepoet.task.base import PoeTask

    schema = task_def_schema(ctx)
    fallbacks = [
        branch
        for branch in schema["oneOf"]
        if branch.get("type") == "object" and "properties" in branch
    ]
    assert len(fallbacks) == 1
    properties = fallbacks[0]["properties"]
    forbidden_keys = {key for key, sub in properties.items() if sub is False}
    assert forbidden_keys == set(PoeTask.get_task_types())


def test_task_def_with_case_schema_has_case_key_in_each_variant(
    ctx: SchemaContext,
) -> None:
    """
    Every task variant inside task_def_with_case gains an optional
    `case` key (used by switch).
    """
    # task_def_with_case depends on task_def_schema having run first.
    task_def_schema(ctx)
    task_def_with_case_schema(ctx)
    # The forward-compat fallback may not have an explicit `case` key
    # (its `additionalProperties: true` covers it). Focus on the
    # explicit variants by looking at the registered _task_with_case defs.
    from poethepoet.task.base import PoeTask

    for key in PoeTask.get_task_types():
        variant = ctx.definitions[f"{key}_task_with_case"]
        assert "case" in variant["properties"], (
            f"{key}_task_with_case should have a `case` property"
        )


def test_task_def_schema_registers_itself(ctx: SchemaContext) -> None:
    schema = task_def_schema(ctx)
    assert ctx.definitions["task_def"] == schema


def test_executor_partial_rejects_unknown_keys() -> None:
    """
    End-to-end: a task-level executor partial with a typo'd key (no
    `type`) should be rejected. Before this fix, the schema accepted
    `{garbage: "value"}` because executor_partial was a permissive
    `{type:object, not:{required:[type]}}`.
    """
    from jsonschema import Draft7Validator

    from poethepoet.schema.generator import build_schema

    validator = Draft7Validator(build_schema())
    bad_config = {"tasks": {"t": {"cmd": "x", "executor": {"garbage": "value"}}}}
    assert list(validator.iter_errors(bad_config))


def test_executor_partial_accepts_empty_object() -> None:
    """
    `executor = {}` at the task level is a no-op partial that defers
    everything to the project/group context — must remain accepted.
    """
    from jsonschema import Draft7Validator

    from poethepoet.schema.generator import build_schema

    validator = Draft7Validator(build_schema())
    ok_config = {"tasks": {"t": {"cmd": "x", "executor": {}}}}
    assert not list(validator.iter_errors(ok_config))


def test_executor_partial_accepts_executor_specific_override() -> None:
    """
    A task-level partial naming a uv-specific option (`isolated`) must
    match the uv branch — i.e., the partial union discriminates by
    property set, not just by absence of `type`.
    """
    from jsonschema import Draft7Validator

    from poethepoet.schema.generator import build_schema

    validator = Draft7Validator(build_schema())
    ok_config = {"tasks": {"t": {"cmd": "x", "executor": {"isolated": True}}}}
    assert not list(validator.iter_errors(ok_config))


def test_executor_partial_rejects_keys_mixing_two_executors() -> None:
    """
    Combining keys from two different executors (uv's `isolated` and
    virtualenv's `location`) makes no sense — the partial should reject
    it. Each per-executor partial has `additionalProperties:false`, so
    no single branch in the anyOf accepts both keys.
    """
    from jsonschema import Draft7Validator

    from poethepoet.schema.generator import build_schema

    validator = Draft7Validator(build_schema())
    bad_config = {
        "tasks": {
            "t": {
                "cmd": "x",
                "executor": {"isolated": True, "location": "/x"},
            }
        }
    }
    assert list(validator.iter_errors(bad_config))


def test_schema_rejects_unknown_group_executor_type() -> None:
    """
    A group declaring an executor object with a `type` not in the
    registry should be rejected by the schema. The runtime only catches
    this when the executor actually runs, but the schema catches it at
    edit time — which is the whole point of the discriminated union.
    """
    from jsonschema import Draft7Validator

    from poethepoet.schema.generator import build_schema

    validator = Draft7Validator(build_schema())
    bad_config = {
        "groups": {
            "mygroup": {
                "heading": "mygroup",
                "executor": {"type": "totally_invalid_executor"},
            }
        }
    }
    assert list(validator.iter_errors(bad_config))


@pytest.mark.parametrize(
    "config",
    [
        {"executor": "auto"},
        {"executor": {"type": "auto"}},
        {"envfile": ["a.env", {"expected": "b.env", "optional": ["c.env"]}]},
        {"include_script": ["tasks:get", {"script": "tasks:get", "cwd": "sub"}]},
        # These options only exclude each other if use_exec is true
        {"tasks": {"t": {"cmd": "x", "capture_stdout": "f"}}},
        {"tasks": {"t": {"cmd": "x", "use_exec": False, "capture_stdout": "f"}}},
        {"tasks": {"t": {"expr": "1", "capture_stdout": "f"}}},
        {"tasks": {"t": {"expr": "1", "use_exec": False, "capture_stdout": "f"}}},
        {"tasks": {"t": {"script": "a:b", "capture_stdout": "f"}}},
        {"tasks": {"t": {"script": "a", "use_exec": False, "capture_stdout": "f"}}},
        # print_result is only excluded for a script without a function
        {"tasks": {"t": {"script": "a:b", "print_result": True}}},
    ],
    ids=str,
)
def test_schema_accepts_valid_config(config: dict) -> None:
    from jsonschema import Draft7Validator

    from poethepoet.schema.generator import build_schema

    validator = Draft7Validator(build_schema())
    assert not list(validator.iter_errors(config))
