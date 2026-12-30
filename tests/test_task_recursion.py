import pytest

# Each case recursed forever before max_recursion, so it runs in a subprocess with a
# timeout so that the test suite can't hang if recursion is ever not stopped. The
# error names the first named task found running within itself. Deps run by a ref
# run within the ref, so for example in the uses_via_ref case that's 'b'.
RECURSIVE_CONFIGS = {
    "ref_self": (
        """
        [tool.poe.tasks.a]
        ref = "a"
        """,
        "a",
    ),
    "ref_pair": (
        """
        [tool.poe.tasks.a]
        ref = "b --flag"

        [tool.poe.tasks.b]
        ref = "a"
        args = [{ name = "flag", type = "boolean" }]
        """,
        "a",
    ),
    "sequence_self": (
        """
        [tool.poe.tasks.a]
        sequence = ["a"]
        """,
        "a",
    ),
    "sequence_via_ref": (
        """
        [tool.poe.tasks.a]
        sequence = ["b"]

        [tool.poe.tasks.b]
        ref = "a"
        """,
        "a",
    ),
    "parallel_via_sequence": (
        """
        [tool.poe.tasks.a]
        parallel = ["b"]

        [tool.poe.tasks.b]
        sequence = ["a"]
        """,
        "a",
    ),
    "switch_case": (
        """
        [tool.poe.tasks.a]
        control.expr = "1"
        switch = [{ case = "1", ref = "a" }]
        """,
        "a",
    ),
    "deps_via_sequence": (
        """
        [tool.poe.tasks.a]
        cmd = "poe_test_echo a"
        deps = ["b"]

        [tool.poe.tasks.b]
        sequence = ["a"]
        """,
        "b",
    ),
    "sequence_via_deps": (
        """
        [tool.poe.tasks.a]
        sequence = ["b"]

        [tool.poe.tasks.b]
        cmd = "poe_test_echo b"
        deps = ["a"]
        """,
        "a",
    ),
    "uses_via_ref": (
        """
        [tool.poe.tasks.a]
        cmd = "poe_test_echo ${X}"
        uses = { X = "b" }

        [tool.poe.tasks.b]
        ref = "a"
        """,
        "b",
    ),
    "uses_env_via_ref": (
        """
        [tool.poe.tasks.a]
        cmd = "poe_test_echo a"
        uses_env = "b"

        [tool.poe.tasks.b]
        ref = "a"
        """,
        "b",
    ),
    "sink_of_ref_with_deps": (
        # The recursing task is the sink of the task graph that the ref runs
        """
        [tool.poe.tasks.a]
        sequence = ["b"]
        deps = ["d"]

        [tool.poe.tasks.b]
        ref = "a"

        [tool.poe.tasks.d]
        cmd = "poe_test_echo d"
        """,
        "a",
    ),
    "inline_ref_in_nested_parallel": (
        """
        [tool.poe.tasks.a]
        sequence = [{ cmd = "poe_test_echo x" }, [{ ref = "a" }]]
        """,
        "a",
    ),
}


@pytest.mark.parametrize(
    ("tasks_config", "recursive_task"),
    RECURSIVE_CONFIGS.values(),
    ids=RECURSIVE_CONFIGS.keys(),
)
def test_task_running_within_itself_fails_by_default(
    temp_pyproject, run_poe_subproc, tasks_config, recursive_task
):
    project_path = temp_pyproject(tasks_config)
    result = run_poe_subproc("a", cwd=str(project_path), timeout=15)
    assert result.code == 1, result.capture
    assert (
        f"Error: Task {recursive_task!r} runs within itself, which exceeds the "
        "max_recursion of 0\n"
    ) in result.capture
    assert "Traceback" not in result.capture + result.stderr


def test_recursion_error_is_the_only_output_of_a_ref(temp_pyproject, run_poe_subproc):
    project_path = temp_pyproject("""
        [tool.poe.tasks.a]
        ref = "a"
        """)
    result = run_poe_subproc("a", cwd=str(project_path), timeout=15)
    assert result.code == 1, result.capture
    assert result.capture == (
        "Error: Task 'a' runs within itself, which exceeds the max_recursion of 0\n"
    )


