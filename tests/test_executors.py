import sys
from pathlib import Path

import pytest

PY_V = f"{sys.version_info.major}.{sys.version_info.minor}"


@pytest.fixture(params=("use_venv", "use_virtualenv"), ids=("venv", "virtualenv"))
def venv_creator(request):
    return request.getfixturevalue(request.param)


def test_virtualenv_executor_fails_without_venv_dir(run_poe, projects):
    venv_path = projects["venv"].joinpath("myvenv")
    assert not venv_path.is_dir(), (
        f"This test requires the virtualenv not to already exist at {venv_path}!"
    )
    result = run_poe("show-env", project="venv")
    assert (
        f"Error: Could not find valid virtualenv at configured location: {venv_path}"
        in result.capture
    )
    assert result.stdout == ""
    assert result.stderr == ""


@pytest.mark.slow
def test_virtualenv_executor_activates_venv(run_poe_subproc, venv_creator, projects):
    venv_path = projects["venv"].joinpath("myvenv")
    with venv_creator(
        venv_path,
        ["./tests/fixtures/packages/poe_test_helpers"],
        require_empty=True,
    ):
        result = run_poe_subproc("show-env", project="venv")
        assert result.capture == "Poe => poe_test_env\n"
        assert f"VIRTUAL_ENV={venv_path}" in result.stdout
        assert result.stderr == ""


@pytest.mark.slow
def test_override_executor_config_on_task(run_poe_subproc, use_venv, projects):
    """
    Rely on task level config to correctly set the virtualenv location
    """
    venv_path = projects["venv"].joinpath("my_other_venv")
    with use_venv(venv_path, ["./tests/fixtures/packages/poe_test_helpers"]):
        result = run_poe_subproc("override-executor-on-task", project="venv")
        assert result.capture == "Poe => poe_test_env\n"
        assert f"VIRTUAL_ENV={venv_path}" in result.stdout
        assert result.stderr == ""


@pytest.mark.slow
def test_override_executor_config_on_cli(run_poe_subproc, use_venv, projects):
    """
    Rely on executor config override from the --executor-opt options to correctly set
    the virtualenv location
    """
    venv_path = projects["venv"].joinpath("my_other_venv")
    with use_venv(venv_path, ["./tests/fixtures/packages/poe_test_helpers"]):
        result = run_poe_subproc(
            "--executor-opt", f"location={venv_path}", "show-env", project="venv"
        )
        assert result.capture == "Poe => poe_test_env\n"
        assert f"VIRTUAL_ENV={venv_path}" in result.stdout
        assert result.stderr == ""


def test_override_executor_config(run_poe):
    """
    Rely on task level config to correctly set the virtualenv location
    """
    result = run_poe("override-executor", project="venv")
    assert result.capture == "Poe => poe_test_env\n"
    assert "POE_ACTIVE=simple" in result.stdout
    assert result.stderr == ""


def test_override_executor_with_cli(run_poe, projects):
    result = run_poe("-e", "simple", "show-env", project="venv")
    assert result.capture == "Poe => poe_test_env\n"
    assert "POE_ACTIVE=simple" in result.stdout
    assert result.stderr == ""


@pytest.mark.slow
def test_virtualenv_executor_provides_access_to_venv_content(
    run_poe_subproc, use_venv, projects
):
    # Create a venv containing our special test package
    venv_path = projects["venv"].joinpath("myvenv")
    with use_venv(
        venv_path,
        ("./tests/fixtures/packages/poe_test_package",),
        require_empty=True,
    ):
        # binaries from the venv are directly callable
        result = run_poe_subproc("show-version", project="venv")
        assert result.capture == "Poe => test_print_version\n"
        assert "Poe test package 0.0.99" in result.stdout
        assert result.stderr == ""

        # python packages from the venv are importable
        result = run_poe_subproc("test-package-version", project="venv")
        assert result.capture == "Poe => test-package-version\n"
        assert result.stdout == "0.0.99\n"
        assert result.stderr == ""

        # binaries from the venv are on the path
        result = run_poe_subproc("test-package-exec-version", project="venv")
        assert result.capture == "Poe => test-package-exec-version\n"
        assert "Poe test package 0.0.99" in result.stdout
        assert result.stderr == ""


