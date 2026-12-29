"""Tests for task grouping feature."""

import pytest

# -- Help output and heading precedence --


def test_groups_in_help_output(run_poe, temp_pyproject):
    """
    Tasks are listed under the heading of their group, after any ungrouped tasks. Tasks
    from an included config join the group of the same name in the project config, which
    also decides the heading.
    """
    project_path = temp_pyproject(
        """
        [tool.poe]
        include = "extra.toml"
        [tool.poe.tasks.build]
        help = "Build it"
        cmd = "poe_test_echo build"
        [tool.poe.groups.docker]
        heading = "Docker"
        [tool.poe.groups.docker.tasks.docker_start]
        help = "Start services"
        cmd = "poe_test_echo start"
        """
    )
    project_path.joinpath("extra.toml").write_text(
        """
        [tool.poe.groups.docker]
        heading = "Docker (Extra)"
        [tool.poe.groups.docker.tasks.docker_logs]
        help = "Show logs"
        cmd = "poe_test_echo logs"
        [tool.poe.groups.auth]
        heading = "Authentication"
        [tool.poe.groups.auth.tasks.login]
        help = "Log in"
        cmd = "poe_test_echo login"
        """
    )
    result = run_poe(cwd=project_path)
    assert result.code == 1
    assert result.capture.endswith(
        "Configured tasks:\n"
        "  build                 Build it\n"
        "\n"
        " Authentication\n"
        "  login                 Log in\n"
        "\n"
        " Docker\n"
        "  docker_start          Start services\n"
        "  docker_logs           Show logs\n"
        "\n\n"
    )


# -- Task execution (project and included groups) --


def test_task_execution_from_group(run_poe, projects):
    """Tasks defined in groups can be executed normally."""
    result = run_poe("check", cwd=projects["groups"])
    assert result.code == 0
    assert "Running mypy..." in result.capture


def test_included_group_task_execution(run_poe, projects):
    """Tasks from an included config's group can be executed."""
    result = run_poe("docker_logs", cwd=projects["groups"])
    assert result.code == 0
    assert "Showing logs..." in result.capture


# -- Executor resolution (inheritance, task/CLI override, cross-include precedence) --


def test_group_executor_inherited(run_poe, projects):
    """Task with no executor in a group with executor='simple' should use simple."""
    result = run_poe("group_show_env", cwd=projects["groups"])
    assert result.code == 0
    assert "POE_ACTIVE=simple" in result.stdout


def test_group_executor_inherited_fails_with_bad_config(run_poe, projects):
    """Task inheriting a virtualenv executor with a missing venv should fail."""
    result = run_poe("venv_group_task", cwd=projects["groups"])
    assert result.code == 1
    assert "nonexistent_venv" in result.capture


def test_group_executor_overridden_by_task(run_poe, projects):
    """Task-level executor overrides group-level executor."""
    result = run_poe("venv_group_task_override", cwd=projects["groups"])
    assert result.code == 0
    assert "override_works" in result.stdout


def test_group_executor_precedence_across_includes(run_poe, projects):
    """Project's group executor takes precedence over include's group executor."""
    # extra_tasks.toml redefines simple_group with a broken virtualenv executor,
    # but the project's executor = "simple" should win.
    result = run_poe("included_group_env", cwd=projects["groups"])
    assert result.code == 0
    assert "POE_ACTIVE=simple" in result.stdout


def test_group_executor_overridden_by_cli(run_poe, projects):
    """CLI --executor overrides group-level executor."""
    result = run_poe("--executor", "simple", "venv_group_task", cwd=projects["groups"])
    assert result.code == 0
    assert "should_not_run" in result.capture


# -- Invalid group config is reported cleanly --


@pytest.mark.parametrize("cli_args", [(), ("--help",), ("other",)])
def test_task_duplicated_in_group_is_reported(run_poe, temp_pyproject, cli_args):
    """
    A task name used both at top level and in a group gives a clean error.
    """
    project_path = temp_pyproject(
        """
        [tool.poe]
        executor = "simple"
        [tool.poe.tasks]
        test = "poe_test_echo top"
        other = "poe_test_echo other"
        [tool.poe.groups.testing.tasks]
        test = "poe_test_echo grouped"
        """
    )
    result = run_poe(*cli_args, cwd=project_path)
    assert "Configured tasks:" in result.capture
    if cli_args == ("--help",):
        # --help hides config errors, but must not crash
        assert result.code == 0
        return
    assert result.code == 1
    assert "Error: Config from" in result.capture
    assert (
        "contains task 'test' multiple times, including in group testing"
        in result.capture
    )


