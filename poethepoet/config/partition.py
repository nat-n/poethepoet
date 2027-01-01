from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING, Annotated, Any, Literal, TypedDict, get_args

from ..exceptions import ConfigValidationError
from ..options import NoValue, PoeOptions
from ..options.annotations import Metadata, option_annotation, register_type_alias
from .primitives import EmptyDict, EnvDefault, ExecutorConfig

if TYPE_CHECKING:
    from pathlib import Path

    from ..task.base import TaskDef
    from .primitives import EnvfileOption


ShellInterpreter = Literal[
    "posix",
    "sh",
    "bash",
    "zsh",
    "fish",
    "pwsh",  # powershell >= 6
    "powershell",  # any version of powershell
    "python",
]
# Register the alias for the PoeOptions annotation system (the helper returns
# the alias unchanged, but assigning it inline confuses mypy when the name is
# later used as a type annotation in this same module).
register_type_alias("ShellInterpreter", ShellInterpreter)

# Derived from the Literal so the tuple and the type stay in lockstep.
KNOWN_SHELL_INTERPRETERS: tuple[str, ...] = get_args(ShellInterpreter)

_GROUP_NAME_PATTERN = re.compile(r"^[\w-]+$")


@option_annotation
class IncludeScriptItem(TypedDict):
    script: str
    """
    A reference to a Python callable that returns toml or json-like config to be
    merged into the project config.
    """

    cwd: Annotated[str, Metadata(pattern=r"\S")]
    """
    Specify the working directory for resolving relative paths referenced by the
    included script.
    """

    executor: str | dict
    """
    Configure the executor used when invoking the include_script callable.
    """


IncludeScriptItem.__optional_keys__ = frozenset({"cwd", "executor"})


@option_annotation
class IncludeItem(TypedDict):
    path: str
    """
    The path to the toml, yaml, or json config file to include, relative to the
    parent config file.
    """

    cwd: Annotated[str, Metadata(pattern=r"\S")]
    """
    Specify the working directory for resolving relative paths referenced by the
    included config.
    """

    recursive: bool
    """
    If true, includes declared in the included file will also be loaded.
    """


IncludeItem.__optional_keys__ = frozenset({"cwd", "recursive"})


@option_annotation
class TaskGroup(TypedDict):
    heading: str
    """
    A human-readable name for the group displayed in the help output.
    """

    executor: Mapping[str, str | Sequence[str] | bool] | str | None = None  # type: ignore[misc]
    """
    Configure the executor used by tasks within this group.
    """

    tasks: Mapping[str, Any] = EmptyDict  # type: ignore[misc]
    """
    The tasks defined within this group.
    """


TaskGroup.__optional_keys__ = frozenset({"heading", "executor", "tasks"})


class GroupConfig:
    name: str
    heading: str
    executor: dict | None

    def __init__(
        self,
        name: str,
        group_def: Mapping[str, Any],
    ):
        # Values are type checked by config validation, but this may also be
        # instantiated from unvalidated config in order to display help after a
        # validation error, so tolerate invalid values here.
        self.name = name
        heading = group_def.get("heading", name)
        self.heading = heading if isinstance(heading, str) else name
        executor = ExecutorConfig.wrap(group_def.get("executor"), f"group {name!r}")
        self.executor = executor if isinstance(executor, ExecutorConfig) else None


class TaskConfig:
    name: str
    task_def: TaskDef
    partition: ConfigPartition
    group: GroupConfig | None

    def __init__(
        self,
        name: str,
        task_def: TaskDef,
        partition: ConfigPartition,
        group: GroupConfig | None = None,
    ):
        self.name = name
        self.task_def = task_def
        self.partition = partition
        self.group = group

    def get(self, key: str, default: Any = None):
        """
        Get task option
        """
        if isinstance(self.task_def, dict):
            return self.task_def.get(key, default)
        return default

    @property
    def help_text(self) -> str:
        """
        The task's help text, or an empty string if it is unset or invalid.
        """
        if isinstance(help_text := self.get("help", ""), str):
            return help_text
        return ""