@pytest.mark.slow
def test_detect_venv(
    projects,
    run_poe_subproc,
    install_into_virtualenv,
    venv_creator,
    is_windows,
):
    """
    If no executor is specified and no poetry config is present but a local venv is
    found then use it!
    """
    venv_path = projects["simple"].joinpath("venv")
    with venv_creator(venv_path, require_empty=True):
        result = run_poe_subproc("detect_poe_test_package", project="simple")
        assert result.capture == "Poe => detect_poe_test_package\n"
        assert result.stdout == "No poe_test_package found\n"
        assert result.stderr == ""

        # if we install poe_test_package into this virtualenv then we should get a
        # different result
        install_into_virtualenv(
            venv_path, ("./tests/fixtures/packages/poe_test_package",)
        )
        result = run_poe_subproc("detect_poe_test_package", project="simple")
        assert result.capture == "Poe => detect_poe_test_package\n"
        assert result.stdout.startswith("poe_test_package found at ")
        if is_windows:
            assert result.stdout.endswith(
                (
                    "\\tests\\fixtures\\simple_project\\venv\\lib\\site-packages"
                    "\\poe_test_package\\__init__.py\n",
                    # Lib has a captital with python >=11
                    "\\tests\\fixtures\\simple_project\\venv\\Lib\\site-packages"
                    "\\poe_test_package\\__init__.py\n",
                )
            )
        else:
            assert result.stdout.endswith(
                f"/tests/fixtures/simple_project/venv/lib/python{PY_V}"
                "/site-packages/poe_test_package/__init__.py\n"
            )
        assert result.stderr == ""


def test_simple_executor(run_poe):
    """
    The task should execute but not find poe_test_package from a local venv
    """
    result = run_poe("detect_poe_test_package", project="simple")
    assert result.capture == "Poe => detect_poe_test_package\n"
    assert result.stdout == "No poe_test_package found\n" or not result.stdout.endswith(
        f"/tests/fixtures/simple_project/venv/lib/python{PY_V}/site-packages/poe_test_package/__init__.py\n"
    )
    assert result.stderr == ""


def test_override_executor_skips_missing_virtualenv_when_forced_simple(
    run_poe, projects
):
    """
    Forcing the simple executor should bypass a broken project-level virtualenv
    configuration.
    """
    venv_path = projects["venv"].joinpath("myvenv")
    assert not venv_path.is_dir(), (
        f"This test requires the virtualenv not to already exist at {venv_path}!"
    )
    result = run_poe("--executor", "simple", "show-env", project="venv")
    assert (
        f"Error: Could not find valid virtualenv at configured location: {venv_path}"
        not in result.capture
    )
    assert result.stderr == ""


@pytest.mark.slow
def test_override_executor_skips_existing_virtualenv_when_forced_simple(
    run_poe_subproc, use_virtualenv, projects
):
    """
    Forcing the simple executor should ignore an otherwise valid virtualenv.
    """
    venv_path = projects["venv"].joinpath("myvenv")
    with use_virtualenv(
        venv_path,
        ["./tests/fixtures/packages/poe_test_helpers"],
        require_empty=True,
    ):
        result = run_poe_subproc("-e", "simple", "show-env", project="venv")
        assert result.capture == "Poe => poe_test_env\n"
        assert f"VIRTUAL_ENV={venv_path}" not in result.stdout
        assert result.stderr == ""


def test_poetry_executor_without_poetry_installed(run_poe, tmp_path):
    """
    Forcing the poetry executor when poetry is not available gives a clear error
    """
    result = run_poe(
        "-e",
        "poetry",
        "show-env",
        project="simple_executor",
        env={"PATH": str(tmp_path)},
    )
    assert result.code == 1
    assert result.capture.startswith(
        "Poe => poe_test_env\n"
        "Error: executable 'poetry' could not be found, but is required by the "
        "poetry executor\n"
        # the rest of the cause is platform specific
        "     | From: FileNotFoundError(2, "
    )
    assert result.stdout == ""
    assert result.stderr == ""


