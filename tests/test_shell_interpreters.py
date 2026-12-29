import sys
from types import SimpleNamespace

import pytest

from poethepoet.task.shell import ShellTask

GIT_BASH = r"C:\Program Files\Git\bin\bash.exe"
GIT_SH = r"C:\Program Files\Git\bin\sh.exe"


@pytest.fixture
def run_with_shells(run_poe, temp_pyproject, tmp_path):
    """
    Run a shell task when only the given shells are installed. Each of them ignores its
    input, and just prints its own name.
    """

    def run_with_shells(config: str, *installed: str):
        bin_dir = tmp_path / "bin"
        bin_dir.mkdir()
        for shell_name in installed:
            shell_path = bin_dir / shell_name
            shell_path.write_text(f"#!/bin/sh\nread -r _ignored\necho {shell_name}\n")
            shell_path.chmod(0o755)

        project_path = temp_pyproject(f"""
            [tool.poe]
            tasks.which-shell.shell = "exit 1"
            {config}
            """)
        return run_poe(
            "which-shell", cwd=project_path, env={"PATH": str(bin_dir), "SHELL": ""}
        )

    return run_with_shells


@pytest.mark.skipif(sys.platform == "win32", reason="Relies on fake posix executables")
@pytest.mark.parametrize(
    ("config", "installed", "expected_shell"),
    [
        ('tasks.which-shell.interpreter = "zsh"', ("sh", "zsh"), "zsh"),
        ('tasks.which-shell.interpreter = "fish"', ("sh", "fish"), "fish"),
        ('tasks.which-shell.interpreter = "sh"', ("bash", "sh"), "sh"),
        ('tasks.which-shell.interpreter = "bash"', ("bash", "sh"), "bash"),
        ("", ("bash", "sh", "zsh"), "sh"),
        ('tasks.which-shell.interpreter = ["zsh", "bash"]', ("bash", "zsh"), "zsh"),
        ('tasks.which-shell.interpreter = ["pwsh", "zsh"]', ("sh", "zsh"), "zsh"),
        ('shell_interpreter = ["pwsh", "zsh"]', ("sh", "zsh"), "zsh"),
    ],
    ids=[
        "zsh",
        "fish",
        "sh",
        "bash",
        "default",
        "first_in_list",
        "next_in_list",
        "next_in_global_list",
    ],
)
def test_first_installed_interpreter_is_used(
    run_with_shells, config, installed, expected_shell
):
    result = run_with_shells(config, *installed)
    assert result.stdout == f"{expected_shell}\n"
    assert result.code == 0


@pytest.mark.skipif(sys.platform == "win32", reason="pwsh is looked for elsewhere too")
def test_no_interpreter_is_installed(run_with_shells):
    result = run_with_shells('tasks.which-shell.interpreter = "pwsh"', "sh")
    assert result.code == 1
    assert (
        "Error: Couldn't locate interpreter executable for ('pwsh',) to run shell task."
        in result.capture
    )


@pytest.mark.parametrize(
    ("interpreter", "installed", "expected"),
    [
        # bash on the PATH may be the WSL launcher, so git bash is preferred
        ("bash", {"bash", GIT_BASH}, GIT_BASH),
        ("bash", {"bash"}, "bash"),
        ("sh", {GIT_SH}, GIT_SH),
        ("powershell", {"pwsh", "powershell"}, "pwsh"),
        ("powershell", {"powershell"}, "powershell"),
        ("pwsh", {"powershell"}, None),
    ],
)
def test_locate_interpreter_on_windows(monkeypatch, interpreter, installed, expected):
    monkeypatch.setenv("PROGRAMFILES", r"C:\Program Files")
    monkeypatch.setenv("SHELL", "")
    monkeypatch.setattr(
        "shutil.which", lambda command: command if command in installed else None
    )
    windows_task = SimpleNamespace(_is_windows=True)
    assert ShellTask._locate_interpreter(windows_task, interpreter) == expected