class ConfigPartition:
    options: PoeOptions
    full_config: Mapping[str, Any]
    poe_options: Mapping[str, Any]
    path: Path
    _project_dir: Path
    _cwd: Path | None

    ConfigOptions: type[PoeOptions]
    is_primary: bool = False

    def __init__(
        self,
        full_config: Mapping[str, Any],
        path: Path,
        project_dir: Path | None = None,
        cwd: Path | None = None,
        strict: bool = True,
    ):
        poe_options = (
            full_config["tool"].get("poe", {})
            if isinstance(full_config.get("tool"), Mapping)
            else full_config.get("tool.poe", {})
        )
        if not isinstance(poe_options, Mapping):
            if strict:
                raise ConfigValidationError(
                    "Option 'tool.poe' must be a table, not "
                    f"{type(poe_options).__name__!r}",
                    filename=str(path),
                )
            poe_options = {}
        self.poe_options: Mapping[str, Any] = poe_options
        self.options = next(
            self.ConfigOptions.parse(
                self.poe_options,
                strict=strict,
                # Allow and standard config keys, even if not declared
                # This avoids misguided validation errors on included config
                extra_keys=tuple(ProjectConfig.ConfigOptions.get_fields()),
            )
        )
        self.full_config = full_config
        self.path = path
        self._cwd = cwd
        self._project_dir = project_dir or self.path.parent

    @property
    def cwd(self):
        return self._cwd or self._project_dir

    @property
    def config_dir(self):
        return self._cwd or self.path.parent

    def get(self, key: str, default: Any = NoValue):
        return self.options.get(key, default)

    def collect_tasks(self, strict: bool = True) -> dict[str, TaskConfig]:
        """
        Collect tasks configured in this partition (including from groups).
        """
        # Non-mapping values are skipped here, they are rejected by config validation
        # but may still be present if the config was loaded without strict validation
        tasks = self.get("tasks", {})
        result = {
            task_name: TaskConfig(task_name, task_def, self)
            for task_name, task_def in (
                tasks.items() if isinstance(tasks, Mapping) else ()
            )
        }

        groups = self.get("groups", {})
        for group_name, group_def in (
            groups.items() if isinstance(groups, Mapping) else ()
        ):
            if not isinstance(group_def, Mapping) or not isinstance(
                group_tasks := group_def.get("tasks", {}), Mapping
            ):
                continue
            for task_name, task_def in group_tasks.items():
                if strict and task_name in result:
                    raise ConfigValidationError(
                        f"Config from {self.path} contains task "
                        f"{task_name!r} multiple times, including in group {group_name}"
                    )
                result[task_name] = TaskConfig(
                    task_name, task_def, self, GroupConfig(group_name, group_def)
                )

        return result