def test_composite_task_reports_failure_after_recursion_error(
    temp_pyproject, run_poe_subproc
):
    """
    The task that runs within itself fails like a command would, so the tasks that
    contain it report the failure as usual, after its error
    """
    project_path = temp_pyproject("""
        [tool.poe.tasks.a]
        sequence = ["a"]
        """)
    result = run_poe_subproc("a", cwd=str(project_path), timeout=15)
    assert result.code == 1, result.capture
    assert result.capture.startswith(
        "Error: Task 'a' runs within itself, which exceeds the max_recursion of 0\n"
        "Error: Sequence aborted after failed subtask 'a'\n"
    )


def test_recursion_error_in_dry_run(temp_pyproject, run_poe_subproc):
    project_path = temp_pyproject("""
        [tool.poe.tasks.a]
        sequence = [{ cmd = "poe_test_echo round" }, "a"]
        """)
    result = run_poe_subproc("-d", "a", cwd=str(project_path), timeout=15)
    assert result.code == 1, result.capture
    assert result.stdout == ""
    assert (
        "Error: Task 'a' runs within itself, which exceeds the max_recursion of 0\n"
    ) in result.capture


def test_sequence_ignoring_failures_continues_after_recursion_error(
    temp_pyproject, run_poe_subproc
):
    project_path = temp_pyproject("""
        [tool.poe.tasks.a]
        sequence = ["loop", { cmd = "poe_test_echo after" }]
        ignore_fail = true

        [tool.poe.tasks.loop]
        ref = "loop"
        """)
    result = run_poe_subproc("a", cwd=str(project_path), timeout=15)
    assert result.code == 0, result.capture
    assert result.stdout == "after\n"
    assert (
        "Error: Task 'loop' runs within itself, which exceeds the max_recursion of 0\n"
    ) in result.capture


def test_recursion_beyond_max_recursion_fails(temp_pyproject, run_poe_subproc):
    project_path = temp_pyproject("""
        [tool.poe]
        max_recursion = 3

        [tool.poe.tasks.a]
        sequence = [{ cmd = "poe_test_echo round" }, "a"]
        """)
    result = run_poe_subproc("a", cwd=str(project_path), timeout=15)
    assert result.code == 1, result.capture
    assert result.stdout == "round\n" * 4
    assert (
        "Error: Task 'a' runs within itself, which exceeds the max_recursion of 3\n"
    ) in result.capture


@pytest.mark.parametrize(
    ("max_recursion", "expected_code"),
    [(3, 0), (2, 1)],
    ids=["within_limit", "beyond_limit"],
)
def test_recursion_that_ends_runs_within_max_recursion(
    temp_pyproject, run_poe_subproc, max_recursion, expected_code
):
    """
    A task may run itself until a switch selects another case. Counting down from 3
    runs the switch within itself 3 times.
    """
    project_path = temp_pyproject(f"""
        [tool.poe]
        max_recursion = {max_recursion}

        [tool.poe.tasks.countdown]
        control.script = "counter:has_more"

        [[tool.poe.tasks.countdown.switch]]
        case = "True"
        sequence = ["_decrement", "countdown"]

        [[tool.poe.tasks.countdown.switch]]
        cmd = "poe_test_echo done"

        [tool.poe.tasks._decrement]
        script = "counter:decrement"
        """)
    (project_path / "counter").write_text("3")
    (project_path / "counter.py").write_text(
        "from pathlib import Path\n"
        "def has_more(): print(int(Path('counter').read_text()) > 0)\n"
        "def decrement():\n"
        "    Path('counter').write_text(str(int(Path('counter').read_text()) - 1))\n"
    )
    # Several script task subprocesses, so allow for slow process start up on CI
    result = run_poe_subproc("countdown", cwd=str(project_path))
    assert result.code == expected_code, result.capture
    if expected_code:
        assert (
            "Error: Task 'countdown' runs within itself, which exceeds the "
            "max_recursion of 2\n"
        ) in result.capture
    else:
        assert result.stdout.endswith("done\n")
        assert (project_path / "counter").read_text() == "0"


def test_task_repeated_in_sequence_is_not_recursion(temp_pyproject, run_poe):
    project_path = temp_pyproject("""
        [tool.poe.tasks.a]
        sequence = ["b", "c", "b"]

        [tool.poe.tasks.b]
        cmd = "poe_test_echo b"

        [tool.poe.tasks.c]
        ref = "b"
        """)
    result = run_poe("a", cwd=project_path)
    assert result.code == 0, result.capture
    assert result.stdout == "b\nb\nb\n"


