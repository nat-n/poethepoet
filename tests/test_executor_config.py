"""Tests for the ExecutorConfig type that executor options are held in."""

import copy
import pickle

import pytest

from poethepoet.config import PoeConfig
from poethepoet.config.partition import GroupConfig, ProjectConfig
from poethepoet.config.primitives import ExecutorConfig
from poethepoet.task.base import TaskSpecFactory


@pytest.fixture
def executor_config():
    return ExecutorConfig({"type": "uv", "with": ["pytest"]}, source="group 'grp'")


@pytest.mark.parametrize(
    "change",
    [
        lambda config: config.__setitem__("type", "simple"),
        lambda config: config.__delitem__("type"),
        lambda config: config.update(type="simple"),
        lambda config: config.pop("type"),
        lambda config: config.popitem(),
        lambda config: config.setdefault("python", "3.12"),
        lambda config: config.clear(),
        lambda config: config.__ior__({"python": "3.12"}),
    ],
    ids=[
        "setitem",
        "delitem",
        "update",
        "pop",
        "popitem",
        "setdefault",
        "clear",
        "ior",
    ],
)
def test_executor_config_cannot_be_changed(executor_config, change):
    """
    An executor config can't be changed once created
    """
    with pytest.raises(TypeError, match="can't be changed once created"):
        change(executor_config)
    assert executor_config == {"type": "uv", "with": ["pytest"]}


@pytest.mark.parametrize(
    "make_copy",
    [
        lambda config: config.copy(),
        lambda config: config | {},
        copy.copy,
        copy.deepcopy,
        lambda config: pickle.loads(pickle.dumps(config)),
    ],
    ids=["copy_method", "or", "copy", "deepcopy", "pickle"],
)
def test_executor_config_copies_keep_source(executor_config, make_copy):
    """
    Copies of an executor config are executor configs with the same source
    """
    result = make_copy(executor_config)
    assert isinstance(result, ExecutorConfig)
    assert result == executor_config
    assert result.source == "group 'grp'"


def test_executor_config_or_adds_options(executor_config):
    """
    Combining an executor config with other options gives a new executor config
    """
    result = executor_config | {"python": "3.12"}
    assert result == {"type": "uv", "with": ["pytest"], "python": "3.12"}
    assert result.source == "group 'grp'"
    assert "python" not in executor_config


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("simple", {"type": "simple"}),
        ({"type": "uv", "isolated": True}, {"type": "uv", "isolated": True}),
    ],
    ids=["string", "table"],
)
def test_executor_config_wrap(value, expected):
    """
    An executor option given as a type name or a table is wrapped with its source
    """
    result = ExecutorConfig.wrap(value, "the project")
    assert isinstance(result, ExecutorConfig)
    assert result == expected
    assert result.source == "the project"


def test_executor_config_wrap_leaves_invalid_values():
    """
    Other values are left as they are, for option validation to report
    """
    assert ExecutorConfig.wrap(5, "the project") == 5


@pytest.mark.parametrize(
    "project_options",
    [{}, {"executor": "simple"}, {"executor": {"type": "uv", "isolated": True}}],
    ids=["default", "string", "table"],
)
def test_project_executor_config_source(project_options):
    """
    The project's executor config, including the default, knows its source
    """
    options = next(ProjectConfig.ConfigOptions.parse(project_options))
    assert isinstance(options.executor, ExecutorConfig)
    assert options.executor.source == "the project"


def test_include_script_executor_config_source():
    """
    An include_script item's executor config knows its source
    """
    options = next(
        ProjectConfig.ConfigOptions.parse(
            {"include_script": [{"script": "pkg:tasks", "executor": "simple"}]}
        )
    )
    executor = options.include_script[0]["executor"]
    assert isinstance(executor, ExecutorConfig)
    assert executor == {"type": "simple"}
    assert executor.source == "include_script 'pkg:tasks'"


@pytest.mark.parametrize("executor", ["simple", {"type": "simple"}])
def test_group_executor_config_source(executor):
    """
    A group's executor config knows its source
    """
    group = GroupConfig("grp", {"executor": executor})
    assert isinstance(group.executor, ExecutorConfig)
    assert group.executor == {"type": "simple"}
    assert group.executor.source == "group 'grp'"


def test_task_executor_config_source(temp_pyproject):
    """
    A task's executor config, including an inline subtask's, knows its source
    """
    project_path = temp_pyproject(
        """
        [tool.poe.tasks]
        show = { cmd = "poe_test_echo x", executor = "simple" }
        composite = [{ cmd = "poe_test_echo x", executor = { type = "simple" } }]
        """
    )
    config = PoeConfig(cwd=project_path)
    config.load_sync()
    specs = TaskSpecFactory(config)

    executor = specs.get("show").options.executor
    assert isinstance(executor, ExecutorConfig)
    assert executor.source == "task 'show'"

    subtask_executor = specs.get("composite").subtasks[0].options.executor
    assert isinstance(subtask_executor, ExecutorConfig)
    assert subtask_executor.source == "task 'composite[0]'"
