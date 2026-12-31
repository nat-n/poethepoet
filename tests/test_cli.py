import re
from io import StringIO

import pytest

from poethepoet import __version__

# Setting POETRY_VIRTUALENVS_CREATE stops poetry from creating the virtualenv and
# spamming about it in stderr
poetry_vars = {"POETRY_VIRTUALENVS_CREATE": "false"}


def test_call_no_args(run_poe):
    result = run_poe()

    assert result.capture.startswith(f"Poe the Poet (version {__version__})"), (
        "Output should start with poe header line"
    )
    assert "\nResult: No task specified.\n" in result.capture, (
        "Output should include status message"
    )
    assert "Configured tasks:\n  echo" in result.capture, "echo task should be in help"


def test_call_with_directory(run_poe, projects):
    result = run_poe("--directory", str(projects["example"]), cwd=".")
    assert result.code == 1, "Expected non-zero result"
    assert result.capture.startswith(f"Poe the Poet (version {__version__})"), (
        "Output should start with poe header line"
    )
    assert "\nResult: No task specified.\n" in result.capture, (
        "Output should include status message"
    )
    assert (
        "Configured tasks:\n"
        "  echo                  It says what you say" in result.capture
    ), "echo task should be in help"


def test_call_with_directory_set_via_env(run_poe_subproc, projects):
    result = run_poe_subproc(env={"POE_PROJECT_DIR": str(projects["example"])}, cwd=".")
    assert result.code == 1, "Expected non-zero result"
    assert result.capture.startswith(f"Poe the Poet (version {__version__})"), (
        "Output should start with poe header line"
    )
    assert "\nResult: No task specified.\n" in result.capture, (
        "Output should include status message"
    )
    assert (
        "Configured tasks:\n"
        "  echo                  It says what you say" in result.capture
    ), "echo task should be in help"


# Test legacy --root parameter (replaced by -C, --directory)
def test_call_with_root(run_poe, projects):
    result = run_poe("--root", str(projects["example"]), cwd=".")
    assert result.code == 1, "Expected non-zero result"
    assert result.capture.startswith(f"Poe the Poet (version {__version__})"), (
        "Output should start with poe header line"
    )
    assert "\nResult: No task specified.\n" in result.capture, (
        "Output should include status message"
    )
    assert (
        "Configured tasks:\n"
        "  echo                  It says what you say" in result.capture
    ), "echo task should be in help"


def test_call_unknown_task(run_poe):
    result = run_poe("not_a_task")
    assert result.code == 1, "Expected non-zero result"
    assert "Error: Unrecognized task 'not_a_task'" in result.capture, (
        "Output should include error message"
    )


def test_call_hidden_task(run_poe):
    result = run_poe("_part2")
    assert result.code == 1, "Expected non-zero result"
    assert (
        "Error: Tasks prefixed with `_` cannot be executed directly" in result.capture
    ), "Output should include error message"
    assert "Poe => " not in result.capture, (
        "Output should not look like a successful execution"
    )


def test_version_option(run_poe):
    result = run_poe("--version")
    assert result.code == 0, "Expected zero result"
    assert result.capture.strip() == f"Poe the Poet - version: {__version__}"
    assert result.stdout == ""
    assert result.stderr == ""

    result = run_poe("--version", "-q")
    assert result.code == 0, "Expected zero result"
    assert result.capture.strip() == f"{__version__}"
    assert result.stdout == ""
    assert result.stderr == ""


def test_dry_run_cmd(run_poe):
    result = run_poe("-d", "show_env")
    assert result.capture == "Poe => poe_test_env\n"
    assert result.stdout == ""
    assert result.stderr == ""


def test_dry_run_script(run_poe):
    result = run_poe("-d", "multiple-lines-help", project="scripts")
    assert result.capture == "Poe => multiple-lines-help --engines true\n"
    assert result.stdout == ""
    assert result.stderr == ""


def test_pass_dry_run_and_verbosity_to_script(run_poe):
    result = run_poe("check-global-options", project="scripts")
    assert result.capture == "Poe => check-global-options\n"
    assert result.stdout == ("args ()\nkwargs {'dry': False, 'verbosity': '0'}\n")

    result = run_poe("-d", "check-global-options", project="scripts")
    assert result.capture == "Poe => check-global-options\n"
    assert result.stdout == ("args ()\nkwargs {'dry': True, 'verbosity': '0'}\n")
    assert result.stderr == ""

    result = run_poe("-d", "-v", "check-global-options", project="scripts")
    assert result.capture == "Poe => check-global-options\n"
    assert result.stdout == ("args ()\nkwargs {'dry': True, 'verbosity': '1'}\n")
    assert result.stderr == ""

    result = run_poe("-q", "check-global-options", project="scripts")
    assert result.capture == ""
    assert result.stdout == ("args ()\nkwargs {'dry': False, 'verbosity': '-1'}\n")
    assert result.stderr == ""


