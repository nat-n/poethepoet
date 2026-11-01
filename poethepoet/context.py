from __future__ import annotations

import asyncio
import os
import re
from contextlib import asynccontextmanager, contextmanager, suppress
from typing import TYPE_CHECKING, Any, Protocol, cast

from .config.primitives import ExecutorConfig
from .exceptions import ConfigValidationError, ExecutionError
from .executor import PoeExecutor
from .io import PoeIO
from .shutdown import ShutdownManager

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from pathlib import Path

    from .config import PoeConfig
    from .env.task_env import TaskEnv
    from .executor.base import PoeProcess
    from .task.project_ref import LoadedProject
    from .ui import PoeUi


class ContextProtocol(Protocol):
    config: PoeConfig
    exec_cache: dict[str, Any]
    ui: PoeUi | None
    enable_output_streaming: bool

    def save_task_output(self, invocation: tuple[str, ...], captured_stdout: bytes): ...

    def has_task_output(self, invocation: tuple[str, ...]) -> bool: ...

    def get_task_output(
        self, invocation: tuple[str, ...], collapse_whitespace: bool = True
    ) -> str: ...

    def get_executor(
        self,
        invocation: tuple[str, ...],
        env: TaskEnv,
        working_dir: Path,
        *,
        executor_config: Mapping[str, str] | None = None,
        group_executor_config: Mapping[str, str] | None = None,
        capture_stdout: str | bool = False,
        pipe_stderr: bool = False,
        resolve_python: bool = False,
        delegate_dry_run: bool = False,
        io: PoeIO | None = None,
    ) -> PoeExecutor: ...


