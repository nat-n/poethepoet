"""
Tests for calling one app instance more than once from python. Its config is loaded for
each call, as it also is for each hook or task run by the poetry plugin.
"""

from io import StringIO

import pytest

from poethepoet.app import PoeThePoet


@pytest.fixture
def poe_app(tmp_path, monkeypatch):
    """
    Return an app for the project in tmp_path, that can be called repeatedly
    """
    monkeypatch.delenv("POE_PROJECT_DIR", raising=False)
    monkeypatch.setenv("LIBS", "base")
    monkeypatch.setenv("PLUGINS", "base")
    return PoeThePoet(cwd=tmp_path, output=StringIO())


@pytest.fixture
def other_project(tmp_path):
    """
    Return a directory for a second project beside the config of the first one
    """
    project = tmp_path / "other"
    project.mkdir()
    return project


def test_included_env_is_applied_once(temp_pyproject, poe_app, capfd):
    project = temp_pyproject("""
        [tool.poe]
        include = "included.toml"
        include_script = "packaged:tasks"
        [tool.poe.tasks.show]
        expr = "${LIBS} + ' ' + ${PLUGINS}"
    """)
    (project / "included.toml").write_text("""
        [tool.poe.env]
        LIBS = "${LIBS}:lib"
    """)
    (project / "packaged.py").write_text(
        "def tasks():\n"
        "    with open('script_runs', 'a') as script_runs:\n"
        "        script_runs.write('run ')\n"
        "    return {'env': {'PLUGINS': '${PLUGINS}:plugin'}}\n"
    )

    for _ in range(3):
        assert poe_app(["show"]) == 0
        assert capfd.readouterr().out.splitlines() == ["base:lib base:plugin"]

    # The result of the script is still cached
    assert (project / "script_runs").read_text() == "run "


def test_changed_tasks_are_reloaded(temp_pyproject, poe_app, capfd):
    temp_pyproject("""
        [tool.poe.tasks]
        greet.expr = "'before'"
        removed.expr = "'removed'"
    """)
    assert poe_app(["greet"]) == 0
    temp_pyproject("""
        [tool.poe.tasks]
        greet.expr = "'after'"
    """)
    assert poe_app(["greet"]) == 0
    assert capfd.readouterr().out.splitlines() == ["before", "after"]
    assert poe_app(["removed"]) == 1


def test_ref_to_a_removed_task_is_invalid(temp_pyproject, poe_app, capfd):
    temp_pyproject("""
        [tool.poe.tasks]
        report.ref = "target"
        target.expr = "'target'"
    """)
    assert poe_app(["report"]) == 0
    assert capfd.readouterr().out.splitlines() == ["target"]
    temp_pyproject("""
        [tool.poe.tasks]
        report.ref = "target"
    """)
    assert poe_app(["report"]) == 1
    assert "reference to unknown task 'target'" in poe_app.io.output.getvalue()
    assert capfd.readouterr().out == ""