def test_poe_env_vars_are_set(run_poe_subproc):
    result = run_poe_subproc("show_env", env=poetry_vars)
    assert result.capture == "Poe => poe_test_env\n"
    for env_var in (
        "POE_VERBOSITY=0",
        "POE_CONF_DIR=",
        "POE_ACTIVE=poetry",
        "POE_CWD=",
        "POE_ROOT=",
        "POE_PWD=",
    ):
        assert env_var in result.stdout


def test_documentation_of_single_task_with_no_help_or_args(run_poe):
    result = run_poe("-h", "echo-args", project="scripts")
    assert result.capture == (
        "\n"
        "Usage:\n"
        "  poe [global options] echo-args [named arguments] -- [free arguments]\n"
        "\n\n"
    )


def test_documentation_of_single_task_with_help_and_args(run_poe):
    result = run_poe("--help", "greet-strict", project="scripts")
    assert result.capture == (
        "\n"
        "Description:\n"
        "  All arguments are required\n\n"
        "Usage:\n"
        "  poe [global options] greet-strict [named arguments] -- [free arguments]\n\n"
        "Named arguments:\n"
        "  --greeting          this one is required [default: ${DOES}n't ${STUFF}]\n"
        "  --name              and this one is required\n"
        "\n\n"
    )


def test_percent_sign_in_arg_help(run_poe, temp_pyproject):
    """
    Since python 3.14 argparse rejects help text that isn't a valid format string
    """
    project_path = temp_pyproject("""
        [tool.poe.tasks.coverage]
        cmd = "poe_test_echo ${minimum}"
        args = [{ name = "minimum", help = "Minimum coverage in %" }]
        """)
    result = run_poe("coverage", "--minimum=90", cwd=project_path)
    assert result.code == 0, result.capture
    assert result.stdout == "90\n"

    result = run_poe("--help", "coverage", cwd=project_path)
    assert "  --minimum           Minimum coverage in %\n" in result.capture


def test_documentation_of_unknown_single_task(run_poe):
    result = run_poe("--help", "not_a_task")
    assert result.code == 1, "Expected non-zero result"
    assert result.capture.startswith(f"Poe the Poet (version {__version__})"), (
        "Output should start with poe header line"
    )
    assert "Error: Unrecognized task 'not_a_task'" in result.capture, (
        "Output should include error message"
    )
    assert "Configured tasks:\n  echo" in result.capture, "Should list tasks"


@pytest.mark.parametrize(
    ("cli_args", "expected_code"),
    [(("--help",), 0), (("--help", "other"), 0), (("--help", "not_a_task"), 1)],
)
def test_help_with_invalid_config(run_poe, temp_pyproject, cli_args, expected_code):
    """
    --help hides config errors, but still reports a task name that isn't configured
    """
    project_path = temp_pyproject(
        """
        [tool.poe.tasks]
        bad = { cmd = "poe_test_echo bad", unknown_option = 1 }
        other = { cmd = "poe_test_echo other", help = "Other task" }
        """
    )
    result = run_poe(*cli_args, cwd=project_path)
    assert result.code == expected_code
    assert "unknown_option" not in result.capture
    if expected_code:
        assert "Error: Unrecognized task 'not_a_task'\n" in result.capture
    else:
        assert "Error:" not in result.capture


@pytest.mark.parametrize("help_value", ["5", "true", '["a"]', '{ a = "b" }'])
@pytest.mark.parametrize("cli_args", [(), ("other",), ("--help", "bad")])
def test_non_string_task_help_is_reported(
    run_poe, temp_pyproject, help_value, cli_args
):
    project_path = temp_pyproject(
        f"""
        [tool.poe]
        executor = "simple"
        [tool.poe.tasks]
        bad = {{ cmd = "poe_test_echo bad", help = {help_value} }}
        other = {{ cmd = "poe_test_echo other", help = "Other task" }}
        """
    )
    result = run_poe(*cli_args, cwd=project_path)
    if cli_args and cli_args[0] == "--help":
        # --help hides config errors, but must not crash
        assert result.code == 0
        if cli_args == ("--help",):
            assert "  other                 Other task" in result.capture
    else:
        assert result.code == 1
        assert "Error: Invalid task 'bad'" in result.capture
        assert "Option 'help' must have a value of type: str" in result.capture
        assert "  other                 Other task" in result.capture


@pytest.mark.parametrize(
    ("args_value", "expected_error"),
    [
        ("{ x = 5 }", "Error: Invalid task 'bad'"),
        (
            '[{ name = "x", choices = 5 }]',
            "Error: Invalid argument 'x' declared in task 'bad'",
        ),
        (
            "[{ name = 5 }]",
            "Error: Invalid argument 5 declared in task 'bad'\n"
            "     | Option 'name' must have a value of type: str",
        ),
        (
            '[{ name = "x", options = 5 }]',
            "Error: Invalid argument 'x' declared in task 'bad'\n"
            "     | Option 'options' must be a list",
        ),
    ],
)
@pytest.mark.parametrize("cli_args", [("--help",), ("--help", "bad"), ("other",)])
def test_help_with_malformed_task_args(
    run_poe, temp_pyproject, cli_args, args_value, expected_error
):
    project_path = temp_pyproject(
        f"""
        [tool.poe]
        executor = "simple"
        [tool.poe.tasks]
        bad = {{ cmd = "poe_test_echo bad", args = {args_value} }}
        other = {{ cmd = "poe_test_echo other", help = "Other task" }}
        """
    )
    result = run_poe(*cli_args, cwd=project_path)
    if cli_args[0] == "--help":
        # --help hides config errors, but must not crash
        assert result.code == 0
        if cli_args == ("--help",):
            assert "  other                 Other task" in result.capture
    else:
        assert result.code == 1
        assert expected_error in result.capture
        assert "  other                 Other task" in result.capture


