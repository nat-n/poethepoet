from __future__ import annotations

import asyncio
import re
import sys
from collections.abc import Callable, Iterator, Mapping, Sequence
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Any, ClassVar, Literal, NamedTuple

from ..config.primitives import EmptyDict, EnvDefault, EnvfileOption
from ..exceptions import ConfigValidationError, ExecutionError, PoeException
from ..executor.task_run import PoeTaskRun
from ..io import PoeIO
from ..options import PoeOptions
from ..options.annotations import Metadata

if TYPE_CHECKING:
    from ..config import ConfigPartition, PoeConfig
    from ..config.partition import GroupConfig
    from ..context import RunContext
    from ..env.task_env import TaskEnv
    from ..helpers.parse.core import AstNode
    from ..ui import PoeUi
    from .args import PoeTaskArgs


_TASK_NAME_PATTERN = re.compile(r"^[^\W\d][\w:+-]*$")


class MetaPoeTask(type):
    """
    This metaclass makes all descendants of PoeTask (task types) register themselves on
    declaration and validates that they include the expected class attributes.
    """

    def __init__(cls, *args):
        super().__init__(*args)
        if cls.__name__ == "PoeTask":
            return

        assert isinstance(getattr(cls, "__key__", None), str)
        assert issubclass(getattr(cls, "TaskOptions", None), PoeOptions)
        PoeTask._PoeTask__task_types[cls.__key__] = cls

        # Give each TaskSpec a reference to its parent PoeTask
        if "TaskSpec" in cls.__dict__:
            cls.TaskSpec.task_type = cls


TaskContent = str | Sequence[str | Mapping[str, Any]]
TaskDef = str | Mapping[str, Any] | Sequence[str | Mapping[str, Any]]


class TaskSpecFactory:
    __cache: dict[str, PoeTask.TaskSpec]
    config: PoeConfig

    def __init__(self, config: PoeConfig, validate_on_get: bool = False):
        """
        If validate_on_get is true then specs are loaded lazily, and each named spec is
        validated the first time it is looked up, rather than all specs up front.
        """
        self.__cache = {}
        self.config = config
        self._validate_on_get = validate_on_get
        self._validated: set[str] = set()

    def __contains__(self, other) -> bool:
        if other in self.__cache:
            return True
        # Lazily loaded specs are not all in the cache, so check the config too
        return self._validate_on_get and self.config.lookup_task(other) is not None

    def get(
        self,
        task_name: str,
        task_def: TaskDef | None = None,
        task_type: str | None = None,
        parent: PoeTask.TaskSpec | None = None,
    ) -> PoeTask.TaskSpec:
        if task_def and parent:
            # This is probably a subtask and will be cached by the parent task_spec
            if not task_type and not (
                task_type := PoeTask.resolve_task_type(task_def, self.config)
            ):
                raise ConfigValidationError(
                    "Task definition must be a string, a list, or a table including "
                    "exactly one task key\n"
                    f"Available task keys: {set(PoeTask.get_task_types())!r}",
                    task_name=task_name,
                )
            return self.create(
                task_name,
                task_type,
                task_def,
                source=parent.source,
                parent=parent,
                group=parent.group,
            )

        try:
            if task_name not in self.__cache:
                self.load(task_name)

            task_spec = self.__cache[task_name]
            if self._validate_on_get and task_name not in self._validated:
                # Mark as validated first so that recursive lookups terminate
                self._validated.add(task_name)
                try:
                    task_spec.validate(self.config, self)
                except BaseException:
                    # A failed validation must not count as a pass for later lookups
                    self._validated.discard(task_name)
                    raise
        except ConfigValidationError as error:
            if self._validate_on_get:
                # The looked up task is invalid, so the task whose validation looked
                # it up must not claim the error
                error.task_name_is_final = True
            raise
        return task_spec

    def create(
        self,
        task_name: str,
        task_type: str,
        task_def: TaskDef,
        source: ConfigPartition,
        parent: PoeTask.TaskSpec | None = None,
        group: GroupConfig | None = None,
    ) -> PoeTask.TaskSpec:
        """
        A parent task should be provided when this task is defined inline within another
        task, for example as part of a sequence.
        """
        if not isinstance(task_def, dict):
            task_def = {task_type: task_def}

        task_spec_cls = PoeTask.lookup_task_spec_cls(task_type)
        return task_spec_cls(
            name=task_name,
            task_def=task_def,
            factory=self,
            source=source,
            parent=parent,
            group=group,
        )

    def load_all(self):
        for task_name in self.config.get_tasks().keys():
            self.load(task_name)
        return self

    def get_poetry_hook(self, name: str) -> PoeTask.TaskSpec | None:
        """
        Resolve a hook as an anonymous ref task, outside the named task registry.
        """
        source = self.config._project_config
        if (definition := source.options.poetry_hooks.get(name)) is None:
            return None
        label = f"poetry_hooks.{name}"
        definition = {"ref": definition} if isinstance(definition, str) else definition
        if "ref" not in definition:
            raise ConfigValidationError(
                "A poetry hook must be a ref task: use a task reference string "
                "or a table with a 'ref' key",
                task_name=label,
            )
        spec = self.create(label, "ref", definition, source=source)
        spec.is_anonymous = True
        return spec

    def load(self, task_name: str):
        task = self.config.lookup_task(task_name)
        if task is None:
            raise PoeException(f"Cannot instantiate unknown task {task_name!r}")

        task_def = task.task_def

        task_type = PoeTask.resolve_task_type(task_def, self.config)
        if not task_type:
            raise ConfigValidationError(
                "Task definition must be a string, a list, or a table including exactly"
                " one task key\n"
                f"Available task keys: {set(PoeTask.get_task_types())!r}",
                task_name=task_name,
                filename=(
                    None if task.partition.is_primary else str(task.partition.path)
                ),
            )

        self.__cache[task_name] = self.create(
            task_name, task_type, task_def, source=task.partition, group=task.group
        )

    def __iter__(self):
        return iter(self.__cache.values())