class RunContext:
    config: PoeConfig
    exec_cache: dict[str, Any]
    ui: PoeUi | None
    env: TaskEnv
    dry: bool
    poe_active: str | None
    multistage: bool = False  # FIXME: check if this is used anywhere!
    enable_output_streaming: bool = False

    def __init__(
        self,
        config: PoeConfig,
        ui: PoeUi,
        env: Mapping[str, str],
        dry: bool,
        poe_active: str | None,
        multistage: bool = False,
        cwd: Path | str | None = None,
        loop: asyncio.AbstractEventLoop | None = None,
        *,
        shutdown_manager: ShutdownManager | None = None,
        loaded_projects: dict[Path, asyncio.Future[LoadedProject]] | None = None,
    ):
        """
        A shutdown_manager and loaded_projects cache may be given to share them with
        another context, e.g. for running tasks from another project in the same run.
        """
        from .env.task_env import TaskEnv

        self.config = config
        self.ui = ui
        self.dry = dry
        self.poe_active = poe_active
        self.multistage = multistage
        self.exec_cache = {}
        self._task_outputs = TaskOutputCache()
        self._loop = loop or asyncio.get_event_loop()
        self._shutdown_manager = (
            shutdown_manager
            if shutdown_manager is not None
            else ShutdownManager(self._loop, self.ui.io)
        )
        self._loaded_projects = loaded_projects if loaded_projects is not None else {}

        # Init root TaskEnv
        self.env = TaskEnv.create(
            config=self.config, base_env=env, io=self.ui.io, cwd=cwd
        )
        for config_part in self.config.partitions():
            self.env.apply_env_config(
                envfile_option=config_part.get("envfile"),
                config_env=config_part.get("env"),
                config_dir=config_part.config_dir,
                config_working_dir=config_part.cwd,
            )

    def for_project(self, config: PoeConfig, base_env: Mapping[str, str]) -> RunContext:
        """
        Create a context for running tasks from another project within this run. It
        shares this context's ui, shutdown handling and loaded projects, but has its own
        env built from the given base_env and config, and its own caches.
        """
        assert self.ui
        child = type(self)(
            config=config,
            ui=self.ui,
            env=base_env,
            dry=self.dry,
            poe_active=self.poe_active,
            multistage=self.multistage,
            loop=self._loop,
            shutdown_manager=self._shutdown_manager,
            loaded_projects=self._loaded_projects,
        )
        child.enable_output_streaming = self.enable_output_streaming
        return child

    async def get_loaded_project(self, project_path: Path, io: PoeIO) -> LoadedProject:
        """
        Get the project with its config file at or in the given path, loading it on
        first use in this run. Concurrent first uses of a project share one load, and
        if loading fails then every use gets the same error.
        """
        from .config import PoeConfig
        from .task import project_ref

        config_file = PoeConfig.find_config_file(project_path)
        if (loading := self._loaded_projects.get(config_file)) is None:
            loading = self._loop.create_future()
            self._loaded_projects[config_file] = loading
            try:
                loading.set_result(await project_ref.load_project(config_file, io))
            except asyncio.CancelledError:
                loading.cancel()
                raise
            except Exception as error:
                loading.set_exception(error)
        return await loading

    def track_async_task(
        self, coro: Any, *, name: str | None = None
    ) -> asyncio.Task[Any]:
        """
        Create a task that is tracked by the shutdown manager
        """
        task = self._loop.create_task(coro, name=name)
        self._shutdown_manager.tasks.add(task)
        return task

    @classmethod
    @asynccontextmanager
    async def scope(
        cls,
        config: PoeConfig,
        ui: PoeUi,
        env: Mapping[str, str],
        dry: bool,
        poe_active: str | None,
        multistage: bool = False,
        cwd: Path | str | None = None,
    ):
        """
        Context manager to create a RunContext for the duration of the context
        """

        context = cls(
            config=config,
            ui=ui,
            env=env,
            dry=dry,
            poe_active=poe_active,
            multistage=multistage,
            cwd=cwd,
            loop=asyncio.get_running_loop(),
        )

        scope_task = asyncio.current_task()
        assert scope_task is not None
        scope_task.set_name("RunContextScope")
        context._shutdown_manager.tasks.add(scope_task)

        try:
            context._shutdown_manager.install_handler()
            yield context
            await context._shutdown_manager.wait_for_processes()
        finally:
            context._shutdown_manager.restore_handler()

    @property
    def interrupted_exit_status(self) -> int | None:
        """
        The exit status for poe to report once it has been asked to shut down, e.g. by
        ctrl+c, or None until then.
        """
        return self._shutdown_manager.interrupted_exit_status

    def register_subprocess(self, proc: PoeProcess):
        self._shutdown_manager.processes.add(proc)

    def register_async_task(self, task: asyncio.Task[Any]):
        self._shutdown_manager.tasks.add(task)

    @contextmanager
    def output_streaming(self, enabled: bool = True):
        """
        When output streaming is enabled, all otherwise free task output to stdout will
        be captured by the executor, so that the calling task can process it as it
        arrives.

        Yields True if the mode was changed, False otherwise.
        """
        if enabled == self.enable_output_streaming:
            # Reentrant mode
            yield False
            return

        outer_value = self.enable_output_streaming
        self.enable_output_streaming = enabled
        try:
            yield True
        finally:
            self.enable_output_streaming = outer_value

    def _get_dependency_values(
        self,
        uses_invocations: Mapping[str, tuple[str, ...]],
        uses_env_invocations: Sequence[tuple[str, ...]],
        base_env: Mapping[str, str],
    ) -> dict[str, str]:
        """
        Resolve the environment variables contributed by a task's uses and uses_env
        options.

        uses_env tasks have their stdout parsed as env files (in declaration order,
        expanded against base_env, i.e. the task's env as it is after its envfiles
        are applied, plus the variables from earlier entries); uses values are
        applied on top so an explicit uses entry wins on a collision.
        """
        from .env.parse import parse_env_file

        result: dict[str, str] = {}
        for invocation in uses_env_invocations:
            output = self.get_task_output(
                invocation, collapse_whitespace=False
            ).replace("\r\n", "\n")
            try:
                result.update(parse_env_file(output, base_env={**base_env, **result}))
            except ValueError as error:
                raise ExecutionError(
                    f"Could not parse the output of uses_env task "
                    f"{invocation[0]!r} as an env file: {error.args[0]}"
                ) from error
        for var_name, invocation in uses_invocations.items():
            result[var_name] = self.get_task_output(invocation)
        return result

    def save_task_output(self, invocation: tuple[str, ...], captured_stdout: bytes):
        self._task_outputs.save_task_output(invocation, captured_stdout)

    def has_task_output(self, invocation: tuple[str, ...]) -> bool:
        return self._task_outputs.has_task_output(invocation)

    def get_task_output(
        self, invocation: tuple[str, ...], collapse_whitespace: bool = True
    ) -> str:
        return self._task_outputs.get_task_output(invocation, collapse_whitespace)

    def get_executor(
        self,
        invocation: tuple[str, ...],
        env: TaskEnv,
        working_dir: Path,
        *,
        executor_config: Mapping[str, str] | None = None,
        group_executor_config: Mapping[str, str] | None = None,
        capture_stdout: str | bool = False,
        pipe_stderr: bool = False,
        resolve_python: bool = False,
        delegate_dry_run: bool = False,
        io: PoeIO | None = None,
    ) -> PoeExecutor:
        """
        Get an Executor object for use with this invocation.

        if delegate_dry_run is set then the task will always be executed and be
        entrusted to not have any side effects when the dry-run flag is set.
        """

        from .executor import PoeExecutor

        return PoeExecutor.get(
            invocation=invocation,
            context=self,
            executor_config=self._resolve_executor_config(
                task_level_config=executor_config,
                group_level_config=group_executor_config,
            ),
            env=env,
            working_dir=working_dir,
            capture_stdout=capture_stdout,
            pipe_stderr=pipe_stderr,
            resolve_python=resolve_python,
            dry=False if delegate_dry_run else self.dry,
            io=io or self.ui.io if self.ui else PoeIO.get_default_io(),
        )

    def _resolve_executor_config(
        self,
        task_level_config: Mapping[str, str] | None,
        group_level_config: Mapping[str, str] | None = None,
    ):
        """
        Executor config is resolved from (in order of precedence):
        - the --executor and --executor-opt global cli options
        - the task level executor option
        - the group level executor option
        - the global level executor option

        The most specific of these that sets a type decides which executor is used,
        and config for any other type is left out. Config that doesn't set a type just
        adds to whichever executor that is. If it has an option that executor doesn't
        support, the option is dropped when a more specific level picked the type, and
        is an error otherwise.
        """

        assert self.ui

        cli_type = cast("str | None", self.ui["executor"])
        layers = [
            self.config.executor,
            group_level_config,
            task_level_config,
            ExecutorConfig({"type": cli_type}, source="--executor")
            if cli_type
            else None,
        ]
        # Where each layer came from, so messages can say
        sources = [
            getattr(layer_config, "source", None) or fallback
            for layer_config, fallback in zip(
                layers,
                ("the project", "the task's group", "the task", "--executor"),
                strict=True,
            )
        ]
        type_level, declared_type = max(
            (level, layer_config["type"])
            for level, layer_config in enumerate(layers)
            if layer_config and layer_config.get("type")
        )

        # Resolve the final_type and executor class to get its options schema
        executor_cls = PoeExecutor.resolve_implementation(self, declared_type)
        assert executor_cls.__key__
        final_type = executor_cls.__key__
        options_cls = executor_cls.ExecutorOptions
        accepted_options = options_cls.get_config_names()

        executor_options = cast("list[tuple[str,str]]", self.ui["executor_options"])
        cli_config: dict[str, str | bool | list[str | bool]] = {}
        value: str | bool
        for opt, value in executor_options:
            if options_cls.get_field_type(opt) is bool:
                # Normalize boolean CLI options
                value = bool(value.lower() in ("1", "true", "yes", "t", "y"))

            if existing_value := cli_config.get(opt):
                if isinstance(existing_value, list):
                    existing_value.append(value)
                else:
                    cli_config[opt] = [existing_value, value]
            else:
                cli_config[opt] = value

        type_note = (
            "chosen by auto"
            if declared_type == "auto"
            else f"set by {sources[type_level]}"
        )

        if cli_type:
            cli_config["type"] = cli_type
        # The --executor-opt values always apply, so they replace the --executor layer
        layers[3] = ExecutorConfig(cli_config, source="--executor-opt")
        sources[3] = "--executor-opt"
        result: dict[str, str | bool | list[str | bool]] = {"type": final_type}
        for level, (source, layer_config) in enumerate(
            zip(sources, layers, strict=True)
        ):
            if not layer_config:
                continue
            layer_type = layer_config.get("type")
            if layer_type is not None and layer_type != final_type and level < 3:
                # Any config that explicitly contradicts the final type will be ignored
                continue
            for option, option_value in layer_config.items():
                if option == "type" or option in accepted_options:
                    result[option] = option_value
                elif (
                    layer_type is None
                    and declared_type != "auto"
                    and type_level > level
                ):
                    # A more specific level picked a type that doesn't support
                    # this option, so skip it
                    self.ui.io.print_debug(
                        f" . Ignoring executor option {option!r} from {source}, "
                        f"since executor type {final_type!r} ({type_note}) "
                        "doesn't take it",
                        message_verbosity=1,
                    )
                else:
                    raise ConfigValidationError(
                        f"Invalid executor config from {source} for executor type "
                        f"{final_type!r} ({type_note}): Unrecognized option {option!r}"
                    )

        return result


