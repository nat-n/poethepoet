"""
Tests for running poe with config that is passed in from python, in which case it isn't
loaded from the project config file.
"""

from io import StringIO

import pytest

from poethepoet.app import PoeThePoet
from poethepoet.config import PoeConfig

GIVEN_CONFIG = {
    "executor": "simple",
    "tasks": {"where": {"expr": "'given config'"}},
}


@pytest.fixture
def other_project(tmp_path):
    """
    Return a directory for a second project, with its own config file
    """
    project = tmp_path / "other"
    project.mkdir()
    (project / "pyproject.toml").write_text("""
        [tool.poe.tasks]
        where.expr = "'other project'"
    """)
    return project


@pytest.fixture
def loaded_config(temp_pyproject, monkeypatch):
    """
    Return a function to load config the way the poetry plugin does at startup
    """
    monkeypatch.delenv("POE_PROJECT_DIR", raising=False)

    def load_config(content: str) -> PoeConfig:
        config = PoeConfig(cwd=temp_pyproject(content))
        config.load_sync(strict=False)
        return config

    return load_config


def test_given_config_works_without_a_config_file(run_poe, tmp_path):
    result = run_poe("where", cwd=tmp_path, config=GIVEN_CONFIG)
    assert result.code == 0
    assert result.stdout == "given config\n"


def test_given_config_is_used_instead_of_any_config_file(
    run_poe, temp_pyproject, other_project
):
    project = temp_pyproject("""
        [tool.poe.tasks]
        where.expr = "'config file'"
    """)
    for args, env in (
        ([], {}),
        (["-C", str(other_project)], {}),
        ([], {"POE_PROJECT_DIR": str(other_project)}),
    ):
        result = run_poe(*args, "where", cwd=project, config=GIVEN_CONFIG, env=env)
        assert result.stdout == "given config\n"


@pytest.mark.parametrize(
    ("option", "value", "error"),
    [
        ("unknown", 1, "Unrecognized option 'unknown'"),
        ("verbosity", "loud", "Option 'verbosity' must be one of"),
    ],
)
def test_given_config_is_validated(run_poe, tmp_path, option, value, error):
    result = run_poe("where", cwd=tmp_path, config={**GIVEN_CONFIG, option: value})
    assert result.code == 1
    assert error in result.capture
    assert result.stdout == ""


def test_given_config_includes_files_relative_to_cwd(tmp_path, monkeypatch, capfd):
    monkeypatch.setenv("LIBS", "base")
    (tmp_path / "included.toml").write_text("""
        [tool.poe]
        env = {LIBS = "${LIBS}:lib"}
        envfile = "included.env"
        [tool.poe.tasks.show]
        expr = "${LIBS} + ' ' + ${FROM_FILE}"
    """)
    (tmp_path / "included.env").write_text("FROM_FILE=file")
    poe = PoeThePoet(
        cwd=tmp_path,
        config={"executor": "simple", "include": "included.toml"},
        output=StringIO(),
    )
    for _ in range(2):
        assert poe(["show"]) == 0
        assert capfd.readouterr().out.splitlines() == ["base:lib file"]


@pytest.mark.parametrize(
    ("pyproject", "lock_file", "expected"),
    [
        ("[tool.poetry]", None, "poetry"),
        ("[project]", "poetry.lock", "poetry"),
        ("[tool.uv]", None, "uv"),
        ("[project]", "uv.lock", "uv"),
        ("[project]", None, None),
        ("[project", "uv.lock", None),
        ("tool = 1", None, None),
        (None, "uv.lock", None),
    ],
)
def test_project_type_is_detected_for_given_config(
    tmp_path, pyproject, lock_file, expected
):
    if pyproject is not None:
        (tmp_path / "pyproject.toml").write_text(pyproject)
    if lock_file is not None:
        (tmp_path / lock_file).touch()
    config = PoeConfig(cwd=tmp_path, table={"tasks": {}})
    config.load_sync()
    assert config.is_poetry_project == (expected == "poetry")
    assert config.is_uv_project == (expected == "uv")


def test_given_config_may_contain_tuples(tmp_path):
    (tmp_path / "included.toml").write_text("""
        [tool.poe.tasks]
        from_file = "poe_test_echo"
    """)
    (tmp_path / "packaged.py").write_text(
        "def tasks():\n    return {'tasks': {'from_script': 'poe_test_echo'}}\n"
    )
    config = PoeConfig(
        cwd=tmp_path,
        table={
            "executor": "simple",
            "include": ("included.toml",),
            "include_script": ("packaged:tasks",),
            "shell_interpreter": ("posix", "python"),
        },
    )
    config.load_sync()
    assert list(config.task_names) == ["from_file", "from_script"]
    assert config.shell_interpreter == ("posix", "python")


def test_config_that_was_not_loaded_is_read_for_each_call(
    temp_pyproject, other_project, monkeypatch, capfd
):
    monkeypatch.delenv("POE_PROJECT_DIR", raising=False)
    content = """
        [tool.poe.tasks]
        where.expr = "'main project'"
        [tool.poe]
    """
    project = temp_pyproject(content + 'verbosity = "loud"')
    poe = PoeThePoet(config=PoeConfig(cwd=project), output=StringIO())
    assert poe(["where"]) == 1

    temp_pyproject(content)
    assert poe(["where"]) == 0
    assert poe(["-C", str(other_project), "where"]) == 0
    assert poe(["where"]) == 0
    assert capfd.readouterr().out.splitlines() == [
        "main project",
        "other project",
        "main project",
    ]


def test_already_loaded_config_is_not_read_again(loaded_config, temp_pyproject, capfd):
    config = loaded_config("""
        [tool.poe.tasks]
        where.expr = "'first version'"
    """)
    temp_pyproject("""
        [tool.poe.tasks]
        where.expr = "'second version'"
    """)
    poe = PoeThePoet(config=config, output=StringIO())
    assert poe(["where"]) == 0
    assert capfd.readouterr().out.splitlines() == ["first version"]

    # It can still be refreshed explicitly
    config.load_sync()
    assert poe(["where"]) == 0
    assert capfd.readouterr().out.splitlines() == ["second version"]


@pytest.mark.parametrize(
    ("option", "error"),
    [
        ("unknown = 1", "Unrecognized option 'unknown'"),
        ('verbosity = "loud"', "Option 'verbosity' must be one of"),
        (
            'include_script = "missing_module:tasks"',
            "include_script subprocess returned non-zero for 'missing_module:tasks'",
        ),
    ],
)
def test_errors_tolerated_when_config_was_loaded_are_reported(
    loaded_config, capfd, option, error
):
    config = loaded_config(f"""
        [tool.poe]
        {option}
        executor = "simple"
        tasks.where.expr = "'ran'"
    """)
    poe = PoeThePoet(config=config, output=StringIO())
    assert poe(["where"]) == 1
    assert error in poe.io.output.getvalue()
    assert capfd.readouterr().out == ""