def test_global_executor_config(run_poe):
    """
    Rely on global config to correctly
    """
    result = run_poe("show-env", project="simple_executor")
    assert result.capture == "Poe => poe_test_env\n"
    assert "POE_ACTIVE=simple" in result.stdout
    assert result.stderr == ""


def test_global_executor_config_rejects_unknown_keys(temp_pyproject, run_poe):
    """
    Unknown keys in tool.poe.executor must be rejected by validate_config at
    config-parse time (regression test for #390).

    Before the fix, validate_config silently accepted the bogus key (the
    generator returned by ExecutorOptions.parse was never iterated) and the
    error only surfaced later — wrapped — when PoeExecutor.get() finally
    consumed the generator. The cleaner unwrapped error message confirms
    validate_config itself raised.
    """
    project_path = temp_pyproject("""
            [tool.poe.executor]
            type = "simple"
            extra_bogus = "should be rejected"

            [tool.poe.tasks]
            greet = "poe_test_echo hi"
        """)
    result = run_poe("-d", "greet", cwd=project_path)
    assert result.code == 1
    assert "Error: Unrecognized option 'extra_bogus'" in result.capture
    # The wrapped form would be "Couldn't parse executor options …" — that
    # would mean PoeExecutor.get() caught it instead of validate_config.
    assert "Couldn't parse executor options" not in result.capture
    assert result.stdout == ""


def test_global_executor_config_rejects_wrong_value_type(temp_pyproject, run_poe):
    """
    The same generator-not-consumed bug that hid unknown keys also hid the
    per-field value_type.validate(...) checks inside PoeOptions.parse. This
    locks in that value-type errors on executor configs surface from
    validate_config too (companion to #390).

    Uses a bool value for `location` — accepted by the outer ConfigOptions
    schema (which allows str/list[str]/bool for executor option values) but
    invalid against the inner virtualenv ExecutorOptions schema (str | None).
    Without the fix, the inner check is skipped and the error never surfaces.
    """
    project_path = temp_pyproject("""
            [tool.poe.executor]
            type = "virtualenv"
            location = true

            [tool.poe.tasks]
            greet = "poe_test_echo hi"
        """)
    result = run_poe("-d", "greet", cwd=project_path)
    assert result.code == 1
    assert "Option 'location' must have a value of type" in result.capture
    assert "Couldn't parse executor options" not in result.capture
    assert result.stdout == ""


def test_global_executor_config_rejects_non_string_type(temp_pyproject, run_poe):
    """
    A project executor type that isn't a string is reported, rather than crashing
    """
    project_path = temp_pyproject("""
            [tool.poe]
            executor = { type = ["simple"] }

            [tool.poe.tasks]
            greet = "poe_test_echo hi"
        """)
    result = run_poe("greet", cwd=project_path)
    assert result.code == 1
    assert (
        "Error: Invalid global option 'executor.type'\n"
        "     | Option 'type' must have a value of type: str\n"
    ) in result.capture
    assert result.stdout == ""