class InitializationContext:
    exec_cache: dict[str, Any]
    ui: PoeUi | None = None
    enable_output_streaming: bool = False

    def __init__(self, config: PoeConfig):
        self._captured_stdout: dict[tuple[str, ...], str] = {}
        self.config = config
        self.exec_cache = {}
        self._task_outputs = TaskOutputCache()

    def save_task_output(self, invocation: tuple[str, ...], captured_stdout: bytes):
        self._task_outputs.save_task_output(invocation, captured_stdout)

    def has_task_output(self, invocation: tuple[str, ...]) -> bool:
        return self._task_outputs.has_task_output(invocation)

    def get_task_output(
        self, invocation: tuple[str, ...], collapse_whitespace: bool = True
    ) -> str:
        return self._task_outputs.get_task_output(invocation, collapse_whitespace)

    def get_executor(
        self,
        invocation: tuple[str, ...],
        env: TaskEnv,
        working_dir: Path,
        *,
        executor_config: Mapping[str, str] | None = None,
        group_executor_config: Mapping[str, str] | None = None,
        capture_stdout: str | bool = False,
        pipe_stderr: bool = False,
        resolve_python: bool = False,
        delegate_dry_run: bool = False,
        io: PoeIO | None = None,
    ) -> PoeExecutor:
        """
        Get an Executor object for use with this invocation.

        if delegate_dry_run is set then the task will always be executed and be
        entrusted to not have any side effects when the dry-run flag is set.
        """

        from .executor import PoeExecutor

        assert not delegate_dry_run, (
            "delegate_dry_run option not valid on InitializationContext"
        )

        return PoeExecutor.get(
            invocation=invocation,
            context=self,
            executor_config=executor_config or self.config.executor,
            env=env,
            working_dir=working_dir,
            capture_stdout=capture_stdout,
            pipe_stderr=pipe_stderr,
            resolve_python=resolve_python,
            dry=False,
            io=io or self.ui.io if self.ui else PoeIO.get_default_io(),
        )