@pytest.mark.parametrize(
    ("option", "expected_error"),
    [
        ("heading", "Option 'groups.grp.heading' must have a value of type: str"),
        # the order of the types listed in this error isn't stable
        ("executor", "Option 'groups.grp.executor' must have a value of type: "),
    ],
)
@pytest.mark.parametrize("cli_args", [(), ("--help",), ("other",)])
def test_invalid_group_option_is_reported(
    run_poe, temp_pyproject, cli_args, option, expected_error
):
    """
    A group option with an invalid value gives a clean validation error.
    """
    project_path = temp_pyproject(
        f"""
        [tool.poe]
        executor = "simple"
        [tool.poe.tasks]
        other = "poe_test_echo other"
        [tool.poe.groups.grp]
        {option} = 5
        [tool.poe.groups.grp.tasks]
        grouped = "poe_test_echo grouped"
        """
    )
    result = run_poe(*cli_args, cwd=project_path)
    assert "Configured tasks:\n  other" in result.capture
    if cli_args == ("--help",):
        # --help hides config errors, but must not crash
        assert result.code == 0
        return
    assert result.code == 1
    assert f"Error: {expected_error}" in result.capture


def test_group_executor_string_in_included_file(run_poe, temp_pyproject):
    """
    A group executor given as a string in an included file is applied.
    """
    project_path = temp_pyproject(
        """
        [tool.poe]
        executor = { type = "virtualenv", location = "no_such_venv" }
        include = "included.toml"
        """
    )
    project_path.joinpath("included.toml").write_text(
        """
        [groups.grp]
        executor = "simple"
        [groups.grp.tasks]
        show-executor = "poe_test_env"
        """
    )
    result = run_poe("show-executor", cwd=project_path)
    assert result.code == 0, result.capture
    assert "POE_ACTIVE=simple\n" in result.stdout


@pytest.mark.parametrize(
    ("task_def", "output_prefix"),
    [
        pytest.param("[{ cmd = $CMD }]", "", id="sequence_item"),
        pytest.param(
            "{ parallel = [{ cmd = $CMD }] }", "composite[0] | ", id="parallel_item"
        ),
        pytest.param("[{ sequence = [{ cmd = $CMD }] }]", "", id="nested_sequence"),
        pytest.param("[[{ cmd = $CMD }]]", "composite[0][0] | ", id="nested_parallel"),
        pytest.param(
            '{ control = { cmd = "poe_test_echo a", executor = "simple" }, '
            'switch = [{ case = "a", cmd = $CMD }] }',
            "",
            id="switch_case",
        ),
        pytest.param(
            "{ control = { cmd = $CMD }, "
            'switch = [{ case = "active=simple", ref = "matched" }] }',
            "",
            id="switch_control",
        ),
    ],
)
def test_group_executor_applies_to_inline_subtasks(
    run_poe, temp_pyproject, task_def, output_prefix
):
    """
    A task defined inline within a task in a group uses the group's executor
    """
    task_def = task_def.replace("$CMD", '"poe_test_echo active=${POE_ACTIVE}"')
    project_path = temp_pyproject(
        f"""
        [tool.poe]
        executor = {{ type = "virtualenv", location = "no_such_venv" }}
        [tool.poe.groups.grp]
        executor = "simple"
        [tool.poe.groups.grp.tasks]
        composite = {task_def}
        matched = "poe_test_echo active=simple"
        """
    )
    result = run_poe("composite", cwd=project_path)
    assert result.code == 0, result.capture
    assert result.stdout == f"{output_prefix}active=simple\n"


def test_inline_subtask_executor_overrides_group_executor(run_poe, temp_pyproject):
    """
    A task defined inline within a task in a group can set its own executor
    """
    project_path = temp_pyproject(
        """
        [tool.poe.groups.grp]
        executor = { type = "virtualenv", location = "no_such_venv" }
        [tool.poe.groups.grp.tasks]
        [[tool.poe.groups.grp.tasks.composite.sequence]]
        cmd = "poe_test_echo active=${POE_ACTIVE}"
        executor = "simple"
        """
    )
    result = run_poe("composite", cwd=project_path)
    assert result.code == 0, result.capture
    assert result.stdout == "active=simple\n"


def test_referenced_subtask_uses_its_own_group_executor(run_poe, temp_pyproject):
    """
    A task referenced from a task in another group uses its own group's executor
    """
    project_path = temp_pyproject(
        """
        [tool.poe]
        executor = { type = "virtualenv", location = "no_such_venv" }
        [tool.poe.groups.grp]
        executor = "simple"
        [tool.poe.groups.grp.tasks]
        referenced = "poe_test_echo active=${POE_ACTIVE}"
        [tool.poe.groups.other]
        executor = { type = "virtualenv", location = "other_venv" }
        [tool.poe.groups.other.tasks]
        composite = ["referenced", { ref = "referenced" }]
        """
    )
    result = run_poe("composite", cwd=project_path)
    assert result.code == 0, result.capture
    assert result.stdout == "active=simple\nactive=simple\n"