def test_documentation_of_task_named_args(run_poe):
    result = run_poe(project="scripts")
    assert result.capture.startswith(f"Poe the Poet (version {__version__})"), (
        "Output should start with poe header line"
    )
    assert "\nResult: No task specified.\n" in result.capture, (
        "Output should include status message"
    )

    assert re.search(
        r"Configured tasks:\n"
        r"  composite_task          \s+\n"
        r"  echo-args               \s+\n"
        r"  static-args-test        \s+\n"
        r"  call_attrs              \s+\n"
        r"  greet                   \s+\n"
        r"  async-task              \s+\n"
        r"    --a                   \s+\n"
        r"    --b                   \s+\n"
        r"  print-script-result     \s+\n"
        r"  dont-print-script-result\s+\n"
        r"  greet-passed-args       \s+\n"
        r"    --greeting            \s+\n"
        r"    --user                \s+\n"
        r"    --optional            \s+\n"
        r"    --upper               \s+\n"
        r"  greet-full-args         \s+\n"
        r"    --greeting, -g        \s+\[default: hi\]\n"
        r"    --user                \s+\n"
        r"    --upper               \s+\n"
        r"    --age, -a             \s+It is important to know the subjects age\n"
        r"    --height, -h          \s+The user's height in meters\n"
        r"  greet-strict            \s+All arguments are required\n"
        r"    --greeting"
        r"            \s+this one is required \[default: \$\{DOES\}n't \$\{STUFF\}\]\n"
        r"    --name"
        r"            \s+and this one is required\n"
        r"  greet-positional        \s+\n"
        r"    greeting"
        r"            \s+this one is required \[default: \$\{DEFAULT_GREETING\}\]\n"
        r"    user"
        r"            \s+and this one is required\n"
        r"    --upper               \s+\n"
        r"  multiple-value-args     \s+\n"
        r"    first                 \s+\n"
        r"    second                \s+\n"
        r"    --widgets             \s+\n"
        r"    --engines             \s+\n"
        r"  multiple-with-defaults  \s+\n"
        r"    --plain               \s+\n"
        r"    --defaulted           \s+\[default: base\]\n"
        r"    --pair                \s+\n"
        r"  multiple-positional-default\s+\n"
        r"    files                 \s+\[default: src tests\]\n"
        r"  multiple-lines-help     \s+Multilines\n"
        r"                            \s+Creating multi-line documentation for greater"
        " detail and inclusion of examples\n"
        r"    first                 \s+First positional arg\n"
        r"                            \s+documentation multiline\n"
        r"    second                \s+Multiple positional arg\n"
        r"                            \s+documentation multiline\n"
        r"    --widgets             \s+Multiple arg\n"
        r"                            \s+documentation multiline\n"
        r"    --engines             \s+Default arg\n"
        r"                            \s+documentation multiline\s+\n"
        r"                          \s+\[default: true\]\n"
        r"  flavor-picker           \s+Pick ice cream\n"
        r"    --flavor, -f          \s+Ice cream flavor"
        r" \[choices: 'vanilla', 'chocolate', 'strawberry'\]\n"
        r"    size                  \s+Serving size"
        r" \[choices: 'small', 'medium', 'large'\]\n",
        result.capture,
    )


@pytest.mark.parametrize(
    ("env", "expected"),
    [
        ({"NO_COLOR": ""}, False),
        ({"NO_COLOR": "0"}, False),
        ({"NO_COLOR": "0", "FORCE_COLOR": "1"}, True),
        ({"NO_COLOR": "1"}, False),
        ({"FORCE_COLOR": ""}, False),
        ({"FORCE_COLOR": "0"}, False),
        ({"FORCE_COLOR": "1"}, True),
        ({"NO_COLOR": "", "FORCE_COLOR": "1"}, True),
        ({"NO_COLOR": "1", "FORCE_COLOR": "1"}, False),
    ],
)
def test_guess_ansi_support_from_env(monkeypatch, env, expected):
    from poethepoet.io import guess_ansi_support

    for var_name in ("NO_COLOR", "FORCE_COLOR", "GITHUB_ACTIONS"):
        monkeypatch.delenv(var_name, raising=False)
    for var_name, value in env.items():
        monkeypatch.setenv(var_name, value)

    assert guess_ansi_support(StringIO()) is expected


def test_empty_color_env_vars_do_not_crash(run_poe_subproc):
    result = run_poe_subproc("--version", env={"NO_COLOR": "", "FORCE_COLOR": ""})
    assert result.code == 0, "Expected zero result"
    assert result.capture.strip() == f"Poe the Poet - version: {__version__}"