@pytest.mark.parametrize(
    ("broken_file", "broken_content", "error", "expected_tasks"),
    [
        # Fails after loading the project config and the first include
        ("second.toml", "[tool.poe", "Couldn't parse toml file", ["main", "one"]),
        # Fails to validate the project config, so nothing is included
        (
            "pyproject.toml",
            """
            [tool.poe]
            include = ["first.toml", "second.toml"]
            verbosity = "loud"
            tasks.main = "poe_test_echo main"
            """,
            "Option 'verbosity' must be",
            ["main"],
        ),
        # Fails to read any project config, so the previous config is kept
        (
            "pyproject.toml",
            "[tool.poe",
            "Couldn't parse toml file",
            ["main", "one", "two"],
        ),
    ],
    ids=["include", "invalid_project", "unreadable_project"],
)
def test_tasks_listed_with_error_from_reload(
    temp_pyproject, poe_app, capfd, broken_file, broken_content, error, expected_tasks
):
    project = temp_pyproject("""
        [tool.poe]
        include = ["first.toml", "second.toml"]
        tasks.main = "poe_test_echo main"
    """)
    (project / "first.toml").write_text('tool.poe.tasks.one = "poe_test_echo one"')
    (project / "second.toml").write_text('tool.poe.tasks.two = "poe_test_echo two"')
    assert poe_app(["two"]) == 0

    valid_content = (project / broken_file).read_text()
    (project / broken_file).write_text(broken_content)
    assert poe_app(["two"]) == 1
    output = poe_app.io.output.getvalue()
    assert error in output
    task_list = output.partition("Configured tasks:\n")[2]
    assert [line.strip() for line in task_list.strip().splitlines()] == expected_tasks

    # The failed load leaves nothing behind that breaks the next one
    (project / broken_file).write_text(valid_content)
    assert poe_app(["two"]) == 0
    assert capfd.readouterr().out.splitlines() == ["two", "two"]


def test_directory_option_only_applies_to_one_call(
    temp_pyproject, other_project, poe_app, capfd
):
    temp_pyproject("""
        [tool.poe.tasks]
        where.expr = "'main project'"
    """)
    (other_project / "pyproject.toml").write_text("""
        [tool.poe.tasks]
        where.expr = "'other project'"
    """)
    assert poe_app(["where"]) == 0
    assert poe_app(["-C", str(other_project), "where"]) == 0
    assert poe_app(["where"]) == 0
    assert capfd.readouterr().out.splitlines() == [
        "main project",
        "other project",
        "main project",
    ]


def test_relative_cwd_is_not_affected_by_changing_directory(
    temp_pyproject, other_project, monkeypatch, capfd
):
    monkeypatch.delenv("POE_PROJECT_DIR", raising=False)
    project = temp_pyproject("""
        [tool.poe.tasks]
        where.expr = "'main project'"
    """)
    (other_project / "pyproject.toml").write_text("""
        [tool.poe.tasks]
        where.expr = "'other project'"
    """)
    monkeypatch.chdir(project)
    poe_app = PoeThePoet(cwd=".", output=StringIO())
    assert poe_app(["where"]) == 0
    monkeypatch.chdir(other_project)
    assert poe_app(["where"]) == 0
    assert capfd.readouterr().out.splitlines() == ["main project", "main project"]


def test_include_script_results_are_not_shared_between_projects(
    temp_pyproject, other_project, poe_app, capfd
):
    config = """
        [tool.poe]
        include_script = "packaged:tasks"
    """
    script = "def tasks():\n    return {'tasks': {'where': {'expr': '\"%s\"'}}}\n"
    project = temp_pyproject(config)
    (project / "packaged.py").write_text(script % "main project")
    (other_project / "pyproject.toml").write_text(config)
    (other_project / "packaged.py").write_text(script % "other project")

    assert poe_app(["where"]) == 0
    assert poe_app(["-C", str(other_project), "where"]) == 0
    assert capfd.readouterr().out.splitlines() == ["main project", "other project"]


def test_verbosity_flags_only_apply_to_one_call(temp_pyproject, poe_app):
    temp_pyproject("""
        [tool.poe.tasks]
        greet = "poe_test_echo hi"
    """)

    def get_verbosity_output(*flags: str) -> str:
        poe_app.io.output.seek(0)
        poe_app.io.output.truncate()
        assert poe_app([*flags, "greet"]) == 0
        return poe_app.io.output.getvalue()

    default_output = get_verbosity_output()
    assert default_output == "Poe => poe_test_echo hi\n"
    assert get_verbosity_output("-q") == ""
    assert get_verbosity_output() == default_output

    # Verbosity set from python applies to every call, and takes precedence over flags
    poe_app.modify_verbosity(-1)
    assert get_verbosity_output("-v") == ""
    assert get_verbosity_output() == ""
