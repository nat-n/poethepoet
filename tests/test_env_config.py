import shutil
import sys
from pathlib import Path

import pytest

EXAMPLE_CONFIG = """
[tool.poe.env]
GLOBAL_POE_ROOT = "${POE_ROOT}"
GLOBAL_POE_PWD = "${POE_PWD}"

[tool.poe.tasks.my-task]
default_item_type = "cmd"
sequence = [
  "echo POE_ROOT: ${POE_ROOT}",
  "echo GLOBAL_POE_ROOT: ${GLOBAL_POE_ROOT}",
  "echo TASK_POE_ROOT: ${TASK_POE_ROOT}",
  "echo POE_PWD: ${POE_PWD}",
  "echo GLOBAL_POE_PWD: ${GLOBAL_POE_PWD}",
  "echo TASK_POE_PWD: ${TASK_POE_PWD}",
]

[tool.poe.tasks.my-task.env]
TASK_POE_ROOT = "${POE_ROOT}"
TASK_POE_PWD = "${POE_PWD}"
"""


def test_global_env_templating(temp_pyproject, run_poe):
    project_path = temp_pyproject(EXAMPLE_CONFIG)
    result = run_poe("my-task", cwd=project_path)
    assert result.code == 0

    printed_vars = {
        line.split(": ")[0]: line.split(": ")[1]
        for line in result.stdout.split("\n")
        if ": " in line
    }
    for value in printed_vars.values():
        assert value.endswith(str(project_path)[5:])


EXAMPLE_WITH_ENV_COMPOSITION = """
[tool.poe.env]
BASE_DIR = "/foo"
SUBDIR = "${BASE_DIR}/bar"
FILE = "${SUBDIR}/baz"

[tool.poe.tasks.frobnicate]
expr = "${FILE}"
"""


def test_substitution_in_envvar(temp_pyproject, run_poe):
    project_path = temp_pyproject(EXAMPLE_WITH_ENV_COMPOSITION)
    result = run_poe("frobnicate", cwd=project_path)

    assert result.capture == "Poe => ${FILE}\n"
    assert result.stdout == "/foo/bar/baz\n"
    assert result.stderr == ""


# ---------------------------------------------------------------------------
# Parameter expansion in each place that config is templated. The semantics of the
# operators are covered by helpers/parse/test_command_parsing.py
# ---------------------------------------------------------------------------


def test_param_expansion_in_global_env(temp_pyproject, run_poe):
    """
    Values in the env option support operators, but a bare $VAR is left as is.
    """
    project_path = temp_pyproject("""
        [tool.poe.env]
        GREETING = "${POE_TEST_NAME:-world}"
        FLAG = "${POE_TEST_NAME:+--named}"
        BARE = "$POE_TEST_NAME"

        [tool.poe.tasks.show]
        cmd = "poe_test_echo ${GREETING} flag=${FLAG} ${BARE}"
        """)
    result = run_poe("show", cwd=project_path)
    assert result.code == 0, result.capture
    assert result.stdout == "world flag= $POE_TEST_NAME\n"
    assert result.stderr == ""

    result = run_poe("show", cwd=project_path, env={"POE_TEST_NAME": "alice"})
    assert result.code == 0, result.capture
    assert result.stdout == "alice flag=--named $POE_TEST_NAME\n"
    assert result.stderr == ""


def test_default_value_in_task_env(temp_pyproject, run_poe):
    project_path = temp_pyproject("""
        [tool.poe.tasks.show]
        cmd = "poe_test_echo ${GREETING}"

        [tool.poe.tasks.show.env]
        GREETING = "${NAME:-stranger}"
        """)
    result = run_poe("show", cwd=project_path)
    assert result.code == 0
    assert result.stdout == "stranger\n"
    assert result.stderr == ""


def test_env_composition_with_default(temp_pyproject, run_poe):
    project_path = temp_pyproject("""
        [tool.poe.env]
        SCHEME = "${PROTOCOL:-https}"
        BASE_URL = "${SCHEME}://${HOST:-localhost}"

        [tool.poe.tasks.show]
        cmd = "poe_test_echo ${BASE_URL}"
        """)
    result = run_poe("show", cwd=project_path)
    assert result.code == 0
    assert result.stdout == "https://localhost\n"
    assert result.stderr == ""


def test_default_value_in_arg_default_overridden(temp_pyproject, run_poe):
    project_path = temp_pyproject("""
        [tool.poe.tasks.show]
        cmd = "poe_test_echo ${greeting}"
        args = [{ name = "greeting", default = "${SALUTATION:-hello}" }]
        """)
    result = run_poe("show", cwd=project_path, env={"SALUTATION": "howdy"})
    assert result.code == 0
    assert result.stdout == "howdy\n"
    assert result.stderr == ""


def test_default_value_in_sequence_item_env(temp_pyproject, run_poe):
    project_path = temp_pyproject("""
        [tool.poe.tasks.show]
        sequence = [
          { cmd = "poe_test_echo ${LABEL}", env = { LABEL = "${TAG:-latest}" } },
        ]
        """)
    result = run_poe("show", cwd=project_path)
    assert result.code == 0
    assert result.stdout == "latest\n"
    assert result.stderr == ""


VENV_BIN_DIR = str(Path(sys.executable).parent)


@pytest.mark.skipif(
    shutil.which("git", path=VENV_BIN_DIR) is not None,
    reason="git is installed alongside the python executable",
)
def test_git_vars_without_git_executable(temp_pyproject, run_poe):
    """
    If the git executable isn't available then POE_GIT_DIR and POE_GIT_ROOT resolve
    to empty values, just as when the project isn't inside a git repo.
    """
    project_path = temp_pyproject("""
        [tool.poe.tasks.show]
        cmd = "poe_test_echo dir=${GIT_DIR_VAL}. root=${GIT_ROOT_VAL}."
        env = { GIT_DIR_VAL = "${POE_GIT_DIR}", GIT_ROOT_VAL = "${POE_GIT_ROOT}" }
        """)
    result = run_poe("show", cwd=project_path, env={"PATH": VENV_BIN_DIR})
    assert result.code == 0
    assert result.stdout == "dir=. root=.\n"
    assert result.stderr == ""
