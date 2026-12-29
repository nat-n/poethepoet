"""
Tests for the poetry executor, with a script standing in for the poetry cli.
"""

import os
import sys

import pytest

pytestmark = pytest.mark.skipif(
    sys.platform == "win32", reason="Uses a posix shell script"
)

ENV_INFO_CALL = "--no-plugins env info -p"


@pytest.fixture
def poetry_project(temp_pyproject):
    return temp_pyproject("""
        [tool.poe]
        executor = "poetry"

        [tool.poe.tasks]
        show-env = "poe_test_env"
        show-env-twice = ["show-env", "show-env"]
        missing = "no_such_binary_for_poe_tests"
        """)


class MockPoetry:
    """
    A stand-in for the poetry cli that reports the given virtualenv, unless another one
    is active, and records how it's called.
    """

    def __init__(self, bin_dir):
        self._calls_path = bin_dir / "calls.txt"
        self._bin_dir = bin_dir
        executable = bin_dir / "poetry"
        executable.write_text(
            f"""#!/bin/sh
            echo "$@" >> "{self._calls_path}"
            if [ "$2" = "env" ]; then
                echo "${{VIRTUAL_ENV:-$MOCK_POETRY_VENV}}"
            else
                shift 2
                IN_POETRY_RUN=yes exec "$@"
            fi
            """
        )
        executable.chmod(0o755)

    def env(self, virtualenv="", **extra_vars):
        """
        Get the env vars for running poe with this version of poetry
        """
        return {
            "PATH": f"{self._bin_dir}{os.pathsep}{os.environ['PATH']}",
            "MOCK_POETRY_VENV": str(virtualenv),
            **extra_vars,
        }

    @property
    def calls(self):
        return self._calls_path.read_text().splitlines()


@pytest.fixture
def mock_poetry(tmp_path):
    bin_dir = tmp_path / "mock_poetry"
    bin_dir.mkdir()
    return MockPoetry(bin_dir)


def test_runs_tasks_in_the_virtualenv_from_poetry(
    run_poe, poetry_project, mock_poetry, tmp_path
):
    """
    The virtualenv that poetry reports for the project is used even if another one is
    active. Calling poetry is slow so that only happens once.
    """
    poetry_venv = tmp_path / "poetry_venv"
    env = mock_poetry.env(poetry_venv, VIRTUAL_ENV=str(tmp_path / "active_venv"))
    result = run_poe("show-env-twice", cwd=poetry_project, env=env)
    assert result.code == 0
    assert result.output_lines.count(f"VIRTUAL_ENV={poetry_venv}") == 2
    assert result.output_lines.count("POE_ACTIVE=poetry") == 2
    assert f"\nPATH={poetry_venv}/bin{os.pathsep}" in result.stdout
    assert mock_poetry.calls == [ENV_INFO_CALL]


def test_uses_poetry_run_without_a_virtualenv(run_poe, poetry_project, mock_poetry):
    """
    If the project has no virtualenv yet then `poetry run` creates one
    """
    result = run_poe("show-env", cwd=poetry_project, env=mock_poetry.env())
    assert result.code == 0
    assert "IN_POETRY_RUN=yes" in result.output_lines
    assert mock_poetry.calls == [ENV_INFO_CALL, "--no-plugins run poe_test_env"]


def test_runs_tasks_directly_if_poetry_creates_no_virtualenvs(
    run_poe, poetry_project, mock_poetry
):
    env = mock_poetry.env(POETRY_VIRTUALENVS_CREATE="false")
    result = run_poe("show-env", cwd=poetry_project, env=env)
    assert result.code == 0
    assert "POE_ACTIVE=poetry" in result.output_lines
    assert mock_poetry.calls == [ENV_INFO_CALL]


def test_missing_executable_error_names_the_virtualenv(
    run_poe, poetry_project, mock_poetry, tmp_path
):
    poetry_venv = tmp_path / "poetry_venv"
    result = run_poe("missing", cwd=poetry_project, env=mock_poetry.env(poetry_venv))
    assert result.code == 1
    assert (
        "Error: executable 'no_such_binary_for_poe_tests' could not be found using "
        f"virtualenv '{poetry_venv}'\n"
    ) in result.capture
