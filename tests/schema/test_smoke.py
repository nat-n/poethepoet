"""
Tests for parts of the generated schema that don't affect which configs it accepts,
but matter to the editors that use it.
"""

import inspect

from poethepoet.schema import build_schema
from poethepoet.task.base import PoeTask


def test_build_schema_cmd_discriminator_has_examples_and_title() -> None:
    """
    CmdTask, the most common task type, carries a SchemaStore-style title
    and examples on its discriminator field.
    """
    schema = build_schema()
    field = schema["definitions"]["cmd_task"]["properties"]["cmd"]
    assert field.get("title") == "Command to execute"
    examples = field.get("examples", [])
    assert isinstance(examples, list)
    assert len(examples) >= 2, examples


def test_build_schema_discriminator_fields_carry_class_docstring() -> None:
    """
    Each task's discriminator property (cmd, expr, ref, script, shell,
    sequence, parallel, switch) carries a description sourced from the
    task class' docstring. Without this, IDE hover on the discriminator
    key shows nothing — the highest-traffic surface for task-authoring.
    """
    schema = build_schema()
    for key in PoeTask.get_task_types():
        task_cls = PoeTask.get_task_class(key)
        expected = inspect.cleandoc(task_cls.__doc__ or "")
        assert expected, f"{task_cls.__name__} has no class docstring"
        field_schema = schema["definitions"][f"{key}_task"]["properties"][key]
        assert field_schema.get("description") == expected, (
            f"{key} discriminator missing description from {task_cls.__name__}.__doc__"
        )


def test_build_schema_conditional_branches_allow_other_keys() -> None:
    """
    Every ``if``/``then``/``else`` branch only tests or constrains the object
    its sibling schema describes, so each sets ``additionalProperties: true``.
    Validators with a strict mode that treats an omitted
    ``additionalProperties`` as ``false`` (e.g. tombi) otherwise reject keys
    the sibling schema allows.
    """
    schema = build_schema()
    branches: list[tuple[str, dict]] = []

    def collect(node: object, path: str) -> None:
        if isinstance(node, dict):
            for key, value in node.items():
                if key in ("if", "then", "else") and isinstance(value, dict):
                    branches.append((f"{path}/{key}", value))
                collect(value, f"{path}/{key}")
        elif isinstance(node, list):
            for index, item in enumerate(node):
                collect(item, f"{path}/{index}")

    collect(schema, "#")
    assert branches
    for path, branch in branches:
        assert branch.get("additionalProperties") is True, path


def test_build_schema_primitive_defaults_propagate() -> None:
    """
    PoeOptions class-level defaults whose value is a JSON primitive
    (bool, int, float, str — including Literal-typed strings) appear
    as ``default:`` annotations on the corresponding schema property.
    Sentinel defaults (``EmptyDict``, ``()``, ``MappingProxyType``) and
    ``None`` defaults are skipped (``None`` typically means "inherit"
    rather than "value is null"). Verified by sampling representative
    fields from across the task / project / arg layers.
    """
    schema = build_schema()

    # Project-level: bare string default sourced from class attribute.
    assert schema["properties"]["default_task_type"].get("default") == "cmd"
    assert schema["properties"]["default_array_item_task_type"].get("default") == "ref"
    assert schema["properties"]["default_array_task_type"].get("default") == "sequence"
    assert schema["properties"]["verbosity"].get("default") == 0
    assert schema["properties"]["poetry_command"].get("default") == "poe"
    assert schema["properties"]["shell_interpreter"].get("default") == "posix"

    # Parallel task: the case that originally motivated this work.
    parallel_props = schema["definitions"]["parallel_task"]["properties"]
    assert parallel_props["prefix"].get("default") == "{name}"
    assert parallel_props["prefix_max"].get("default") == 16
    assert (
        parallel_props["prefix_template"].get("default")
        == "{color_start}{prefix}{color_end} | "
    ), "prefix_template default must include the runtime trailing space"
    assert parallel_props["ignore_fail"].get("default") is False

    # Cmd task: Literal-typed default + bool default.
    cmd_props = schema["definitions"]["cmd_task"]["properties"]
    assert cmd_props["empty_glob"].get("default") == "pass"
    assert cmd_props["use_exec"].get("default") is False

    # Switch task: Literal default.
    switch_props = schema["definitions"]["switch_task"]["properties"]
    assert switch_props["default"].get("default") == "fail"

    # Args item: bool + Literal-string defaults.
    args_props = schema["definitions"]["args_item"]["properties"]
    assert args_props["required"].get("default") is False
    assert args_props["type"].get("default") == "string"

    # Annotated-renamed field: class attr is ``assert_`` with default
    # ``False``; the schema property is ``assert`` per ``config_name``.
    assert (
        schema["definitions"]["expr_task"]["properties"]["assert"].get("default")
        is False
    )


def test_build_schema_no_default_for_sentinels_or_none() -> None:
    """
    Fields whose class-level default is a non-primitive sentinel
    (``EmptyDict``, ``()``, ``MappingProxyType``) or ``None`` must NOT
    carry a ``default:`` annotation. Emitting ``default: {}`` /
    ``default: []`` / ``default: null`` adds noise without value, and
    ``None`` would be actively misleading (it usually means "inherit"
    at runtime, not "literal null").
    """
    schema = build_schema()

    # env / envfile / executor / include — sentinel-defaulted maps/seqs.
    for key in ("env", "envfile", "include", "include_script"):
        assert "default" not in schema["properties"][key], key

    # cwd / capture_stdout — declared as ``X | None = None``.
    cmd_props = schema["definitions"]["cmd_task"]["properties"]
    assert "default" not in cmd_props["cwd"], cmd_props["cwd"]
    assert "default" not in cmd_props["capture_stdout"], cmd_props["capture_stdout"]
