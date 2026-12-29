"""
Invalid config should be reported as a clean error that says what's wrong, whichever
task is run, and before running anything.
"""

import pytest

INVALID_ARGS = {
    "not_string_or_table": ("[5]", "Argument 5 has invalid type"),
    "table_value_not_table": ('{ x = "y" }', "Invalid configuration for arg 'x'"),
    "table_with_name": ('{ x = { name = "y" } }', "Unexpected 'name' option"),
    "duplicate_name": ('["x", "x"]', "Duplicate argument name 'x'"),
    "duplicate_option": (
        '[{ name = "x", options = ["-o"] }, { name = "y", options = ["-o"] }]',
        "Arguments 'x' and 'y' generate the same CLI option '-o'",
    ),
    "duplicate_positional": (
        '[{ name = "_x", positional = true }, { name = "x", positional = true }]',
        "Arguments '_x' and 'x' generate the same positional identifier 'x'",
    ),
    "multiple_positional_not_last": (
        '[{ name = "x", positional = true, multiple = true },'
        ' { name = "y", positional = true }]',
        "Only the last positional arg of task may accept multiple values (not 'x')",
    ),
    "positional_with_options": (
        '[{ name = "x", positional = true, options = ["-x"] }]',
        "Positional argument 'x' may not declare options",
    ),
    "name_not_identifier": ('["1x"]', "Argument name '1x' is not a valid 'identifier'"),
    "positional_boolean": (
        '[{ name = "x", positional = true, type = "boolean" }]',
        "Positional argument 'x' may not have type 'boolean'",
    ),
    "positional_not_identifier": (
        '[{ name = "x", positional = "a b" }]',
        "positional name 'a b' for arg 'x' is not a valid 'identifier'",
    ),
    "empty_option": (
        '[{ name = "x", options = [""] }]',
        "Invalid empty value in CLI options list",
    ),
    "short_option_without_dash": (
        '[{ name = "x", options = ["x"] }]',
        "Invalid CLI option provided 'x', did you mean '-x'?",
    ),
    "long_option_without_dashes": (
        '[{ name = "x", options = ["xyz"] }]',
        "Invalid CLI option provided 'xyz', did you mean '--xyz'?",
    ),
    "multiple_too_small": (
        '[{ name = "x", multiple = 1 }]',
        "The 'multiple' option accepts a boolean or integer >= 2",
    ),
    "multiple_boolean": (
        '[{ name = "x", type = "boolean", multiple = true }]',
        "Argument with type 'boolean' may not declare option 'multiple'",
    ),
    "boolean_choices": (
        '[{ name = "x", type = "boolean", choices = [] }]',
        "Argument 'x' with type 'boolean' may not declare option 'choices'",
    ),
}


@pytest.mark.parametrize(
    ("args_value", "expected_error"), INVALID_ARGS.values(), ids=INVALID_ARGS
)
def test_invalid_args_are_reported(run_poe, temp_pyproject, args_value, expected_error):
    project_path = temp_pyproject(
        f"""
        [tool.poe.tasks]
        ok = "poe_test_echo ok"
        bad = {{ cmd = "poe_test_echo bad", args = {args_value} }}
        """
    )
    result = run_poe("ok", cwd=project_path)
    assert result.code == 1
    assert "task 'bad'\n" in result.capture
    assert expected_error in result.capture
    assert result.stdout == ""


@pytest.mark.parametrize("task_name", ["1bad", "b d", "-bad"])
def test_invalid_task_names_are_reported(run_poe, temp_pyproject, task_name):
    project_path = temp_pyproject(
        f"""
        [tool.poe.tasks]
        ok = "poe_test_echo ok"
        "{task_name}" = "poe_test_echo bad"
        """
    )
    result = run_poe("ok", cwd=project_path)
    assert result.code == 1
    assert (
        f"Error: Invalid task {task_name!r}\n"
        "     | Task names must start with a letter or underscore"
    ) in result.capture
    assert result.stdout == ""


