import pytest


def test_unknown_option(run_poe_main):
    result = run_poe_main("--nope")
    assert result.code == 2
    assert result.stdout == ""
    assert "poe: error: unrecognized arguments: --nope" in result.stderr


def test_help_does_not_list_private_tasks(run_poe, temp_pyproject):
    project_path = temp_pyproject("""
        [tool.poe.tasks]
        public = "poe_test_echo public"
        _private = "poe_test_echo private"
        """)
    result = run_poe("--help", cwd=project_path)
    assert "Configured tasks:\n  public" in result.capture
    assert "_private" not in result.capture
    assert result.code == 0


def test_directory_option_overrides_env_var(run_poe, temp_pyproject, projects):
    project_path = temp_pyproject("""
        [tool.poe.tasks]
        show-root = 'poe_test_echo "${POE_ROOT}"'
        """)
    result = run_poe(
        "-C",
        str(project_path),
        "show-root",
        env={"POE_PROJECT_DIR": str(projects["example"])},
    )
    assert result.stdout == f"{project_path}\n"


@pytest.mark.parametrize(
    ("option", "expect_ansi"), [("--ansi", True), ("--no-ansi", False)]
)
def test_ansi_options(run_poe, temp_pyproject, monkeypatch, option, expect_ansi):
    """
    The options override what poe guessed from the environment on startup
    """
    monkeypatch.setattr("poethepoet.ui.STDOUT_ANSI_SUPPORT", not expect_ansi)
    project_path = temp_pyproject("""
        [tool.poe.tasks]
        greet = "poe_test_echo hi"
        """)
    result = run_poe(option, "greet", cwd=project_path)
    assert ("\x1b[" in result.capture) is expect_ansi
