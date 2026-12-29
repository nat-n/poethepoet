"""
Tests for which executor and which virtualenv poe picks for a project.

Nothing needs to be installed, because these use stand-ins for uv, poetry and
virtualenvs.
"""

import os
import subprocess
import sys
from pathlib import Path

import pytest


def _make_tool(bin_dir: Path, name: str, is_windows: bool):
    """
    Create an executable that does nothing
    """
    if is_windows:
        bin_dir.joinpath(f"{name}.bat").write_text("@echo off\r\n")
    else:
        tool_path = bin_dir / name
        tool_path.write_text("#!/bin/sh\n")
        tool_path.chmod(0o755)


def _make_virtualenv(location: Path, is_windows: bool) -> Path:
    """
    Create just enough of a virtualenv for poe to accept it, and return its bin dir
    """
    bin_dir = location / ("Scripts" if is_windows else "bin")
    bin_dir.mkdir(parents=True)
    bin_dir.joinpath("activate").touch()
    bin_dir.joinpath("python.exe" if is_windows else "python").touch()
    lib_dir = location / ("Lib" if is_windows else f"lib/python3.{sys.version_info[1]}")
    lib_dir.joinpath("site-packages").mkdir(parents=True)
    return bin_dir


UV_TABLE = "[tool.uv]"
POETRY_TABLE = "[tool.poetry]"
POETRY_BACKEND = '[build-system]\nbuild-backend = "poetry.core.masonry.api"'


@pytest.mark.parametrize(
    ("project_config", "lockfile", "tools", "expected_executor"),
    [
        pytest.param(UV_TABLE, None, ["uv"], "uv", id="uv_table"),
        pytest.param("", "uv.lock", ["uv"], "uv", id="uv_lock"),
        pytest.param(POETRY_TABLE, None, ["poetry"], "poetry", id="poetry_table"),
        pytest.param(POETRY_BACKEND, None, ["poetry"], "poetry", id="poetry_backend"),
        pytest.param("", "poetry.lock", ["poetry"], "poetry", id="poetry_lock"),
        pytest.param(
            f"{POETRY_TABLE}\n{UV_TABLE}",
            None,
            ["poetry", "uv"],
            "poetry",
            id="poetry_before_uv",
        ),
        pytest.param(
            f"{POETRY_TABLE}\n{UV_TABLE}", None, ["uv"], "uv", id="poetry_not_installed"
        ),
        pytest.param(UV_TABLE, None, ["poetry"], "simple", id="uv_not_installed"),
        pytest.param("", None, ["poetry", "uv"], "simple", id="unmanaged_project"),
    ],
)
def test_auto_executor_matches_project(
    run_poe,
    temp_pyproject,
    tmp_path,
    is_windows,
    project_config,
    lockfile,
    tools,
    expected_executor,
):
    """
    By default poe detects how the project is managed, and skips tools that are not
    installed
    """
    project_path = temp_pyproject(
        f"{project_config}\n"
        "[tool.poe.tasks]\n"
        'which-executor = "poe_test_echo ${POE_ACTIVE}"\n'
    )
    if lockfile:
        project_path.joinpath(lockfile).touch()
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for tool in tools:
        _make_tool(bin_dir, tool, is_windows)

    result = run_poe(
        "-d", "which-executor", cwd=project_path, env={"PATH": str(bin_dir)}
    )
    assert result.capture == f"Poe => poe_test_echo {expected_executor}\n"
    assert result.code == 0


@pytest.mark.parametrize(
    ("venv_names", "expected_venv"),
    [(["venv"], "venv"), ([".venv"], ".venv"), (["venv", ".venv"], "venv")],
    ids=["venv", "dot_venv", "both"],
)
def test_virtualenv_detected_in_project_dir(
    run_poe, temp_pyproject, is_windows, venv_names, expected_venv
):
    """
    A project that isn't managed by poetry or uv uses ./venv or else ./.venv
    """
    project_path = temp_pyproject("""
        [tool.poe.tasks]
        show-env = "poe_test_env"
        """)
    bin_dirs = {
        venv_name: _make_virtualenv(project_path / venv_name, is_windows)
        for venv_name in venv_names
    }

    result = run_poe("show-env", cwd=project_path)
    assert result.code == 0
    assert "POE_ACTIVE=virtualenv" in result.output_lines
    assert f"VIRTUAL_ENV={project_path / expected_venv}" in result.output_lines
    assert f"\nPATH={bin_dirs[expected_venv]}{os.pathsep}" in result.stdout


def test_virtualenv_executor_without_any_virtualenv(run_poe, temp_pyproject):
    """
    The error names both of the locations that are searched by default
    """
    project_path = temp_pyproject("""
        [tool.poe]
        executor = "virtualenv"

        [tool.poe.tasks]
        show-env = "poe_test_env"
        """)
    result = run_poe("show-env", cwd=project_path)
    assert result.code == 1
    assert (
        "Error: Could not find valid virtualenv at either of: "
        f"{project_path / 'venv'} or {project_path / '.venv'}.\n"
    ) in result.capture


def test_virtualenv_location_relative_to_git_repo(run_poe, tmp_path, is_windows):
    """
    Projects in a monorepo can share a virtualenv from the root of the repo
    """
    subprocess.run(["git", "init", "--quiet", str(tmp_path)], check=True)
    shared_venv = tmp_path / "shared_venv"
    _make_virtualenv(shared_venv, is_windows)
    project_path = tmp_path / "packages" / "app"
    project_path.mkdir(parents=True)
    project_path.joinpath("pyproject.toml").write_text("""
        [tool.poe.executor]
        type = "virtualenv"
        location = "${POE_GIT_DIR}/shared_venv"

        [tool.poe.tasks]
        show-env = "poe_test_env"
        """)

    result = run_poe("show-env", cwd=project_path)
    assert result.code == 0
    assert f"VIRTUAL_ENV={shared_venv}" in result.output_lines