class TaskContext(NamedTuple):
    """
    Collection of contextual config inherited from a parent task to a child task
    """

    config: PoeConfig
    cwd: str
    io: PoeIO
    ui: PoeUi
    specs: TaskSpecFactory
    quiet_arg_usage: bool = False
    """
    If true, a failure to parse this task's arguments reports argparse's message as a
    cause of the error, instead of printing its usage text. This applies only to the
    direct target of a cross-project ref, so it is not inherited by child tasks.
    """

    @property
    def verbosity(self) -> int:
        return self.io.verbosity

    @classmethod
    def from_task(cls, parent_task: PoeTask, task_spec: PoeTask.TaskSpec):
        return cls(
            config=parent_task.ctx.config,
            cwd=str(parent_task.spec.options.get("cwd", parent_task.ctx.cwd)),
            specs=parent_task.ctx.specs,
            io=PoeIO(
                parent=parent_task.ctx.io,
                baseline_verbosity=task_spec.options.get(
                    "verbosity", parent_task.ctx.io._baseline_verbosity
                ),
            ),
            ui=parent_task.ctx.ui,
        )


class PoeTask(metaclass=MetaPoeTask):
    __key__: ClassVar[str]
    __content_type__: ClassVar[type] = str

    class TaskOptions(PoeOptions):
        args: dict | list | None = None
        """
        Define CLI options, positional arguments, or flags that this task should
        accept.
        """

        capture_stdout: str | None = None
        """
        Redirects the task output to a file with the given path. Supports
        environment variable interpolation.
        """

        cwd: Annotated[str, Metadata(pattern=r"\S")] | None = None
        """
        Specify the current working directory that this task should run with. This
        can be a relative path from the project root or an absolute path, and
        environment variables can be used in the format ${VAR_NAME}.
        """

        deps: Sequence[Annotated[str, Metadata(pattern=r"\S")]] | None = None
        """
        A list of task invocations that will be executed before this one. Each item
        in the list is a reference to another task defined within the tasks object.
        """

        env: Mapping[str, str | EnvDefault] = EmptyDict
        """
        A map of environment variables to be set for this task.
        """

        envfile: str | EnvfileOption | Sequence[str | EnvfileOption] = ()
        """
        Provide one or more env files to be loaded before running this task. If an
        array is provided, files will be loaded in the given order.
        """

        executor: Mapping[str, str | Sequence[str] | bool] | str | None = None
        """
        Configure the executor type for running tasks. Can be 'auto', 'poetry',
        'uv', 'virtualenv', or 'simple', with 'auto' being the default.
        """

        help: str | None = None
        """
        Help text to be displayed next to the task name in the documentation when
        poe is run without specifying a task.
        """

        uses: Mapping[str, Annotated[str, Metadata(pattern=r"\S")]] | None = None
        """
        Allows this task to use the output of other tasks which are executed first.
        The values are references to the names of the tasks, and the keys are
        environment variables by which the results of those tasks will be
        accessible in this task.
        """

        uses_env: (
            Annotated[str, Metadata(pattern=r"\S")]
            | Sequence[Annotated[str, Metadata(pattern=r"\S")]]
        ) = ()
        """
        Allows this task to use the output of other tasks which are executed first,
        and their output is parsed like an env file to get zero or more environment
        variables which will be accessible in this task.
        The referenced task(s) determine(s) which variables (if any) are set.
        """

        verbosity: Literal[-2, -1, 0, 1, 2] | None = None
        """
        Specify the verbosity level for this task, from -2 (least verbose) to 2
        (most verbose), overriding the project level verbosity setting, which
        defaults to 0.
        """

        def validate(self):
            """
            Validation rules that don't require any extra context go here.
            """
            if (executor := self.get("executor")) is not None:
                from ..executor import PoeExecutor

                PoeExecutor.validate_partial_config(executor, option="executor")

        @classmethod
        def normalize(
            cls,
            source: Mapping[str, Any] | list[Mapping[str, Any]],
            strict: bool = True,
        ):
            """
            if executor is provided as just a string, then expand it to a dict with type
            """

            for item in super().normalize(source, strict):
                item = dict(item)

                # Normalize executor option:
                # > Mapping[str, str | Sequence[str] | bool] | str | None
                #     => Mapping[str, str | Sequence[str | bool] | bool]
                if isinstance((executor := item.get("executor")), str):
                    item["executor"] = {"type": executor}

                yield item

    class TaskSpec:
        name: str
        content: TaskContent
        options: PoeTask.TaskOptions
        task_type: type[PoeTask]
        source: ConfigPartition
        parent: PoeTask.TaskSpec | None = None
        group: GroupConfig | None = None
        is_anonymous: bool = False

        def __init__(
            self,
            name: str,
            task_def: dict[str, Any],
            factory: TaskSpecFactory,
            source: ConfigPartition,
            *,
            parent: PoeTask.TaskSpec | None = None,
            group: GroupConfig | None = None,
        ):
            self.name = name
            self.content = task_def[self.task_type.__key__]
            self.options = self._parse_options(task_def)
            self.source = source
            self.parent = parent
            self.group = group

        def _parse_options(self, task_def: dict[str, Any]) -> PoeTask.TaskOptions:
            if "executor" in task_def:
                from ..config.primitives import ExecutorConfig

                executor = ExecutorConfig.wrap(
                    task_def["executor"], f"task {self.name!r}"
                )
                task_def = {**task_def, "executor": executor}
            try:
                return next(  # type: ignore[return-value]
                    self.task_type.TaskOptions.parse(
                        task_def, extra_keys=(self.task_type.__key__,)
                    )
                )
            except ConfigValidationError as error:
                error.task_name = self.name
                raise

        def get_task_env(
            self,
            parent_env: TaskEnv,
            io: PoeIO,
            resolve_dependency_values: (
                Callable[[TaskEnv], Mapping[str, str]] | None
            ) = None,
        ) -> TaskEnv:
            """
            Resolve the TaskEnv for this task, relative to the given parent_env.

            resolve_dependency_values is called with the env as it is after the task's
            envfiles are applied, so values from uses_env output can reference them.
            """

            result = parent_env.clone(io=io)
            result.set("POE_CONF_DIR", str(self.source.config_dir))

            # Precedence, lowest first: parent env, envfile, uses/uses_env, env
            result.apply_envfiles(
                envfile_option=self.options.get("envfile"),
                config_dir=self.source.config_dir,
                config_working_dir=self.source.cwd,
            )
            if resolve_dependency_values and (
                dependency_values := resolve_dependency_values(result)
            ):
                result.update(dependency_values)
            result.apply_env_vars(
                config_env=self.options.get("env"),
                config_dir=self.source.config_dir,
            )

            return result

        @property
        def has_args(self) -> bool:
            """
            Returns True if this task has arguments defined.
            """
            return self.options.args is not None

        def get_args(self, io: PoeIO) -> PoeTaskArgs | None:
            if self.options.args:
                from .args import PoeTaskArgs

                return PoeTaskArgs(self.options.args, self.name, io=io)
            return None

        def create_task(
            self,
            invocation: tuple[str, ...],
            ctx: TaskContext,
            capture_stdout: str | Path | bool = False,
        ) -> PoeTask:
            return self.task_type(
                spec=self,
                invocation=invocation,
                capture_stdout=capture_stdout,
                ctx=ctx,
            )

        def validate(self, config: PoeConfig, task_specs: TaskSpecFactory):
            try:
                self._base_validations(config, task_specs)
                self._task_validations(config, task_specs)
            except ConfigValidationError as error:
                if not error.task_name_is_final:
                    error.task_name = self.name
                raise

        def _base_validations(self, config: PoeConfig, task_specs: TaskSpecFactory):
            """
            Perform validations on this TaskSpec that apply to all task types
            """
            if (
                not self.parent
                and not self.is_anonymous
                and not _TASK_NAME_PATTERN.match(self.name)
            ):
                raise ConfigValidationError(
                    "Task names must start with a letter or underscore and contain "
                    "only alphanumeric characters, colon, underscore, dash, or plus."
                )

            if not isinstance(self.content, self.task_type.__content_type__):
                raise ConfigValidationError(
                    f"Content for {self.task_type.__name__} must be a "
                    f"{self.task_type.__content_type__.__name__}"
                )

            if self.options.deps:
                for dep in self.options.deps:
                    dep_task_name = self._get_referenced_task_name("deps", dep)
                    if dep_task_name not in task_specs:
                        raise ConfigValidationError(
                            "'deps' option includes reference to unknown task: "
                            f"{dep_task_name!r}"
                        )

                    if task_specs.get(dep_task_name).options.get("use_exec", False):
                        raise ConfigValidationError(
                            f"'deps' option includes reference to task with "
                            f"'use_exec' set to true: {dep_task_name!r}"
                        )

            if self.options.uses:
                from ..helpers import is_valid_env_var

                for key, dep in self.options.uses.items():
                    if not is_valid_env_var(key):
                        raise ConfigValidationError(
                            f"'uses' option includes invalid key: {key!r}"
                        )

                    dep_task_name = self._get_referenced_task_name("uses", dep)
                    if dep_task_name not in task_specs:
                        raise ConfigValidationError(
                            "'uses' options includes reference to unknown task: "
                            f"{dep_task_name!r}"
                        )

                    referenced_task = task_specs.get(dep_task_name)
                    if referenced_task.options.get("use_exec", False):
                        raise ConfigValidationError(
                            f"'uses' option references task with 'use_exec' set to "
                            f"true: {dep_task_name!r}"
                        )
                    if not referenced_task.accepts_option("capture_stdout", task_specs):
                        raise ConfigValidationError(
                            "'uses' option references task that does not support "
                            f"output capture: {dep_task_name!r}"
                        )
                    if referenced_task.options.get("capture_stdout"):
                        raise ConfigValidationError(
                            f"'uses' option references task with 'capture_stdout' "
                            f"option set: {dep_task_name!r}"
                        )

            if uses_env := self.options.uses_env:
                if isinstance(uses_env, str):
                    uses_env = (uses_env,)
                for dep in uses_env:
                    dep_task_name = self._get_referenced_task_name("uses_env", dep)
                    if dep_task_name not in task_specs:
                        raise ConfigValidationError(
                            "'uses_env' option includes reference to unknown task: "
                            f"{dep_task_name!r}"
                        )

                    referenced_task = task_specs.get(dep_task_name)
                    if referenced_task.options.get("use_exec", False):
                        raise ConfigValidationError(
                            f"'uses_env' option references task with 'use_exec' set "
                            f"to true: {dep_task_name!r}"
                        )
                    if not referenced_task.accepts_option("capture_stdout", task_specs):
                        raise ConfigValidationError(
                            "'uses_env' option references task that does not support "
                            f"output capture: {dep_task_name!r}"
                        )
                    if referenced_task.options.get("capture_stdout"):
                        raise ConfigValidationError(
                            f"'uses_env' option references task with 'capture_stdout' "
                            f"option set: {dep_task_name!r}"
                        )

            if self.options.args:
                from .args import ArgSpec

                for _ in ArgSpec.parse(self.options.args):
                    pass

        @staticmethod
        def _get_referenced_task_name(option_name: str, invocation: str) -> str:
            """
            Get the name of the task referenced by a task invocation template in the
            given option, or raise a ConfigValidationError if it is invalid.
            """
            import shlex

            try:
                tokens = shlex.split(invocation)
            except ValueError as error:
                raise ConfigValidationError(
                    f"{option_name!r} option includes invalid task invocation "
                    f"{invocation!r}: {error}"
                ) from None
            # Options parsing ensures that the invocation isn't empty or whitespace
            return tokens[0]

        def _task_validations(self, config: PoeConfig, task_specs: TaskSpecFactory):
            """
            Perform validations on this TaskSpec that apply to a specific task type
            """

        def accepts_option(
            self,
            option_name: str,
            task_specs: TaskSpecFactory,
            _seen: set[int] | None = None,
        ) -> bool:
            """
            Report whether this task can be configured with the named option.

            _seen tracks visited spec identities (id()) to break cycles when
            forwarding task types recurse into their targets.
            """
            return option_name in self.task_type.TaskOptions.get_fields()

    spec: TaskSpec
    ctx: TaskContext

    _task_args: PoeTaskArgs | None = None
    _parsed_args: tuple[dict[str, str], tuple[str, ...]] | None = None
    _parsed_content: AstNode | None = None

    __task_types: ClassVar[dict[str, type[PoeTask]]] = {}
    __upstream_invocations: (
        dict[str, list[tuple[str, ...]] | dict[str, tuple[str, ...]]] | None
    ) = None

    def __init__(
        self,
        spec: TaskSpec,
        invocation: tuple[str, ...],
        ctx: TaskContext,
        capture_stdout: str | Path | bool = False,
    ):
        self.spec = spec
        self.invocation = invocation
        self.ctx = ctx
        self.capture_stdout = spec.options.capture_stdout or capture_stdout
        self._is_windows = sys.platform == "win32"

    @property
    def name(self):
        return self.spec.name

    @classmethod
    def lookup_task_spec_cls(cls, task_key: str) -> type[TaskSpec]:
        return cls.__task_types[task_key].TaskSpec

    @classmethod
    def resolve_task_type(
        cls,
        task_def: TaskDef,
        config: PoeConfig,
        array_item: bool | str = False,
    ) -> str | None:
        if isinstance(task_def, str):
            if array_item:
                return (
                    array_item
                    if isinstance(array_item, str)
                    else config.default_array_item_task_type
                )
            return config.default_task_type

        if isinstance(task_def, dict):
            task_type_keys = set(task_def.keys()).intersection(cls.__task_types)
            if len(task_type_keys) == 1:
                return next(iter(task_type_keys))

        elif isinstance(task_def, list):
            return config.default_array_task_type

        return None

    def _parse_content(self) -> AstNode | None:
        """
        Parse and cache task content as an AST node for structured inspection.

        Returns None by default. Subclasses with structured content (cmd, ref)
        override this to return a parsed tree, enabling precise detection of
        $POE_EXTRA_ARGS references that excludes comments and superset variable names.
        """
        return None

    def _content_uses_extra_args(self) -> bool:
        """
        Check if task content explicitly references $POE_EXTRA_ARGS.

        If the content includes a reference to $POE_EXTRA_ARGS that means that the
        task content is already designed to include extra arguments, and that we
        should not append extra arguments automatically to the end of the content.
        """
        if (tree := self._parse_content()) is not None:
            from ..helpers.parse.command import ParamExpansion
            from ..helpers.parse.core import SyntaxNode

            stack: list[AstNode] = [tree]
            while stack:
                node = stack.pop()
                if isinstance(node, ParamExpansion):
                    if node.param_name == "POE_EXTRA_ARGS":
                        return True
                    if node.operation:
                        stack.append(node.operation.argument)
                elif isinstance(node, SyntaxNode):
                    stack.extend(node)
            return False

        content = self.spec.content
        return "$POE_EXTRA_ARGS" in content or "${POE_EXTRA_ARGS" in content

    @property
    def task_args(self) -> PoeTaskArgs | None:
        """
        Lazily-resolved ``PoeTaskArgs`` for this task — ``None`` if no args
        are declared. Cached per task run so the parse and re-emit paths
        share one instance.
        """
        if self._task_args is None:
            self._task_args = self.spec.get_args(self.ctx.io)
        return self._task_args

    def get_parsed_arguments(
        self, env: TaskEnv
    ) -> tuple[dict[str, Any], tuple[str, ...]]:
        """
        Returns a dict of parsed arguments, and a list extra arguments.

        If no args are defined for the task then all arguments are "extra",
        otherwise its only arguments passed after a `--`.
        """

        if self._parsed_args is None:
            all_args = self.invocation[1:]

            if task_args := self.task_args:
                try:
                    split_index = all_args.index("--")
                    option_args = all_args[:split_index]
                    extra_args = all_args[split_index + 1 :]
                except ValueError:
                    option_args = all_args
                    extra_args = ()

                self._parsed_args = (
                    task_args.parse(
                        option_args,
                        env,
                        self.ctx.ui.program_name,
                        quiet_usage=self.ctx.quiet_arg_usage,
                    ),
                    extra_args,
                )

            else:
                self._parsed_args = ({}, all_args)

        return self._parsed_args

    def _parse_and_register_args(self, env: TaskEnv) -> tuple[str, ...]:
        """
        Parse and register task arguments with their configured environment strings.
        Return the extra CLI arguments.
        """
        parsed_args, extra_args = self.get_parsed_arguments(env)
        env.register_task_args(
            parsed_args,
            extra_args,
            env_overrides=(
                task_args.get_env_overrides(parsed_args)
                if (task_args := self.task_args)
                else None
            ),
        )
        return extra_args

    async def run(
        self,
        context: RunContext,
        parent_env: TaskEnv | None = None,
    ) -> PoeTaskRun:
        """
        Run this task
        """

        if context.interrupted_exit_status is not None:
            # No more tasks are started once poe is shutting down, so cancel whatever
            # is starting this one, e.g. a sequence with ignore_fail
            self.ctx.io.print_debug(
                f" ! Not starting task {self.name!r}: shutting down"
            )
            raise asyncio.CancelledError

        if self.ctx.io.is_debug_enabled():
            task_type_key = self.__key__  # type: ignore[attr-defined]
            self.ctx.io.print_debug(f" * Running     {task_type_key}:{self.name}")
            self.ctx.io.print_debug(f" . Invocation  {self.invocation!r}")

        upstream_invocations = self._get_upstream_invocations(context, parent_env)

        if context.dry and (
            upstream_invocations.get("uses", {})
            or upstream_invocations.get("uses_env", [])
        ):
            if upstream_invocations.get("uses", {}):
                self._print_action(
                    (
                        "unresolved dependency task results via uses option for task "
                        f"{self.name!r}"
                    ),
                    dry=True,
                    unresolved=True,
                )
            if upstream_invocations.get("uses_env", []):
                self._print_action(
                    (
                        "unresolved dependency task results via uses_env option for "
                        f"task {self.name!r}"
                    ),
                    dry=True,
                    unresolved=True,
                )
            return await PoeTaskRun(self.name).finalize()

        task_env = self.spec.get_task_env(
            parent_env or context.env,
            io=self.ctx.io,
            resolve_dependency_values=partial(
                context._get_dependency_values,
                upstream_invocations["uses"],
                upstream_invocations["uses_env"],
            ),
        )

        if self.ctx.io.is_debug_enabled():
            named_arg_values, extra_args = self.get_parsed_arguments(task_env)
            self.ctx.io.print_debug(f" . Parsed args {named_arg_values!r}")
            self.ctx.io.print_debug(f" . Extra args  {extra_args!r}")

        task_state = PoeTaskRun(
            self.name,
            partial(self._handle_run_within_max_recursion, context, task_env),
            named=self.spec.parent is None,
            recursion_key=(self.ctx.config.path, self.name),
        )
        context.register_async_task(task_state.asyncio_task)
        task_state.add_new_process_callback(context.register_subprocess)

        return task_state

    async def _handle_run_within_max_recursion(
        self, context: RunContext, env: TaskEnv, task_state: PoeTaskRun
    ):
        """
        Run this task, unless it runs within itself more times than the max_recursion
        global option allows, in which case it fails like a command would, with an
        error.
        """
        if task_state.named and task_state.recursions.get(
            task_state.recursion_key, 0
        ) > (max_recursion := self.ctx.config.max_recursion):
            self.ctx.ui.print_error(
                ExecutionError(
                    f"Task {self.name!r} runs within itself, which exceeds the "
                    f"max_recursion of {max_recursion}"
                )
            )
            task_state.force_failure()
            return
        await self._handle_run(context, env, task_state)

    async def _handle_run(
        self, context: RunContext, env: TaskEnv, task_state: PoeTaskRun
    ):
        """
        This method must be implemented by a subclass and is expected to mutate the
        supplied task_state.
        """
        raise NotImplementedError

    def _warn_subtask_failure(self, context: RunContext, message: str, *values: Any):
        """
        Report a subtask failure that this task carries on after, unless it is a
        consequence of poe shutting down, which poe's exit status reports instead.
        """
        if context.interrupted_exit_status is None:
            self.ctx.io.print_warning(message, *values, message_verbosity=0)

    def _get_executor(
        self,
        context: RunContext,
        env: TaskEnv,
        *,
        pipe_stderr: bool = False,
        resolve_python: bool = False,
        delegate_dry_run: bool = False,
        working_dir: Path | None = None,
    ):
        if working_dir is None:
            working_dir = self.get_working_dir(env)
        if self.capture_stdout and isinstance(self.capture_stdout, str):
            # Checked here, where the task name is known; the executor resolves it
            env.parse_option_template(
                self.capture_stdout, option="capture_stdout", task_name=self.name
            )
        executor = context.get_executor(
            self.invocation,
            env,
            working_dir=working_dir,
            executor_config=self.spec.options.get("executor"),
            group_executor_config=(
                self.spec.group.executor if self.spec.group else None
            ),
            capture_stdout=self.capture_stdout,
            pipe_stderr=pipe_stderr,
            resolve_python=resolve_python,
            delegate_dry_run=delegate_dry_run,
            io=self.ctx.io,
        )
        # Make POE_ACTIVE variable available for interpolating into task content
        if executor.__key__:
            env.set("POE_ACTIVE", executor.__key__)
        return executor

    def get_working_dir(
        self,
        env: TaskEnv,
    ) -> Path:
        cwd = self.spec.options.get("cwd", self.ctx.cwd)
        if cwd == str(self.ctx.config.project_dir):
            # The default is the project dir, a literal path that may contain a $
            working_dir = Path(cwd)
        else:
            # This task's or a parent task's cwd option, or an include's cwd
            working_dir = Path(
                env.parse_option_template(
                    cwd, option="cwd", task_name=self.name
                ).resolve(env)
            )

        if not working_dir.is_absolute():
            working_dir = self.ctx.config.project_dir.joinpath(working_dir).resolve()

        return working_dir

    def iter_upstream_tasks(
        self, context: RunContext, parent_env: TaskEnv | None = None
    ) -> Iterator[tuple[bool, PoeTask]]:
        """
        Yield each upstream task along with whether its output should be captured
        (True for uses/uses_env sources, False for plain deps).
        """
        invocations = self._get_upstream_invocations(context, parent_env)
        for invocation in invocations["deps"]:
            yield (False, self._instantiate_dep(invocation, capture_stdout=False))
        for invocation in invocations["uses"].values():
            yield (True, self._instantiate_dep(invocation, capture_stdout=True))
        for invocation in invocations["uses_env"]:
            yield (True, self._instantiate_dep(invocation, capture_stdout=True))

    def _get_upstream_invocations(
        self, context: RunContext, parent_env: TaskEnv | None = None
    ):
        """
        NB. this memoization assumes the context and parent_env (and contained env
        vars) will be the same in all instances for the lifetime of this object.
        Whilst this should be OK for all current use cases is it strictly speaking
        something that this object should not know enough to safely assume. So we
        probably want to revisit this.
        """
        options = self.spec.options

        if self.__upstream_invocations is None:
            env = self.spec.get_task_env(parent_env or context.env, io=self.ctx.io)
            self._parse_and_register_args(env)

            uses_env_refs = options.get("uses_env", ())
            if isinstance(uses_env_refs, str):
                uses_env_refs = (uses_env_refs,)

            self.__upstream_invocations = {
                "deps": [
                    self._split_invocation(env.fill_template(task_ref))
                    for task_ref in options.get("deps", ())
                ],
                "uses": {
                    key: self._split_invocation(env.fill_template(task_ref))
                    for key, task_ref in options.get("uses", {}).items()
                },
                "uses_env": [
                    self._split_invocation(env.fill_template(task_ref))
                    for task_ref in uses_env_refs
                ],
            }

        return self.__upstream_invocations

    def _split_invocation(self, invocation: str) -> tuple[str, ...]:
        """
        Split an expanded task invocation of this task, i.e. its ref content or an
        item of its deps, uses or uses_env options, into CLI tokens.
        """
        import shlex

        try:
            return tuple(shlex.split(invocation))
        except ValueError as error:
            raise ExecutionError(
                f"Invalid task invocation {invocation!r} in task {self.name!r}: {error}"
            ) from None

    def _instantiate_dep(
        self, invocation: tuple[str, ...], capture_stdout: bool
    ) -> PoeTask:
        task_spec = self.ctx.specs.get(invocation[0])
        return task_spec.create_task(
            invocation=invocation,
            ctx=TaskContext(
                config=self.ctx.config,
                cwd=str(self.ctx.config.project_dir),
                specs=self.ctx.specs,
                io=PoeIO(
                    parent=self.ctx.io,
                    baseline_verbosity=task_spec.options.get(
                        "verbosity", self.ctx.io._baseline_verbosity
                    ),
                ),
                ui=self.ctx.ui,
            ),
            capture_stdout=capture_stdout,
        )

    def has_deps(self) -> bool:
        return bool(
            self.spec.options.get("deps", False)
            or self.spec.options.get("uses", False)
            or self.spec.options.get("uses_env", False)
        )

    @classmethod
    def is_task_type(cls, task_def_key: str, content_type: type | None = None) -> bool:
        """
        Checks whether the given key identifies a known task type.
        Optionally also check whether the given content_type matches the type of content
        for this tasks type.
        """
        return task_def_key in cls.__task_types and (
            content_type is None
            or cls.__task_types[task_def_key].__content_type__ is content_type
        )

    @classmethod
    def get_task_types(cls, content_type: type | None = None) -> tuple[str, ...]:
        if content_type:
            return tuple(
                task_type
                for task_type, task_cls in cls.__task_types.items()
                if task_cls.__content_type__ is content_type
            )
        return tuple(task_type for task_type in cls.__task_types.keys())

    @classmethod
    def get_task_class(cls, key: str) -> type[PoeTask]:
        """
        Look up a registered PoeTask subclass by its `__key__`.

        Public read-side complement to MetaPoeTask's registration logic.
        Raises KeyError if the key isn't registered.
        """
        if key not in cls.__task_types:
            raise KeyError(f"Unknown task type {key!r}")
        return cls.__task_types[key]

    @classmethod
    def get_default_array_task_types(cls) -> tuple[str, ...]:
        """
        List-content task types whose bare-array form is well-formed —
        the set of values that may appear as ``default_array_task_type``.

        Switch is list-content but excluded: its ``control`` field is
        required, and a bare array (``tasks.foo = [...]``) has no way to
        supply it.
        """
        valid: list[str] = []
        for task_key, task_cls in cls.__task_types.items():
            if task_cls.__content_type__ is not list:
                continue
            options_cls = task_cls.TaskOptions
            for attr_name, type_annotation in options_cls.get_fields().items():
                attr = options_cls.get_field_attribute(attr_name) or attr_name
                has_default = hasattr(options_cls, attr)
                if not has_default and not type_annotation.is_optional:
                    break
            else:
                valid.append(task_key)
        return tuple(valid)

    @classmethod
    def __schema_fragment__(cls, ctx: Any) -> dict:
        """
        Emit the JSON Schema fragment for this task variant.

        Composes `cls.TaskOptions.__schema_fragment__(ctx)` (which gives
        the options-dict shape) with the discriminator key (`cls.__key__`)
        typed by `cls.__content_type__`, and marks the discriminator as
        required.

        Subclasses with irregular content shape override this and call
        `super().__schema_fragment__(ctx)` to get the base assembly,
        then refine specific parts.
        """
        import inspect

        from ..options.annotations import TypeAnnotation
        from ..schema.translate import translate_type

        fragment = cls.TaskOptions.__schema_fragment__(ctx)

        # The discriminator key (e.g. "cmd", "shell") with the right
        # content type. We translate __content_type__ as a primitive
        # annotation so str → string, list → array. The task class'
        # docstring becomes the field description — it's what an IDE
        # surfaces on hover when the user types the discriminator key.
        content_annotation = TypeAnnotation.parse(cls.__content_type__)
        content_schema = translate_type(content_annotation, ctx)
        if docstring := inspect.cleandoc(cls.__doc__ or ""):
            content_schema["description"] = docstring

        fragment["properties"][cls.__key__] = content_schema
        # Append the discriminator to required (sorted, no duplicates).
        required = set(fragment.get("required", []))
        required.add(cls.__key__)
        fragment["required"] = sorted(required)

        return fragment

    def _print_action(self, action: str, dry: bool, unresolved: bool = False):
        """
        Print the action taken by a task just before executing it.
        """
        min_verbosity = -1 if dry else 0
        arrow = "??" if unresolved else "<=" if self.capture_stdout else "=>"
        self.ctx.io.print_poe_action(arrow, action, message_verbosity=min_verbosity)

    def __repr__(self):
        return f"<{self.__class__.__name__}:{self.name} at {hex(id(self))}>"

    class Error(Exception):
        pass