INVALID_TASKS = {
    "no_task_key": ('bad = { help = "x" }', "exactly one task key"),
    "two_task_keys": ('bad = { cmd = "x", shell = "y" }', "exactly one task key"),
    "empty_cmd": ('bad = " "', "Task has no content"),
    "ref_unknown": ('bad.ref = "nope"', "reference to unknown task 'nope'"),
    "ref_use_exec": ('bad.ref = "exec"', "'use_exec' set to true: 'exec'"),
    "deps_unknown": (
        'bad = { cmd = "x", deps = ["nope -f"] }',
        "'deps' option includes reference to unknown task: 'nope'",
    ),
    "deps_use_exec": (
        'bad = { cmd = "x", deps = ["exec"] }',
        "'deps' option includes reference to task with 'use_exec' set to true: 'exec'",
    ),
    "uses_unknown": (
        'bad = { cmd = "x", uses = { A = "nope" } }',
        "'uses' options includes reference to unknown task: 'nope'",
    ),
    "uses_invalid_key": (
        'bad = { cmd = "x", uses = { "A B" = "ok" } }',
        "'uses' option includes invalid key: 'A B'",
    ),
    "uses_use_exec": (
        'bad = { cmd = "x", uses = { A = "exec" } }',
        "'uses' option references task with 'use_exec' set to true: 'exec'",
    ),
    "uses_captured": (
        'bad = { cmd = "x", uses = { A = "captured" } }',
        "'uses' option references task with 'capture_stdout' option set: 'captured'",
    ),
    "expr_exec_capture": (
        'bad = { expr = "1", use_exec = true, capture_stdout = "f" }',
        "'use_exec' and 'capture_stdout' options cannot be both provided",
    ),
    "script_exec_capture": (
        'bad = { script = "a:b", use_exec = true, capture_stdout = "f" }',
        "'use_exec' and 'capture_stdout' options cannot be both provided",
    ),
    "sequence_item_type": ("bad = [5]", "Item #0 in sequence task should be a value"),
    "parallel_item_type": (
        "bad.parallel = [5]",
        "Item #0 in parallel task should be a value",
    ),
    "sequence_default_item_type": (
        'bad = { sequence = ["x"], default_item_type = "sequence" }',
        "Unsupported value for option `default_item_type`",
    ),
    "parallel_default_item_type": (
        'bad = { parallel = ["x"], default_item_type = "nope" }',
        "Unsupported value for option `default_item_type`",
    ),
    "switch_control_type": (
        'bad = { control.shell = "x", switch = [] }',
        "Control task must have a type that is one of ('expr', 'cmd', 'script')",
    ),
    "switch_two_defaults": (
        'bad = { control = "x", switch = [{ cmd = "a" }, { cmd = "b" }] }',
        "Switch array includes more than one default case",
    ),
    "switch_duplicate_case": (
        'bad = { control = "x", switch = [{ case = "1", cmd = "a" },'
        ' { case = [2, 1], cmd = "b" }] }',
        "Switch array includes more than one case for '1'",
    ),
    "switch_default_case_and_option": (
        'bad = { control = "x", default = "pass", switch = [{ cmd = "a" }] }',
        "should not declare both a default case and the 'default' option",
    ),
    "switch_default_case_blocked_option": (
        'bad = { control = "x", switch = [{ cmd = "a", deps = ["ok"] }] }',
        "Default case includes incompatible option 'deps'",
    ),
}


@pytest.mark.parametrize(
    ("task_def", "expected_error"), INVALID_TASKS.values(), ids=INVALID_TASKS
)
def test_invalid_tasks_are_reported(run_poe, temp_pyproject, task_def, expected_error):
    project_path = temp_pyproject(
        f"""
        [tool.poe.tasks]
        ok = "poe_test_echo ok"
        exec = {{ cmd = "poe_test_echo exec", use_exec = true }}
        captured = {{ cmd = "poe_test_echo", capture_stdout = "out.txt" }}
        {task_def}
        """
    )
    result = run_poe("ok", cwd=project_path)
    assert result.code == 1
    assert "Error: Invalid task 'bad'" in result.capture
    assert expected_error in result.capture
    assert result.stdout == ""


INVALID_PROJECT_OPTIONS = {
    "default_task_type": (
        'default_task_type = "sequence"',
        "Invalid value for option 'default_task_type': 'sequence'",
    ),
    "default_array_task_type": (
        'default_array_task_type = "switch"',
        "Invalid value for option 'default_array_task_type': 'switch'",
    ),
    "default_array_item_task_type": (
        'default_array_item_task_type = "nope"',
        "Invalid value for option 'default_array_item_task_type': 'nope'",
    ),
    "group_name": ('groups."a b".heading = "x"', "Invalid group name 'a b'"),
    "include_script_reference": (
        'include_script = "a b"',
        "Invalid configuration for include_script",
    ),
}


@pytest.mark.parametrize(
    ("option", "expected_error"),
    INVALID_PROJECT_OPTIONS.values(),
    ids=INVALID_PROJECT_OPTIONS,
)
def test_invalid_project_options_are_reported(
    run_poe, temp_pyproject, option, expected_error
):
    project_path = temp_pyproject(
        f"""
        [tool.poe]
        {option}
        tasks.ok = "poe_test_echo ok"
        """
    )
    result = run_poe("ok", cwd=project_path)
    assert result.code == 1
    assert "Error: " in result.capture
    assert expected_error in result.capture
    assert result.stdout == ""


def test_invalid_included_file_is_reported(run_poe, temp_pyproject):
    project_path = temp_pyproject(
        """
        [tool.poe]
        include = "included.toml"
        tasks.ok = "poe_test_echo ok"
        """
    )
    project_path.joinpath("included.toml").write_text("[tool.poe]\nnope = 5")
    result = run_poe("ok", cwd=project_path)
    assert result.code == 1
    assert "Error: Invalid content in included file from " in result.capture
    assert "included.toml\n" in result.capture
    assert "Unrecognized option 'nope'" in result.capture
    assert result.stdout == ""


def test_include_script_output_that_is_not_json_is_reported(run_poe, temp_pyproject):
    project_path = temp_pyproject(
        """
        [tool.poe]
        executor = "simple"
        include_script = "notjson:get_config"
        tasks.ok = "poe_test_echo ok"
        """
    )
    project_path.joinpath("notjson.py").write_text(
        "def get_config():\n    return '{ not json'"
    )
    result = run_poe("ok", cwd=project_path)
    assert result.code == 1
    assert (
        "Error: Return value from include_script script must be valid json\n"
        in result.capture
    )
    assert result.stdout == ""


@pytest.mark.parametrize(
    ("task_def", "expected_error"),
    [
        ('"# comment"', "task 'bad' does not include any command lines"),
        ('{ cmd = "poe_test_echo x", cwd = "nope" }', "nope could not be found."),
    ],
    ids=["comment_only_cmd", "missing_cwd"],
)
def test_errors_only_detected_when_the_task_runs(
    run_poe, temp_pyproject, task_def, expected_error
):
    project_path = temp_pyproject(f"[tool.poe.tasks]\nbad = {task_def}")
    result = run_poe("bad", cwd=project_path)
    assert result.code == 1
    assert expected_error in result.capture
    assert result.stdout == ""