def test_invalid_group_executor_in_included_file_is_reported(run_poe, temp_pyproject):
    """
    An invalid executor on a group from an included file is reported whichever task
    is run
    """
    project_path = temp_pyproject(
        """
        [tool.poe]
        executor = "simple"
        include = "included.toml"
        [tool.poe.tasks]
        ok = "poe_test_echo ok"
        """
    )
    project_path.joinpath("included.toml").write_text(
        """
        [groups.grp]
        executor = { type = "virtualenv", bogus = "x" }
        [groups.grp.tasks]
        grouped = "poe_test_echo grouped"
        """
    )
    result = run_poe("ok", cwd=project_path)
    assert result.code == 1
    assert (
        "Error: Invalid option 'groups.grp.executor': Unrecognized option 'bogus'"
    ) in result.capture
    assert result.stdout == ""


def test_referenced_ungrouped_subtask_uses_project_executor(run_poe, temp_pyproject):
    """
    A task outside any group that is referenced from a task in a group uses the
    project's executor, even when it's the default
    """
    project_path = temp_pyproject(
        """
        [tool.poe.tasks]
        outside = "poe_test_echo outside=${POE_ACTIVE}"
        [tool.poe.groups.grp]
        executor = { type = "virtualenv", location = "no_such_venv" }
        [tool.poe.groups.grp.tasks]
        composite = ["outside", { ref = "outside" }]
        """
    )
    result = run_poe("composite", cwd=project_path)
    assert result.code == 0, result.capture
    assert result.stdout.count("outside=") == 2
    assert "outside=virtualenv" not in result.stdout


def test_help_is_shown_with_an_invalid_group_executor(run_poe, temp_pyproject):
    """
    An invalid group executor doesn't stop --help from showing the tasks
    """
    project_path = temp_pyproject(
        """
        [tool.poe.tasks]
        ok = "poe_test_echo ok"
        [tool.poe.groups.grp]
        executor = { type = "nope" }
        [tool.poe.groups.grp.tasks]
        grouped = "poe_test_echo grouped"
        """
    )
    result = run_poe("--help", cwd=project_path)
    assert result.code == 0, result.capture
    assert "Configured tasks:\n  ok" in result.capture
    assert "grouped" in result.capture
    assert "Error:" not in result.capture


def test_executor_of_group_without_tasks_is_not_checked(run_poe, temp_pyproject):
    """
    A group without tasks has no use for its executor, so it isn't checked
    """
    project_path = temp_pyproject(
        """
        [tool.poe.tasks]
        ok = "poe_test_echo ok"
        [tool.poe.groups.grp]
        executor = { type = "nope" }
        """
    )
    result = run_poe("ok", cwd=project_path)
    assert result.code == 0, result.capture
    assert result.stdout == "ok\n"


def test_overridden_group_executor_in_included_file_is_not_checked(
    run_poe, temp_pyproject
):
    """
    A group's executor from an included file isn't used or checked when the project
    also defines that group
    """
    project_path = temp_pyproject(
        """
        [tool.poe]
        include = "included.toml"
        [tool.poe.groups.grp]
        executor = "simple"
        [tool.poe.groups.grp.tasks]
        ok = "poe_test_echo active=${POE_ACTIVE}"
        """
    )
    project_path.joinpath("included.toml").write_text(
        """
        [groups.grp]
        executor = { type = "nope" }
        [groups.grp.tasks]
        included = "poe_test_echo active=${POE_ACTIVE}"
        """
    )
    for task_name in ("ok", "included"):
        result = run_poe(task_name, cwd=project_path)
        assert result.code == 0, result.capture
        assert result.stdout == "active=simple\n"


def test_invalid_group_executor_is_reported_when_tasks_set_their_own_type(
    run_poe, temp_pyproject
):
    """
    A group's executor is checked even if every task in the group sets its own type
    """
    project_path = temp_pyproject(
        """
        [tool.poe.groups.grp]
        executor = { type = "virtualenv", bogus = "x" }
        [tool.poe.groups.grp.tasks]
        grouped = { cmd = "poe_test_echo grouped", executor = "simple" }
        """
    )
    result = run_poe("grouped", cwd=project_path)
    assert result.code == 1
    assert (
        "Error: Invalid option 'groups.grp.executor': Unrecognized option 'bogus'"
    ) in result.capture
    assert result.stdout == ""


def test_tasks_used_by_deps_and_uses_keep_their_own_group_executor(
    run_poe, temp_pyproject
):
    """
    Tasks run for deps or uses use their own group's executor, not the caller's
    """
    project_path = temp_pyproject(
        """
        [tool.poe]
        executor = { type = "virtualenv", location = "no_such_venv" }
        [tool.poe.groups.helpers]
        executor = "simple"
        [tool.poe.groups.helpers.tasks]
        _dep = "poe_test_echo dep=${POE_ACTIVE}"
        _load = "poe_test_echo ${POE_ACTIVE}"
        [tool.poe.groups.other]
        executor = { type = "virtualenv", location = "other_venv" }
        [tool.poe.groups.other.tasks.consumer]
        cmd = "poe_test_echo loaded=${LOADED}"
        deps = ["_dep"]
        uses = { LOADED = "_load" }
        executor = "simple"
        """
    )
    result = run_poe("consumer", cwd=project_path)
    assert result.code == 0, result.capture
    assert result.stdout == "dep=simple\nloaded=simple\n"