def test_switch_case_referencing_another_task_is_not_recursion(temp_pyproject, run_poe):
    project_path = temp_pyproject("""
        [tool.poe.tasks.a]
        control.expr = "1"

        [[tool.poe.tasks.a.switch]]
        case = "1"
        ref = "b"

        [tool.poe.tasks.b]
        sequence = ["c", "c"]

        [tool.poe.tasks.c]
        cmd = "poe_test_echo c"
        """)
    result = run_poe("a", cwd=project_path)
    assert result.code == 0, result.capture
    assert result.stdout == "c\nc\n"


@pytest.mark.parametrize(
    ("value", "expected_error"),
    [
        ("-1", "Option 'max_recursion' value -1 is below minimum 0"),
        ('"5"', "Option 'max_recursion' must have a value of type: int"),
        ("true", "Option 'max_recursion' must have a value of type: int"),
    ],
    ids=["negative", "string", "bool"],
)
def test_invalid_max_recursion_is_rejected(
    temp_pyproject, run_poe, value, expected_error
):
    project_path = temp_pyproject(f"""
        [tool.poe]
        max_recursion = {value}

        [tool.poe.tasks.a]
        cmd = "poe_test_echo a"
        """)
    result = run_poe("a", cwd=project_path)
    assert result.code == 1
    assert expected_error in result.capture
    assert result.stdout == ""


@pytest.mark.slow
@pytest.mark.parametrize(
    "task_def",
    ['sequence = ["a"]', 'ref = "a"', 'parallel = ["a"]'],
    ids=["sequence", "ref", "parallel"],
)
def test_deep_recursion_fails_at_max_recursion_without_crashing(
    temp_pyproject, run_poe_subproc, task_def
):
    """
    Recursing deeper than Python's recursion limit fails with the max_recursion
    error, rather than crashing with a RecursionError
    """
    project_path = temp_pyproject(f"""
        [tool.poe]
        max_recursion = 1500

        [tool.poe.tasks.a]
        {task_def}
        """)
    result = run_poe_subproc("a", cwd=str(project_path), timeout=60)
    assert result.code == 1, result.capture
    assert (
        "Error: Task 'a' runs within itself, which exceeds the max_recursion of 1500\n"
    ) in result.capture
    assert "Traceback" not in result.capture + result.stderr


@pytest.mark.slow
@pytest.mark.parametrize(
    ("innermost", "outermost", "expected_code", "expected_stdout"),
    [
        # The innermost output is streamed by the outermost parallel task
        (
            'cmd = "poe_test_echo innermost"',
            'ref = "level0"',
            0,
            "level1500 | innermost\n",
        ),
        ('cmd = "poe_test_fail 0 3"', 'ref = "level0"', 3, ""),
        (
            'cmd = "poe_test_fail 0 3"',
            'sequence = ["level0", { cmd = "poe_test_echo after" }]\n'
            "ignore_fail = true",
            0,
            "after\n",
        ),
        (
            'cmd = "poe_test_fail 0 3"',
            'sequence = ["level0", { cmd = "poe_test_echo after" }]\n'
            'ignore_fail = "return_non_zero"',
            3,
            "after\n",
        ),
    ],
    ids=["succeeds", "fails", "ignore_fail", "return_non_zero"],
)
def test_deeply_nested_tasks_report_the_innermost_outcome(
    temp_pyproject,
    run_poe_subproc,
    deeply_nested_tasks,
    innermost,
    outermost,
    expected_code,
    expected_stdout,
):
    """
    The outcome of a task nested deeper than Python's recursion limit reaches the
    outermost task, through task runs that release their subtrees when done
    """
    project_path = temp_pyproject(
        deeply_nested_tasks(1500, innermost)
        + f"\n[tool.poe.tasks.outermost]\n{outermost}\n"
    )
    result = run_poe_subproc("outermost", cwd=str(project_path), timeout=60)
    assert result.code == expected_code, result.capture
    assert result.stdout == expected_stdout
    assert "Traceback" not in result.capture + result.stderr
