"""
Tests for fish shell completion.

These tests load the generated script into a real fish shell, and use its `complete -C`
command to list the completions for a command line. The poe command is replaced with a
function that returns canned output, and records how it was called.
"""

import shutil
import subprocess

import pytest

pytestmark = pytest.mark.skipif(
    shutil.which("fish") is None, reason="fish not available"
)


@pytest.fixture
def complete(run_poe_main, tmp_path):
    """
    Complete a command line, returning the offered completions and the poe calls made.
    """
    (tmp_path / "file.txt").touch()
    completion_script = run_poe_main("_fish_completion").stdout

    def complete(command):
        result = subprocess.run(
            (
                "fish",
                "--no-config",
                "--command",
                (
                    "function poe; echo $argv >&2; echo greet greet-loudly echo; end\n"
                    f"{completion_script}\n"
                    f"complete --do-complete '{command}'"
                ),
            ),
            capture_output=True,
            text=True,
            cwd=tmp_path,
        )
        poe_calls = [line.strip() for line in result.stderr.splitlines()]
        return result.stdout.splitlines(), poe_calls

    return complete


@pytest.mark.parametrize(
    ("command", "expected"),
    [
        ("poe ", ["echo", "greet", "greet-loudly"]),
        ("poe gr", ["greet", "greet-loudly"]),
        ("poe nope", []),
        # Once there's a task only files are offered
        ("poe greet ", ["file.txt"]),
        ("poe -C /some/path greet ", ["file.txt"]),
    ],
)
def test_completions(complete, command, expected):
    completions, _ = complete(command)
    assert sorted(completions) == expected


@pytest.mark.parametrize(
    ("command", "expected_call"),
    [
        ("poe ", "_list_tasks"),
        ("poe -C /some/path ", "_list_tasks /some/path"),
    ],
)
def test_target_path(complete, command, expected_call):
    _, poe_calls = complete(command)
    assert poe_calls == [expected_call]