class TaskOutputCache:
    _captured_stdout: dict[tuple[str, ...], str]

    def __init__(self):
        self._captured_stdout = {}

    def save_task_output(self, invocation: tuple[str, ...], captured_stdout: bytes):
        """
        Store the stdout data from a task so that it can be reused by other tasks
        """
        try:
            self._captured_stdout[invocation] = captured_stdout.decode()
        except UnicodeDecodeError as error:
            # Attempt to recover in case a specific encoding is configured
            if io_encoding := os.environ.get("PYTHONIOENCODING"):
                with suppress(UnicodeDecodeError, LookupError):
                    self._captured_stdout[invocation] = captured_stdout.decode(
                        io_encoding
                    )
                    return
            # Not chained, since the error's repr includes the output
            raise ExecutionError(
                f"Output of task {invocation[0]!r} could not be decoded as UTF-8 text "
                f"({error.reason} at byte {error.start})"
            ) from None

    def has_task_output(self, invocation: tuple[str, ...]) -> bool:
        """
        Check whether there exists stored output for this invocation
        """
        return invocation in self._captured_stdout

    def get_task_output(
        self, invocation: tuple[str, ...], collapse_whitespace: bool = True
    ) -> str:
        """
        Get the stored stdout data from a task so that it can be reused by other tasks

        By default new lines are replaced with whitespace similar to how unquoted
        command interpolation works in bash. Pass collapse_whitespace=False to
        retrieve the raw output unmodified, e.g. for parsing as an env file.
        """
        if (output := self._captured_stdout.get(invocation)) is None:
            raise ExecutionError(
                f"No captured output available for task {invocation[0]!r}"
            )
        if not collapse_whitespace:
            return output
        return re.sub(r"\s+", " ", output.strip("\r\n"))
