"""
Tests for bash shell completion.
"""

import shutil
import subprocess

import pytest


def _bash_is_available() -> bool:
    """Check if bash is actually available and functional."""
    bash_path = shutil.which("bash")
    if bash_path is None:
        return False
    try:
        proc = subprocess.run(["bash", "--version"], capture_output=True, timeout=5)
        return proc.returncode == 0
    except (subprocess.TimeoutExpired, OSError):
        return False


def test_bash_completion(run_poe_main):
    result = run_poe_main("_bash_completion")
    # some lines to stdout and none for stderr
    assert len(result.stdout.split("\n")) > 5
    assert result.stderr == ""
    assert "Error: Unrecognised task" not in result.stdout


@pytest.mark.skipif(
    not _bash_is_available(), reason="bash not available or not functional"
)
class TestBashCompletionIntegration:
    """Real integration tests using actual bash and poe builtins."""

    def test_bash_positional_completion_integration(
        self, run_poe_main, projects, tmp_path
    ):
        """End-to-end: bash completion with real poe builtins."""
        script = run_poe_main("_bash_completion").stdout
        scripts_path = str(projects["scripts"])

        # Write script to file to avoid quoting issues
        script_file = tmp_path / "completion.bash"
        script_file.write_text(script)

        test_script = f"""
source "{script_file}"
COMP_WORDS=(poe -C "{scripts_path}" flavor-picker "")
COMP_CWORD=4
_poe_complete
echo "${{COMPREPLY[@]}}"
"""
        result = subprocess.run(
            ["bash", "-c", test_script],
            capture_output=True,
            text=True,
        )

        assert result.returncode == 0, f"Bash error: {result.stderr}"
        # Should offer positional choices (size)
        assert (
            "small" in result.stdout
            or "medium" in result.stdout
            or "large" in result.stdout
        )

    def test_bash_option_choices_integration(self, run_poe_main, projects, tmp_path):
        """End-to-end: bash completion for option with choices."""
        script = run_poe_main("_bash_completion").stdout
        scripts_path = str(projects["scripts"])

        # Write script to file to avoid quoting issues
        script_file = tmp_path / "completion.bash"
        script_file.write_text(script)

        test_script = f"""
source "{script_file}"
COMP_WORDS=(poe -C "{scripts_path}" flavor-picker --flavor "")
COMP_CWORD=5
_poe_complete
echo "${{COMPREPLY[@]}}"
"""
        result = subprocess.run(
            ["bash", "-c", test_script],
            capture_output=True,
            text=True,
        )

        assert result.returncode == 0, f"Bash error: {result.stderr}"
        # Should offer flavor choices
        assert "vanilla" in result.stdout

    def test_bash_task_list_integration(self, run_poe_main, projects, tmp_path):
        """End-to-end: bash completion lists tasks."""
        script = run_poe_main("_bash_completion").stdout
        scripts_path = str(projects["scripts"])

        # Write script to file to avoid quoting issues
        script_file = tmp_path / "completion.bash"
        script_file.write_text(script)

        test_script = f"""
source "{script_file}"
COMP_WORDS=(poe -C "{scripts_path}" "")
COMP_CWORD=3
_poe_complete
echo "${{COMPREPLY[@]}}"
"""
        result = subprocess.run(
            ["bash", "-c", test_script],
            capture_output=True,
            text=True,
        )

        assert result.returncode == 0, f"Bash error: {result.stderr}"
        # Should list tasks
        assert "flavor-picker" in result.stdout

    def test_custom_command_name(self, run_poe_main, tmp_path):
        script_file = tmp_path / "completion.bash"
        script_file.write_text(run_poe_main("_bash_completion", "mypoe").stdout)

        test_script = f"""
source "{script_file}"
mypoe() {{ echo "called mypoe $1"; }}
COMP_WORDS=(mypoe "")
COMP_CWORD=1
complete -p mypoe
_mypoe_complete
echo "${{COMPREPLY[@]}}"
"""
        result = subprocess.run(
            ["bash", "-c", test_script],
            capture_output=True,
            text=True,
        )
        assert result.stdout == (
            "complete -F _mypoe_complete mypoe\ncalled mypoe _list_tasks\n"
        )
