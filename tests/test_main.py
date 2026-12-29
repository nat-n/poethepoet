import subprocess
import sys


def test_run_as_module(temp_pyproject):
    """
    `python -m poethepoet` runs tasks like the poe executable does. Output from tasks
    can be piped, because poe's own messages go to stderr, and scripts can rely on the
    exit code.
    """
    project_path = temp_pyproject("""
        [tool.poe]
        executor = "simple"
        [tool.poe.tasks]
        greet = "poe_test_echo hello"
        fail = "poe_test_fail 0 3"
        greet-then-fail = ["greet", "fail"]
        """)
    command = ("-m", "poethepoet", "--no-ansi", "-C", str(project_path))
    result = subprocess.run(
        [sys.executable, *command, "greet-then-fail"], capture_output=True, text=True
    )
    assert result.stdout == "hello\n"
    assert result.stderr == (
        "Poe => poe_test_echo hello\n"
        "Poe => poe_test_fail 0 3\n"
        "Error: Sequence aborted after failed subtask 'fail'\n"
    )
    assert result.returncode == 3