class ProjectConfig(ConfigPartition):
    is_primary = True

    class ConfigOptions(PoeOptions):
        """
        Options supported directly under tool.poe in the main config i.e. pyproject.toml
        """

        default_task_type: str = "cmd"
        """
        Sets the default task type for tasks defined as strings. By default, tasks
        are interpreted as shell commands ('cmd'). This can be overridden to
        'script' or other supported types.
        """

        default_array_task_type: str = "sequence"
        """
        When a task is declared as an array (instead of a table), then it is
        interpreted as the default array task type, which will be 'sequence' unless
        otherwise specified.
        """

        default_array_item_task_type: str = "ref"
        """
        When a task is declared as a string inside an array (e.g. inline in a
        sequence task), then it is interpreted as the default array item task type,
        which will be 'ref' unless otherwise specified.
        """

        env: Mapping[str, str | EnvDefault] = EmptyDict
        """
        A map of environment variables to be set for all tasks.
        """

        envfile: str | EnvfileOption | Sequence[str | EnvfileOption] = ()
        """
        Provide one or more env files to be loaded before running tasks. If an
        array is provided, files will be loaded in the given order.
        """

        executor: Mapping[str, str | Sequence[str] | bool] | str = ExecutorConfig(
            {"type": "auto"}, source="the project"
        )
        """
        Configure the executor for running tasks. The type can be 'auto', 'poetry',
        'uv', 'virtualenv', or 'simple', with 'auto' being the default. Some
        executor types accept additional configuration options.
        """

        include: str | IncludeItem | Sequence[str | IncludeItem] = ()
        """
        Specify one or more other toml, yaml, or json files to load tasks from.
        """

        include_script: str | IncludeScriptItem | Sequence[str | IncludeScriptItem] = ()
        """
        Load dynamically generated tasks from one or more python functions.
        """

        max_recursion: Annotated[int, Metadata(minimum=0)] = 0
        """
        Set how many times a task may run within itself, directly or via other tasks.
        By default a task that runs itself fails, rather than recursing forever.
        """

        poetry_command: str = "poe"
        """
        Change the name of the task poe registers with poetry when used as a
        plugin.
        """

        poetry_hooks: Mapping[str, str | Mapping[str, Any]] = EmptyDict
        """
        Register ref tasks to run before or after Poetry commands. Values may be
        reference strings or tables with ref task options, including args.
        """

        shell_interpreter: ShellInterpreter | Sequence[ShellInterpreter] = "posix"
        """
        Change the default shell interpreter for executing shell tasks. Normally,
        tasks are executed using a POSIX shell, but this can be overridden here.
        """

        verbosity: Literal[-2, -1, 0, 1, 2] = 0
        """
        Sets the default verbosity level for all commands, from '-2' (quietest) to
        '2' (most verbose), where '0' is the default level. The command line
        arguments are incremental, with '--quiet' or '-q' decreasing verbosity,
        and '--verbose' or '-v' increasing it.
        """

        tasks: Mapping[str, Any] = EmptyDict
        """
        A mapping of task names to task definitions.
        """

        groups: Mapping[str, TaskGroup] = EmptyDict
        """
        Define groups of tasks to be displayed together in the help output.
        """

        @classmethod
        def normalize(
            cls,
            source: Mapping[str, Any] | list[Mapping[str, Any]],
            strict: bool = True,
        ):
            if isinstance(source, list | tuple):
                raise ConfigValidationError("Expected single config")

            config = dict(source)

            # Normalize executor option:
            if executor := config.get("executor"):
                config["executor"] = ExecutorConfig.wrap(executor, "the project")

            # Normalize group executor options:
            if (groups := config.get("groups")) and isinstance(groups, Mapping):
                for group_def in groups.values():
                    if isinstance(group_def, dict) and isinstance(
                        group_def.get("executor"), str
                    ):
                        group_def["executor"] = {"type": group_def["executor"]}

            # > include_script: Union[str, Sequence[str], Sequence[IncludeScriptItem]]
            #       => list[IncludeScriptItem]
            if include_script := config.get("include_script"):
                config["include_script"] = []
                if not isinstance(include_script, list | tuple):
                    include_script = [include_script]
                for item in include_script:
                    if isinstance(item, str):
                        config["include_script"].append({"script": item})
                    elif isinstance(item, Mapping) and "executor" in item:
                        executor = ExecutorConfig.wrap(
                            item["executor"], f"include_script {item.get('script')!r}"
                        )
                        config["include_script"].append({**item, "executor": executor})
                    else:
                        config["include_script"].append(item)

            config = _normalize_included_config_path(config)

            yield config

        def validate(self):
            """
            Validation rules that don't require any extra context go here.
            """
            super().validate()

            from ..executor import PoeExecutor
            from ..task.base import PoeTask

            # Validate default_task_type value
            if not PoeTask.is_task_type(self.default_task_type, content_type=str):
                raise ConfigValidationError(
                    "Invalid value for option 'default_task_type': "
                    f"{self.default_task_type!r}\n"
                    f"Expected one of {PoeTask.get_task_types(str)!r}"
                )

            # Validate default_array_task_type value (only if user-set;
            # the class default is valid by construction).
            if "default_array_task_type" in self.__dict__:
                valid_array_task_types = PoeTask.get_default_array_task_types()
                if self.default_array_task_type not in valid_array_task_types:
                    raise ConfigValidationError(
                        "Invalid value for option 'default_array_task_type': "
                        f"{self.default_array_task_type!r}\n"
                        f"Expected one of {valid_array_task_types!r}"
                    )

            # Validate default_array_item_task_type value
            if not PoeTask.is_task_type(
                self.default_array_item_task_type, content_type=str
            ):
                raise ConfigValidationError(
                    "Invalid value for option 'default_array_item_task_type': "
                    f"{self.default_array_item_task_type!r}\n"
                    f"Expected one of {PoeTask.get_task_types(str)!r}"
                )

            # Validate default verbosity.
            if self.verbosity < -2 or self.verbosity > 2:
                raise ConfigValidationError(
                    f"Invalid value for option 'verbosity': {self.verbosity!r},\n"
                    "Expected value be between -2 and 2."
                )

            self.validate_env(self.env)

            # Validate executor config
            PoeExecutor.validate_config(self.executor)

            # Validate include_script executor configs
            for include_script in self.include_script:
                if executor := include_script.get("executor"):
                    PoeExecutor.validate_config(executor)

            # Validate group names
            for group_name in self.groups.keys():
                if not _GROUP_NAME_PATTERN.fullmatch(group_name):
                    raise ConfigValidationError(
                        f"Invalid group name {group_name!r}. Group names must contain "
                        "only letters, digits, hyphens, and underscores."
                    )

        @classmethod
        def validate_env(cls, env: Mapping[str, str]):
            # Validate env value
            for key, value in env.items():
                if isinstance(value, dict):
                    if tuple(value.keys()) != ("default",) or not isinstance(
                        value["default"], str
                    ):
                        raise ConfigValidationError(
                            f"Invalid declaration at {key!r} in option 'env': {value!r}"
                        )
                elif not isinstance(value, str):
                    raise ConfigValidationError(
                        f"Value of {key!r} in option 'env' should be a string, "
                        f"but found {type(value).__name__!r}"
                    )

        @classmethod
        def __schema_fragment__(cls, ctx: Any) -> dict[str, Any]:
            """
            Attach enums for the three ``default_*_task_type`` options to
            the default schema fragment, sourced from the same registry
            queries that ``validate()`` uses so the schema can never drift
            from the runtime contract.
            """
            from ..task.base import PoeTask

            fragment = super().__schema_fragment__(ctx)
            properties = fragment["properties"]
            string_task_types = list(PoeTask.get_task_types(content_type=str))
            properties["default_task_type"]["enum"] = string_task_types
            properties["default_array_task_type"]["enum"] = list(
                PoeTask.get_default_array_task_types()
            )
            properties["default_array_item_task_type"]["enum"] = string_task_types
            return fragment