@pytest.mark.parametrize(
    ("project_executor", "task_def", "expected_error"),
    [
        pytest.param(
            '"simple"',
            'executor = { type = "nope" }',
            "Unknown executor type: 'nope'",
            id="unknown_type",
        ),
        pytest.param(
            '"simple"',
            'executor = "nope"',
            "Unknown executor type: 'nope'",
            id="unknown_type_string",
        ),
        pytest.param(
            '"simple"',
            'executor = { type = "auto", location = "venv" }',
            "Unexpected keys for executor config: {'location'}",
            id="auto_with_options",
        ),
        pytest.param(
            '"simple"',
            'executor = { type = ["simple"] }',
            "Option 'type' must have a value of type: str",
            id="non_string_type",
        ),
        pytest.param(
            '"simple"',
            'executor = ""',
            "Unknown executor type: ''",
            id="empty_type_string",
        ),
        pytest.param(
            '"simple"',
            'executor = { type = "virtualenv", bogus = "x" }',
            "Unrecognized option 'bogus'",
            id="unknown_option",
        ),
        pytest.param(
            '"simple"',
            'executor = { type = "virtualenv", location = true }',
            "Option 'location' must have a value of type",
            id="wrong_value_type",
        ),
        pytest.param(
            '"simple"',
            'executor = { bogus = "x" }',
            "Unrecognized option 'bogus'",
            id="untyped_unknown_option",
        ),
        pytest.param(
            '"auto"',
            'executor = { isolated = "yes" }',
            "Option 'isolated' must have a value of type: bool",
            id="untyped_wrong_value_type",
        ),
    ],
)
def test_task_executor_config_is_validated_when_running_another_task(
    temp_pyproject, run_poe, project_executor, task_def, expected_error
):
    """
    An invalid executor config on a task is reported whichever task is run
    """
    project_path = temp_pyproject(f"""
        [tool.poe]
        executor = {project_executor}

        [tool.poe.tasks.ok]
        cmd = "poe_test_echo ok"
        executor = "simple"

        [tool.poe.tasks.bad]
        cmd = "poe_test_echo bad"
        {task_def}
        """)
    result = run_poe("ok", cwd=project_path)
    assert result.code == 1
    assert (
        f"Error: Invalid task 'bad'\n     | Invalid option 'executor': {expected_error}"
    ) in result.capture
    assert result.stdout == ""


def test_inline_subtask_executor_config_is_validated_when_running_another_task(
    temp_pyproject, run_poe
):
    """
    An invalid executor config on an inline subtask is reported whichever task is
    run
    """
    project_path = temp_pyproject("""
        [tool.poe.tasks]
        ok = "poe_test_echo ok"
        composite = [{ cmd = "poe_test_echo x", executor = { type = "nope" } }]
        """)
    result = run_poe("ok", cwd=project_path)
    assert result.code == 1
    assert (
        "Error: Invalid task 'composite'\n"
        "     | Failed to interpret subtask #0 in sequence\n"
        "     | From: ConfigValidationError(\"Invalid option 'executor': Unknown "
        "executor type: 'nope'\")\n"
    ) in result.capture
    assert result.stdout == ""


@pytest.mark.parametrize(
    ("group_executor", "expected_error"),
    [
        pytest.param(
            '{ type = "nope" }', "Unknown executor type: 'nope'", id="unknown_type"
        ),
        pytest.param(
            '"nope"', "Unknown executor type: 'nope'", id="unknown_type_string"
        ),
        pytest.param(
            '{ type = "auto", location = "venv" }',
            "Unexpected keys for executor config: {'location'}",
            id="auto_with_options",
        ),
        pytest.param(
            "{ type = [] }",
            "Option 'type' must have a value of type: str",
            id="non_string_type",
        ),
        pytest.param(
            '{ type = "virtualenv", bogus = "x" }',
            "Unrecognized option 'bogus'",
            id="unknown_option",
        ),
        pytest.param(
            '{ bogus = "x" }',
            "Unrecognized option 'bogus'",
            id="untyped_unknown_option",
        ),
    ],
)
def test_group_executor_config_is_validated_when_running_another_task(
    temp_pyproject, run_poe, group_executor, expected_error
):
    """
    An invalid executor config on a group is reported whichever task is run
    """
    project_path = temp_pyproject(f"""
        [tool.poe]
        executor = "simple"

        [tool.poe.tasks]
        ok = "poe_test_echo ok"

        [tool.poe.groups.grp]
        executor = {group_executor}

        [tool.poe.groups.grp.tasks]
        grouped = "poe_test_echo grouped"
        """)
    result = run_poe("ok", cwd=project_path)
    assert result.code == 1
    assert (
        f"Error: Invalid option 'groups.grp.executor': {expected_error}"
    ) in result.capture
    assert result.stdout == ""


