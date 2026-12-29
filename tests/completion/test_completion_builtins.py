"""
Tests for the builtin tasks that the shell completion scripts call to find out about
tasks and their arguments.
"""

import pytest

from poethepoet import _escape_choice, _format_help


@pytest.mark.parametrize("builtin", ["_list_tasks", "_describe_tasks"])
def test_list_tasks(run_poe_main, builtin):
    result = run_poe_main(builtin)
    assert result.stdout == (
        "echo show_env greet greet-shouty count also_echo sing part1 composite_task "
        "also_composite_task greet-multiple travel\n"
    )
    assert result.stderr == ""


def test_list_tasks_with_target_path(run_poe_main, projects):
    result = run_poe_main("_list_tasks", str(projects["scripts"]))
    tasks = result.stdout.split()
    assert "greet-full-args" in tasks
    assert {"task1", "build+test", "docker:build", "ns:sub:task"} < set(tasks)
    assert "build_v2-fast+ci:latest" in tasks
    assert "_private_task" not in tasks
    assert result.stderr == ""


def test_zsh_describe_tasks(run_poe_main):
    result = run_poe_main("_zsh_describe_tasks")
    assert result.stdout == (
        "echo:It says what you say\n"
        "show_env: \n"
        "greet: \n"
        "greet-shouty: \n"
        "count: \n"
        "also_echo: \n"
        "sing:busts some rhymes\n"
        "part1: \n"
        "composite_task: \n"
        "also_composite_task: \n"
        "greet-multiple: \n"
        "travel: \n"
    )
    assert result.stderr == ""


def test_zsh_describe_tasks_with_target_path(run_poe_main, projects):
    result = run_poe_main("_zsh_describe_tasks", str(projects["scripts"]))
    lines = result.stdout.splitlines()
    assert "flavor-picker:Pick ice cream" in lines
    assert "build+test:Task name with plus sign" in lines
    # Only the first line of multiline help is included
    assert "multiple-lines-help:Multilines" in lines
    assert "_private_task" not in result.stdout
    assert result.stderr == ""


@pytest.mark.parametrize(
    ("task_name", "expected_lines"),
    [
        (
            "greet-full-args",
            [
                "--greeting,-g\tstring\t \t_",
                "--user\tstring\t \t_",
                "--upper\tboolean\t \t_",
                "--age,-a\tinteger\tIt is important to know the subjects age\t_",
                "--height,-h\tfloat\tThe user's height in meters\t_",
            ],
        ),
        (
            "flavor-picker",
            [
                "--flavor,-f\tstring\tIce cream flavor\tvanilla chocolate strawberry",
                "size\tpositional\tServing size\tsmall medium large",
            ],
        ),
        (
            "spaced-choices",
            ["--type,-t\tstring\tType of test\t'quick run' 'full test' smoke"],
        ),
        (
            "multiple-lines-help",
            [
                "first\tpositional\tFirst positional arg\t_",
                "second\tpositional\tMultiple positional arg\t_",
                "--widgets\tstring\tMultiple arg\t_",
                "--engines\tstring\tDefault arg\t_",
            ],
        ),
        ("docker:build", ["--tag,-t\tstring\tDocker image tag\t_"]),
        ("build_v2-fast+ci:latest", ["--verbose,-v\tboolean\tVerbose output\t_"]),
        ("build+test", []),
        ("_private_task", []),
        ("not-a-task", []),
    ],
)
def test_describe_task_args(run_poe_main, projects, task_name, expected_lines):
    """
    The fields are: options, type, help, choices. Shells collapse consecutive tabs when
    splitting lines, so empty fields need a placeholder.
    """
    result = run_poe_main("_describe_task_args", task_name, str(projects["scripts"]))
    assert result.stdout.splitlines() == expected_lines
    assert result.stderr == ""


@pytest.mark.parametrize(
    "command",
    [
        ("_list_tasks",),
        ("_describe_tasks",),
        ("_zsh_describe_tasks",),
        ("_describe_task_args", "greet"),
    ],
)
def test_no_output_without_a_config_file(run_poe_main, tmp_path, command):
    result = run_poe_main(*command, str(tmp_path))
    assert result.code == 0
    assert result.stdout.strip() == ""
    assert result.stderr == ""


@pytest.mark.parametrize(
    ("choice", "expected"),
    [
        ("", ""),
        ("vanilla", "vanilla"),
        ("quick run", "'quick run'"),
        ("col1\tcol2", "'col1\tcol2'"),
        ('say "hi"', "'say \"hi\"'"),
        ("path\\to", "'path\\to'"),
        ("$VAR", "'$VAR'"),
        ("`cmd`", "'`cmd`'"),
        ("it's", "'it'\\''s'"),
        ("it's a $test", "'it'\\''s a $test'"),
    ],
)
def test_escape_choice(choice, expected):
    assert _escape_choice(choice) == expected


@pytest.mark.parametrize(
    ("help_text", "expected"),
    [
        (None, " "),
        ("", " "),
        ("Hello world", "Hello world"),
        ("  spaced  ", "spaced"),
        ("First line\n  indented second\n  third", "First line"),
        ("key: value", "key\\: value"),
        ("path\\to\\file", "path\\\\to\\\\file"),
        ("a\\b:c", "a\\\\b\\:c"),
        ("col1\tcol2", "col1 col2"),
        ("""user's "array[0]\"""", """user's "array[0]\""""),
        ("x" * 60, "x" * 60),
        ("x" * 61, "x" * 57 + "..."),
        ("x" * 56 + " yyyyy", "x" * 56 + "..."),
    ],
)
def test_format_help(help_text, expected):
    assert _format_help(help_text) == expected
