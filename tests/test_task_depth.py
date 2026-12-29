import pytest

# Each case nests tasks without limit, so it runs in a subprocess with a timeout so
# that the test suite can't hang if max_task_depth is ever not enforced. A small
# max_task_depth keeps each case fast. The chain names the named tasks that led to the
# limit, back to the latest one to repeat, so for example deps run by a ref are shown
# within the ref.
RECURSIVE_CONFIGS = {
    "ref_self": (
        """
        [tool.poe.tasks.a]
        ref = "a"
        """,
        "... -> a -> a",
    ),
    "ref_pair": (
        """
        [tool.poe.tasks.a]
        ref = "b --flag"

        [tool.poe.tasks.b]
        ref = "a"
        args = [{ name = "flag", type = "boolean" }]
        """,
        "... -> a -> b -> a",
    ),
    "sequence_self": (
        """
        [tool.poe.tasks.a]
        sequence = ["a"]
        """,
        "... -> a -> a",
    ),
    "sequence_via_ref": (
        """
        [tool.poe.tasks.a]
        sequence = ["b"]

        [tool.poe.tasks.b]
        ref = "a"
        """,
        "... -> a -> b -> a",
    ),
    "parallel_via_sequence": (
        """
        [tool.poe.tasks.a]
        parallel = ["b"]

        [tool.poe.tasks.b]
        sequence = ["a"]
        """,
        "... -> b -> a -> b",
    ),
    "switch_case": (
        """
        [tool.poe.tasks.a]
        control.expr = "1"
        switch = [{ case = "1", ref = "a" }]
        """,
        "... -> a -> a",
    ),
    "deps_via_sequence": (
        """
        [tool.poe.tasks.a]
        cmd = "poe_test_echo a"
        deps = ["b"]

        [tool.poe.tasks.b]
        sequence = ["a"]
        """,
        "... -> b -> b",
    ),
    "sequence_via_deps": (
        """
        [tool.poe.tasks.a]
        sequence = ["b"]

        [tool.poe.tasks.b]
        cmd = "poe_test_echo b"
        deps = ["a"]
        """,
        "... -> a -> a",
    ),
    "uses_via_ref": (
        """
        [tool.poe.tasks.a]
        cmd = "poe_test_echo ${X}"
        uses = { X = "b" }

        [tool.poe.tasks.b]
        ref = "a"
        """,
        "... -> b -> b",
    ),
    "uses_env_via_ref": (
        """
        [tool.poe.tasks.a]
        cmd = "poe_test_echo a"
        uses_env = "b"

        [tool.poe.tasks.b]
        ref = "a"
        """,
        "... -> b -> b",
    ),
    "inline_ref_in_nested_parallel": (
        """
        [tool.poe.tasks.a]
        sequence = [{ cmd = "poe_test_echo x" }, [{ ref = "a" }]]
        """,
        "... -> a -> a",
    ),
}


@pytest.mark.parametrize(
    ("tasks_config", "expected_chain"),
    RECURSIVE_CONFIGS.values(),
    ids=RECURSIVE_CONFIGS.keys(),
)
def test_recursion_is_stopped_at_max_task_depth(
    temp_pyproject, run_poe_subproc, tasks_config, expected_chain
):
    project_path = temp_pyproject(f"""
        [tool.poe]
        max_task_depth = 5
        {tasks_config}
        """)
    result = run_poe_subproc("a", cwd=str(project_path), timeout=60)
    assert result.code == 1, result.capture
    assert (
        "Error: Tasks are nested deeper than the max_task_depth of 5: "
        f"{expected_chain}\n"
    ) in result.capture
    assert "Traceback" not in result.capture + result.stderr


def test_max_task_depth_defaults_to_100(temp_pyproject, run_poe_subproc):
    project_path = temp_pyproject("""
        [tool.poe.tasks.a]
        ref = "a"
        """)
    result = run_poe_subproc("a", cwd=str(project_path), timeout=60)
    assert result.code == 1, result.capture
    assert result.capture == (
        "Error: Tasks are nested deeper than the max_task_depth of 100: ... -> a -> a\n"
    )


def test_composite_task_reports_failure_after_max_task_depth_error(
    temp_pyproject, run_poe_subproc
):
    """
    The task nested too deeply fails like a command would, so the tasks that
    contain it report the failure as usual, after its error
    """
    project_path = temp_pyproject("""
        [tool.poe]
        max_task_depth = 3

        [tool.poe.tasks.a]
        sequence = ["a"]
        """)
    result = run_poe_subproc("a", cwd=str(project_path), timeout=60)
    assert result.code == 1, result.capture
    assert result.capture.startswith(
        "Error: Tasks are nested deeper than the max_task_depth of 3: ... -> a -> a\n"
        "Error: Sequence aborted after failed subtask 'a'\n"
    )


@pytest.mark.parametrize(
    ("rounds", "max_task_depth", "expected_code"),
    [(3, 100, 0), (3, 9, 1)],
    ids=["within_limit", "beyond_limit"],
)
def test_recursion_that_ends_runs_within_max_task_depth(
    temp_pyproject, run_poe_subproc, rounds, max_task_depth, expected_code
):
    """
    A task may run itself until a switch selects another case. Each round nests
    three task runs: the switch, its case, and the inline ref to the switch.
    """
    project_path = temp_pyproject(f"""
        [tool.poe]
        max_task_depth = {max_task_depth}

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
    (project_path / "counter").write_text(str(rounds))
    (project_path / "counter.py").write_text(
        "from pathlib import Path\n"
        "def has_more(): print(int(Path('counter').read_text()) > 0)\n"
        "def decrement():\n"
        "    Path('counter').write_text(str(int(Path('counter').read_text()) - 1))\n"
    )
    result = run_poe_subproc("countdown", cwd=str(project_path), timeout=60)
    assert result.code == expected_code, result.capture
    if expected_code:
        assert "nested deeper than the max_task_depth of 9" in result.capture
    else:
        assert result.stdout.endswith("done\n")
        assert (project_path / "counter").read_text() == "0"


def test_task_repeated_in_sequence_is_not_recursion(temp_pyproject, run_poe):
    project_path = temp_pyproject("""
        [tool.poe]
        max_task_depth = 4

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
        ("0", "Option 'max_task_depth' value 0 is below minimum 1"),
        ("201", "Option 'max_task_depth' value 201 is above maximum 200"),
        ('"5"', "Option 'max_task_depth' must have a value of type: int"),
        ("true", "Option 'max_task_depth' must have a value of type: int"),
    ],
    ids=["zero", "too_large", "string", "bool"],
)
def test_invalid_max_task_depth_is_rejected(
    temp_pyproject, run_poe, value, expected_error
):
    project_path = temp_pyproject(f"""
        [tool.poe]
        max_task_depth = {value}

        [tool.poe.tasks.a]
        cmd = "poe_test_echo a"
        """)
    result = run_poe("a", cwd=project_path)
    assert result.code == 1
    assert expected_error in result.capture
    assert result.stdout == ""