@pytest.mark.parametrize("project_executor", ["auto", "simple"])
def test_valid_task_and_group_executor_configs_are_accepted(
    temp_pyproject, run_poe, project_executor
):
    """
    Executor configs that some executor type accepts don't stop another task from
    running, since a config without a type extends whichever type the task resolves
    to when it runs
    """
    project_path = temp_pyproject(f"""
        [tool.poe]
        executor = "{project_executor}"

        [tool.poe.tasks]
        ok = {{ cmd = "poe_test_echo ok", executor = "simple" }}
        untyped_venv = {{ cmd = "poe_test_echo x", executor = {{ location = "venv" }} }}
        untyped_uv = {{ cmd = "poe_test_echo x", executor = {{ isolated = true }} }}
        uv = {{ cmd = "poe_test_echo x", executor = {{ type = "uv", python = "3" }} }}

        [tool.poe.groups.venvs]
        executor = {{ type = "virtualenv", location = "no_such_venv" }}

        [tool.poe.groups.venvs.tasks]
        in_group = {{ cmd = "poe_test_echo x", executor = {{ location = "venv" }} }}

        [tool.poe.groups.untyped]
        executor = {{ location = "venv" }}

        [tool.poe.groups.untyped.tasks]
        untyped_group = {{ cmd = "poe_test_echo x", executor = "virtualenv" }}
        """)
    result = run_poe("ok", cwd=project_path)
    assert result.code == 0, result.capture
    assert result.stdout == "ok\n"


@pytest.mark.parametrize(
    ("cli_args", "config", "ignored_from"),
    [
        pytest.param(
            ("-e", "simple"),
            """
            [tool.poe.tasks.show]
            cmd = "poe_test_echo active=${POE_ACTIVE}"
            executor = { location = "venv" }
            """,
            "task 'show', since executor type 'simple' (set by --executor)",
            id="cli_type",
        ),
        pytest.param(
            (),
            """
            [tool.poe.groups.grp]
            executor = { location = "venv" }
            [tool.poe.groups.grp.tasks.show]
            cmd = "poe_test_echo active=${POE_ACTIVE}"
            executor = "simple"
            """,
            "group 'grp', since executor type 'simple' (set by task 'show')",
            id="task_type",
        ),
    ],
)
def test_untyped_executor_options_are_ignored_when_type_is_overridden(
    temp_pyproject, run_poe, cli_args, config, ignored_from
):
    """
    Executor options without a type that the type chosen by a more specific level
    doesn't take are ignored, and reported in verbose output
    """
    project_path = temp_pyproject(
        """
        [tool.poe]
        executor = { type = "virtualenv", location = "no_such_venv" }
        """
        + config
    )
    result = run_poe("-v", *cli_args, "show", cwd=project_path)
    assert result.code == 0, result.capture
    assert result.stdout == "active=simple\n"
    assert f" . Ignoring executor option 'location' from {ignored_from}" in (
        result.capture
    )


def test_untyped_executor_options_extend_a_type_chosen_on_the_cli(
    temp_pyproject, run_poe
):
    """
    Executor options without a type that the type chosen with --executor takes are
    kept and used
    """
    project_path = temp_pyproject("""
        [tool.poe]
        executor = "simple"

        [tool.poe.tasks.show]
        cmd = "poe_test_echo x"
        executor = { location = "custom_venv" }
        """)
    result = run_poe("-e", "virtualenv", "show", cwd=project_path)
    assert result.code == 1
    error_line = next(
        line for line in result.capture.splitlines() if line.startswith("Error: ")
    )
    assert error_line.startswith(
        "Error: Could not find valid virtualenv at configured location: "
    )
    assert error_line.endswith("custom_venv")
    assert result.stdout == ""


