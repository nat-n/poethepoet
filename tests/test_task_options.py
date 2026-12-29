import sys

import pytest

WHOAMI_MODULE = """
import os

def describe():
    return f"{os.getpid()} {os.getcwd()}"

def main():
    print(describe())
"""


@pytest.mark.skipif(sys.platform == "win32", reason="use_exec is ignored on windows")
@pytest.mark.parametrize(
    "task_content",
    [
        "cmd = \"python -c 'import whoami; whoami.main()'\"",
        'script = "whoami:main"',
        'expr = "whoami.describe()"\nimports = ["whoami"]',
    ],
    ids=["cmd", "script", "expr"],
)
def test_use_exec_replaces_poe_process(
    run_poe_subproc_handle, temp_pyproject, task_content
):
    """
    A use_exec task keeps the process id of poe, but has its own cwd and env
    """
    project_path = temp_pyproject(f"""
        [tool.poe.tasks.whoami]
        {task_content}
        use_exec = true
        cwd = "subdir"
        env = {{ PYTHONPATH = "${{POE_ROOT}}" }}
        """)
    project_path.joinpath("subdir").mkdir()
    project_path.joinpath("whoami.py").write_text(WHOAMI_MODULE)

    handle = run_poe_subproc_handle("whoami", cwd=str(project_path))
    result = handle.result()
    assert result.stdout == f"{handle.process.pid} {project_path / 'subdir'}\n"
    assert result.code == 0


def test_capture_stdout_is_relative_to_project_root(run_poe, temp_pyproject):
    """
    The cwd of the task makes no difference to where its output is saved
    """
    project_path = temp_pyproject("""
        [tool.poe.tasks.greet]
        cmd = "poe_test_echo hello"
        cwd = "subdir"
        capture_stdout = "greeting.txt"
        """)
    project_path.joinpath("subdir").mkdir()

    result = run_poe("greet", cwd=project_path)
    assert result.stdout == ""
    assert project_path.joinpath("greeting.txt").read_text() == "hello\n"


def test_print_result_ignores_none(run_poe, temp_pyproject):
    project_path = temp_pyproject("""
        [tool.poe.tasks.greet]
        script = "builtins:print('hello')"
        print_result = true
        """)
    result = run_poe("greet", cwd=project_path)
    assert result.stdout == "hello\n"