class IncludedConfig(ConfigPartition):
    class ConfigOptions(PoeOptions):
        """
        Options supported directly under tool.poe in included config files
        """

        env: Mapping[str, str | EnvDefault] = EmptyDict
        """
        A map of environment variables to be set for all tasks, not just those
        from the included config.
        """

        envfile: str | EnvfileOption | Sequence[str | EnvfileOption] = ()
        """
        Provide one or more env files to be loaded before running any task, not
        just those from the included config. If an array is provided, files will
        be loaded in the given order.
        """

        tasks: Mapping[str, Any] = EmptyDict
        """
        A mapping of task names to task definitions contributed by this included
        config.
        """

        groups: Mapping[str, TaskGroup] = EmptyDict
        """
        Define groups of tasks contributed by this included config.
        """

        include: str | IncludeItem | Sequence[str | IncludeItem] = ()
        """
        Specify one or more other toml, yaml, or json files to load tasks from.
        """

        @classmethod
        def normalize(
            cls,
            source: Mapping[str, Any] | list[Mapping[str, Any]],
            strict: bool = True,
        ):
            if isinstance(source, (list, tuple)):
                raise ConfigValidationError("Expected single config")

            yield _normalize_included_config_path(dict(source))

        def validate(self):
            """
            Validation rules that don't require any extra context go here.
            """
            super().validate()

            # Apply same validation to env option as for the main config
            ProjectConfig.ConfigOptions.validate_env(self.env)


class PackagedConfig(ConfigPartition):
    class ConfigOptions(PoeOptions):
        """
        Options supported directly under tool.poe in config generated by a function call
        """

        env: Mapping[str, str | EnvDefault] = EmptyDict
        """
        A map of environment variables to be set for all tasks, not just those
        from the packaged config.
        """

        envfile: str | EnvfileOption | Sequence[str | EnvfileOption] = ()
        """
        Provide one or more env files to be loaded before running any task, not
        just those from the packaged config. If an array is provided, files will
        be loaded in the given order.
        """

        tasks: Mapping[str, Any] = EmptyDict
        """
        A mapping of task names to task definitions contributed by this packaged
        config.
        """

        groups: Mapping[str, TaskGroup] = EmptyDict
        """
        Define groups of tasks contributed by this packaged config.
        """

        def validate(self):
            """
            Validation rules that don't require any extra context go here.
            """
            super().validate()

            # Apply same validation to env option as for the main config
            ProjectConfig.ConfigOptions.validate_env(self.env)


def _normalize_included_config_path(config: dict) -> dict:
    """
    Normalize include options if set:
    > include: Union[str, Sequence[str], Mapping[str, str]] => list[dict]
    """

    if includes := config.get("include"):
        if isinstance(includes, dict | str):
            includes = [includes]
        if isinstance(includes, list | tuple):
            config["include"] = [
                {"path": item} if isinstance(item, str) else item for item in includes
            ]

    return config