@pytest.mark.parametrize(
    ("cli_args", "config", "expected_error"),
    [
        pytest.param(
            (),
            """
            [tool.poe.tasks.show]
            cmd = "poe_test_echo x"
            executor = { isolated = true }
            """,
            "Invalid executor config from task 'show' for executor type 'simple' "
            "(chosen by auto): Unrecognized option 'isolated'",
            id="auto_chosen_type",
        ),
        pytest.param(
            ("-e", "auto"),
            """
            [tool.poe.tasks.show]
            cmd = "poe_test_echo x"
            executor = { isolated = true }
            """,
            "Invalid executor config from task 'show' for executor type 'simple' "
            "(chosen by auto): Unrecognized option 'isolated'",
            id="cli_auto_type",
        ),
        pytest.param(
            (),
            """
            [tool.poe.groups.grp]
            executor = "simple"
            [tool.poe.groups.grp.tasks.show]
            cmd = "poe_test_echo x"
            executor = { location = "venv" }
            """,
            "Invalid executor config from task 'show' for executor type 'simple' "
            "(set by group 'grp'): Unrecognized option 'location'",
            id="inherited_type",
        ),
        pytest.param(
            ("-X", "bogus=1"),
            """
            [tool.poe.tasks.show]
            cmd = "poe_test_echo x"
            executor = "simple"
            """,
            "Invalid executor config from --executor-opt for executor type 'simple' "
            "(set by task 'show'): Unrecognized option 'bogus'",
            id="cli_option",
        ),
    ],
)
def test_inapplicable_executor_option_error_names_its_source(
    temp_pyproject, run_poe, cli_args, config, expected_error
):
    """
    An executor option that the task's executor type doesn't take is reported with
    where it came from and how the type was chosen
    """
    project_path = temp_pyproject(config)
    result = run_poe(*cli_args, "show", cwd=project_path)
    assert result.code == 1
    assert f"Error: {expected_error}\n" in result.capture
    assert result.stdout == ""


def _make_shell_script(bin_dir: Path, name: str, content: str) -> Path:
    """
    Create an executable posix shell script with the given content
    """
    bin_dir.mkdir(parents=True, exist_ok=True)
    executable = bin_dir / name
    executable.write_text(f"#!/bin/sh\n{content}\n")
    executable.chmod(0o755)
    return executable


@pytest.mark.skipif(sys.platform == "win32", reason="Uses a posix shell script")
def test_executables_resolve_from_task_path(run_poe, temp_pyproject, tmp_path):
    """
    Executables are resolved against the PATH of the task env, so a task can
    shadow executables that are also available on poe's own PATH
    """
    shadow_bin = tmp_path / "shadow_bin"
    _make_shell_script(shadow_bin, "poe_test_echo", 'echo shadowed "$@"')
    _make_shell_script(
        shadow_bin, "python", f'SHADOW_PYTHON=yes exec "{sys.executable}" "$@"'
    )
    project_path = temp_pyproject(f"""
            [tool.poe]
            executor = "simple"
            env = {{ PATH = "{shadow_bin.as_posix()}:${{PATH}}" }}

            [tool.poe.tasks.echo]
            cmd = "poe_test_echo hi"

            [tool.poe.tasks.which-python]
            expr = "os.environ.get('SHADOW_PYTHON')"
            imports = ["os"]
        """)

    result = run_poe("echo", cwd=project_path)
    assert result.capture == "Poe => poe_test_echo hi\n"
    assert result.stdout == "shadowed hi\n"
    assert result.stderr == ""

    result = run_poe("which-python", cwd=project_path)
    assert result.stdout == "yes\n"
    assert result.stderr == ""


@pytest.mark.skipif(sys.platform == "win32", reason="Windows also searches poe's PATH")
def test_executables_are_not_found_outside_a_replaced_task_path(
    run_poe, temp_pyproject, tmp_path
):
    """
    A task that replaces PATH must include the directory of the executables it runs,
    since poe doesn't fall back to its own PATH
    """
    task_bin = tmp_path / "task_bin"
    task_bin.mkdir()
    project_path = temp_pyproject(f"""
            [tool.poe.tasks.echo]
            cmd = "poe_test_echo hi"
            executor = "simple"
            env = {{ PATH = "{task_bin.as_posix()}" }}
        """)
    result = run_poe("echo", cwd=project_path)
    assert result.code == 1
    assert "Error: executable 'poe_test_echo' could not be found" in result.capture
