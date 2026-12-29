import os
from io import StringIO

import pytest

from poethepoet.app import PoeThePoet
from poethepoet.config import PoeConfig


def test_customize_program_name(run_poe, projects):
    result = run_poe(program_name="boop")
    assert "Usage:\n  boop [global options] task" in result.capture
    assert result.stdout == ""
    assert result.stderr == ""


def test_bad_args_doc_with_custom_program_name(run_poe, projects):
    result = run_poe("async-task", "--fail", program_name="boop", project="scripts")
    assert result.code == 1
    assert result.stdout == ""
    assert result.stderr == ""
    assert result.capture == (
        "usage: boop async-task [--a A] [--b B]\n"
        "boop async-task: error: unrecognized arguments: --fail\n"
        "Error: Invalid arguments for task 'async-task'\n"
    )


def test_customize_config_name(run_poe, projects):
    result = run_poe("hello", config_name="tasks.toml", project="custom_config")
    assert result.capture == "Poe => poe_test_echo hello from tasks.toml\n"
    assert result.stdout == "hello from tasks.toml\n"
    assert result.stderr == ""


def test_customize_config_name_with_json(run_poe, projects):
    result = run_poe("hello", config_name="tasks.json", project="custom_config")
    assert result.capture == "Poe => poe_test_echo hello from tasks.json\n"
    assert result.stdout == "hello from tasks.json\n"
    assert result.stderr == ""

    result = run_poe(
        "-C",
        str(projects["custom_config"]),
        "hello",
        config_name="tasks.json",
    )
    assert result.capture == "Poe => poe_test_echo hello from tasks.json\n"
    assert result.stdout == "hello from tasks.json\n"
    assert result.stderr == ""


@pytest.fixture
def library_project(temp_pyproject):
    return temp_pyproject("""
        [tool.poe]
        executor = "simple"
        [tool.poe.tasks]
        show-env = "poe_test_env"
        """)


def test_env_param_is_used_instead_of_os_environ(library_project, monkeypatch, capfd):
    env = {**os.environ, "FROM_ENV_PARAM": "yes"}
    monkeypatch.setenv("FROM_OS_ENVIRON", "yes")

    app = PoeThePoet(cwd=library_project, output=StringIO(), env=env)
    assert app(cli_args=["show-env"]) == 0
    task_env = capfd.readouterr().out.splitlines()
    assert "FROM_ENV_PARAM=yes" in task_env
    assert "FROM_OS_ENVIRON=yes" not in task_env


def test_config_param_as_poe_config(library_project, projects, capfd):
    app = PoeThePoet(
        cwd=projects["example"],
        config=PoeConfig(cwd=library_project),
        output=StringIO(),
    )
    assert app(cli_args=["show-env"]) == 0
    assert f"POE_ROOT={library_project}" in capfd.readouterr().out.splitlines()


def test_poetry_env_path_param(library_project, tmp_path, capfd):
    """
    The poetry executor uses the given virtualenv without having to ask poetry for it
    """
    venv_path = str(tmp_path / "poetry_venv")
    app = PoeThePoet(cwd=library_project, output=StringIO(), poetry_env_path=venv_path)
    assert app(cli_args=["-e", "poetry", "show-env"]) == 0
    assert f"VIRTUAL_ENV={venv_path}" in capfd.readouterr().out.splitlines()


def test_suppress_args_param(library_project):
    output = StringIO()
    app = PoeThePoet(cwd=library_project, output=output, suppress_args=["ansi"])
    app(cli_args=["--help"])
    assert "--ansi" not in output.getvalue()
    assert "--version" in output.getvalue()
