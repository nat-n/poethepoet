import pytest


@pytest.fixture
def generate_pyproject(temp_pyproject):
    def generator(project_verbosity=0, task_verbosity=0):
        def inline_task(inline_verbosity: int) -> str:
            return (
                '{ cmd = "poe_test_echo inline_task '
                + str(inline_verbosity)
                + ' ${POE_VERBOSITY}", verbosity = '
                + str(inline_verbosity)
                + " }"
            )

        project_tmpl = f"""
        [tool.poe]
        verbosity = {project_verbosity}

        [tool.poe.tasks.default_task]
        cmd = '''
            poe_test_echo "cmd task inheriting default verbosity {project_verbosity} $POE_VERBOSITY"
        '''

        [tool.poe.tasks.override_task]
        cmd = '''poe_test_echo "cmd task with verbosity {task_verbosity} $POE_VERBOSITY"'''
        verbosity = {task_verbosity}

        [tool.poe.tasks.seq_task]
        sequence = [
            "default_task",
            {inline_task(-2)},
            {inline_task(-1)},
            {inline_task(0)},
            {inline_task(1)},
            {inline_task(2)}
        ]
        verbosity = {task_verbosity}

        [tool.poe.tasks.switch_task]
        control = "poe_test_echo $control_option"
        args = ["control_option"]
            [[tool.poe.tasks.switch_task.switch]]
            case = "override_verbosity_up"
            cmd = "poe_test_echo 'task verbosity up'"
            verbosity = 2
            [[tool.poe.tasks.switch_task.switch]]
            case = "override_verbosity_down"
            cmd = "poe_test_echo 'task verbosity down'"
            verbosity = -2
            [[tool.poe.tasks.switch_task.switch]]
            cmd = "poe_test_echo 'default verbosity'"
        """  # noqa: E501

        return temp_pyproject(project_tmpl)

    return generator


def test_task_vs_project_verbosity(generate_pyproject, run_poe):
    # with override down
    project_path = generate_pyproject(project_verbosity=0, task_verbosity=-1)
    result = run_poe("default_task", cwd=project_path)
    assert (
        result.capture
        == "Poe => poe_test_echo 'cmd task inheriting default verbosity 0 0'\n"
    )
    assert result.stdout == "cmd task inheriting default verbosity 0 0\n"

    result = run_poe("override_task", cwd=project_path)
    assert result.capture == ""
    assert result.stdout == "cmd task with verbosity -1 -1\n"

    # # with override up
    project_path = generate_pyproject(project_verbosity=-1, task_verbosity=0)
    result = run_poe("default_task", cwd=project_path)
    assert result.capture == ""
    assert result.stdout == "cmd task inheriting default verbosity -1 -1\n"

    result = run_poe("override_task", cwd=project_path)
    assert result.capture == "Poe => poe_test_echo 'cmd task with verbosity 0 0'\n"
    assert result.stdout == "cmd task with verbosity 0 0\n"


def test_override_verbosity_with_cli(generate_pyproject, run_poe):
    # with override up
    project_path = generate_pyproject(project_verbosity=-1, task_verbosity=-2)
    result = run_poe("-v", "default_task", cwd=project_path)
    assert (
        result.capture
        == "Poe => poe_test_echo 'cmd task inheriting default verbosity -1 0'\n"
    )
    assert result.stdout == "cmd task inheriting default verbosity -1 0\n"

    result = run_poe("-v", "override_task", cwd=project_path)
    assert result.capture == ""
    assert result.stdout == "cmd task with verbosity -2 -1\n"

    result = run_poe("-vv", "default_task", cwd=project_path)
    assert (
        result.capture
        == "Poe => poe_test_echo 'cmd task inheriting default verbosity -1 1'\n"
    )
    assert result.stdout == "cmd task inheriting default verbosity -1 1\n"

    result = run_poe("-vv", "override_task", cwd=project_path)
    assert result.capture == "Poe => poe_test_echo 'cmd task with verbosity -2 0'\n"
    assert result.stdout == "cmd task with verbosity -2 0\n"

    result = run_poe("-vvv", "override_task", cwd=project_path)
    assert result.capture == "Poe => poe_test_echo 'cmd task with verbosity -2 1'\n"
    assert result.stdout == "cmd task with verbosity -2 1\n"

    # with override down
    project_path = generate_pyproject(project_verbosity=1, task_verbosity=2)

    result = run_poe("-q", "default_task", cwd=project_path)
    assert (
        result.capture
        == "Poe => poe_test_echo 'cmd task inheriting default verbosity 1 0'\n"
    )
    assert result.stdout == "cmd task inheriting default verbosity 1 0\n"

    result = run_poe("-q", "override_task", cwd=project_path)
    assert result.capture == "Poe => poe_test_echo 'cmd task with verbosity 2 1'\n"
    assert result.stdout == "cmd task with verbosity 2 1\n"

    result = run_poe("-qq", "default_task", cwd=project_path)
    assert result.capture == ""
    assert result.stdout == "cmd task inheriting default verbosity 1 -1\n"

    result = run_poe("-qq", "override_task", cwd=project_path)
    assert result.capture == "Poe => poe_test_echo 'cmd task with verbosity 2 0'\n"
    assert result.stdout == "cmd task with verbosity 2 0\n"

    result = run_poe("-qqq", "override_task", cwd=project_path)
    assert result.capture == ""
    assert result.stdout == "cmd task with verbosity 2 -1\n"


def test_sequence_task_with_verbosity(generate_pyproject, run_poe):
    project_path = generate_pyproject()
    result = run_poe("seq_task", cwd=project_path)
    assert result.capture == (
        "Poe => poe_test_echo 'cmd task inheriting default verbosity 0 0'\n"
        "Poe => poe_test_echo inline_task 0 0\n"
        "Poe => poe_test_echo inline_task 1 1\n"
        "Poe => poe_test_echo inline_task 2 2\n"
    )
    assert result.stdout == (
        "cmd task inheriting default verbosity 0 0\n"
        "inline_task -2 -2\n"
        "inline_task -1 -1\n"
        "inline_task 0 0\n"
        "inline_task 1 1\n"
        "inline_task 2 2\n"
    )

    project_path = generate_pyproject(project_verbosity=-1)
    result = run_poe("seq_task", cwd=project_path)
    assert result.capture == (
        "Poe => poe_test_echo 'cmd task inheriting default verbosity -1 0'\n"
        "Poe => poe_test_echo inline_task 0 0\n"
        "Poe => poe_test_echo inline_task 1 1\n"
        "Poe => poe_test_echo inline_task 2 2\n"
    )
    assert result.stdout == (
        "cmd task inheriting default verbosity -1 0\n"
        "inline_task -2 -2\n"
        "inline_task -1 -1\n"
        "inline_task 0 0\n"
        "inline_task 1 1\n"
        "inline_task 2 2\n"
    )


def test_switch_task_with_verbosity(generate_pyproject, run_poe):
    project_path = generate_pyproject()
    result = run_poe("switch_task", cwd=project_path)
    assert result.capture == (
        "Poe <= poe_test_echo\nPoe => poe_test_echo 'default verbosity'\n"
    )
    assert result.stdout == "default verbosity\n"

    result = run_poe(
        "switch_task", "--control_option=override_verbosity_up", cwd=project_path
    )
    assert result.capture == (
        "Poe <= poe_test_echo override_verbosity_up\n"
        "Poe => poe_test_echo 'task verbosity up'\n"
    )
    assert result.stdout == "task verbosity up\n"

    result = run_poe(
        "switch_task", "--control_option=override_verbosity_down", cwd=project_path
    )
    assert result.capture == ("Poe <= poe_test_echo override_verbosity_down\n")
    assert result.stdout == "task verbosity down\n"

    result = run_poe(
        "-qqq",
        "switch_task",
        "--control_option=override_verbosity_up",
        cwd=project_path,
    )
    assert result.capture == ""
    assert result.stdout == "task verbosity up\n"


def test_poe_debug_shows_app_level_tracebacks(temp_pyproject, run_poe_subproc):
    """
    With POE_DEBUG=1 an app-level error comes with its traceback, even if the
    project config sets a lower verbosity
    """
    project_path = temp_pyproject("""
        [tool.poe]
        verbosity = -1

        [tool.poe.tasks.greet]
        cmd = "poe_test_echo hello"
        """)
    result = run_poe_subproc(
        "-q",
        "-e",
        "no-such-executor",
        "greet",
        cwd=project_path,
        env={"POE_DEBUG": "1"},
    )
    assert result.code == 1
    assert "Cannot instantiate unknown executor 'no-such-executor'" in result.capture
    assert "Traceback" in result.capture


def test_poe_debug_pins_verbosity(monkeypatch):
    """
    With POE_DEBUG set, the debug verbosity can't be lowered by configuring a
    baseline or offset, which the app and its plugin API both do, while ansi
    settings still apply
    """
    import poethepoet.io

    monkeypatch.setattr(poethepoet.io, "POE_DEBUG", True)
    io = poethepoet.io.PoeIO(ansi=False, make_default=False)
    io.configure(ansi_enabled=True, baseline=-1, offset=-2)
    assert io.verbosity == 3
    assert io.ansi_enabled


@pytest.mark.parametrize("project_verbosity", [-2, -1, 0, 2])
def test_no_task_displays_default_help(generate_pyproject, run_poe, project_verbosity):
    default_project = generate_pyproject(project_verbosity=0)
    expected = run_poe(cwd=default_project)
    project_path = generate_pyproject(project_verbosity=project_verbosity)
    result = run_poe(cwd=project_path)

    assert result.code == expected.code == 1
    assert result.capture == expected.capture
    assert "Configured tasks:" in result.capture


def test_no_task_respects_explicit_quiet(generate_pyproject, run_poe):
    project_path = generate_pyproject(project_verbosity=-1)
    result = run_poe("-q", cwd=project_path)

    assert result.code == 1
    assert "Configured tasks:" not in result.capture
    assert "Result: No task specified." in result.capture
