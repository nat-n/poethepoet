from __future__ import annotations

import asyncio
import os
import sys
from typing import TYPE_CHECKING, Any, ClassVar, Literal, TypeVar

from ..exceptions import ConfigValidationError, ExecutionError, PoeException
from ..executor.task_run import PoeTaskRun, PoeTaskRunError
from .base import PoeTask, TaskContext

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Callable, Mapping, Sequence

    from ..config import ConfigPartition, PoeConfig
    from ..config.partition import GroupConfig
    from ..context import RunContext
    from ..env.task_env import TaskEnv
    from ..executor.base import PoeProcess
    from ..options.annotations import Disinherited
    from .base import TaskSpecFactory

T = TypeVar("T")

SUBTASK_OPTIONS_BLOCKLIST = ("args", "deps", "uses", "uses_env")

BUFFERED_STDOUT_LIMIT = int(
    os.environ.get("POE_BUFFERED_STDOUT_LIMIT", 4 * 1024 * 1024)
)


class ColorCycle:
    def __init__(self):
        self.index = 0
        self.colors = [
            "31",  # Red
            "32",  # Green
            "33",  # Yellow
            "34",  # Blue
            "35",  # Magenta
            "36",  # Cyan
        ]

    def next(self) -> str:
        color = self.colors[self.index]
        self.index = (self.index + 1) % len(self.colors)
        return color

    def start(self, ansi_enabled: bool = True) -> str:
        return f"\x1b[{self.next()}m" if ansi_enabled else ""

    def end(self, ansi_enabled: bool = True) -> str:
        return "\x1b[0m" if ansi_enabled else ""


class ParallelTask(PoeTask):
    """
    Runs an array of subtasks concurrently. Each subtask runs in its own
    subprocess; output lines are interleaved and prefixed with the subtask
    name by default.
    """

    content: list[str | dict[str, Any]]

    __key__ = "parallel"
    __content_type__: ClassVar[type] = list

    colors = ColorCycle()

    class TaskOptions(PoeTask.TaskOptions):
        # A parallel task's output cannot be captured; disinherit the option so
        # it is rejected during config parsing and omitted from the schema.
        capture_stdout: Disinherited[str | None] = None

        # A parallel task never runs in an executor itself, and its subtasks don't
        # inherit one from it, so reject the option rather than ignore it.
        executor: Disinherited[
            Mapping[str, str | Sequence[str] | bool] | str | None
        ] = None

        ignore_fail: Literal[True, False, "return_zero", "return_non_zero"] = False
        """
        If set, the parallel task will continue running even if one of the subtasks
        fails.
        """

        default_item_type: str | None = None
        """
        Change the default item type that strings in the parallel task are
        interpreted as. By default this matches the project-level
        `default_array_item_task_type` setting.
        """
        output_mode: Literal["stream", "buffer"] = "stream"
        """
        Controls how leaf-task stdout is emitted: either streamed line-by-line
        or buffered output on task completion.
        """

        prefix: str | Literal[False] = "{name}"
        """
        Set the prefix applied to each line of output from subtasks. By default
        this is the task name. Set to false to disable prefixing.
        """

        prefix_max: int = 16
        """
        Set the maximum width of the prefix. Longer prefixes will be truncated.
        """

        prefix_template: str = "{color_start}{prefix}{color_end} | "
        """
        Specifies a template for how the prefix is applied after truncating it to
        the prefix_max length.
        """

        buffer_prefix: Literal["line", "header"] = "line"
        """
        How a buffered subtask is prefixed. "line" (the default) puts the prefix
        at the start of every line. "header" prints the prefix once, on its own
        line, and then the buffered output as the subtask wrote it, so a line
        that already fills the terminal is not pushed wider by the prefix.
        Only applies when output_mode is "buffer".
        """

        prefix_stderr: str | bool = False
        """
        Also prefix each line of stderr from subtasks. Off by default, so stderr
        stays attached to the terminal and is written immediately. Set to true to
        use the same prefix as stdout, or to a string to use a different prefix
        (with the same tags as `prefix`). An empty string, or true when `prefix`
        is false, leaves stderr unprefixed.
        """

        def validate(self):
            """
            Validation rules that don't require any extra context go here.
            """
            super().validate()
            if self.default_item_type is not None and not PoeTask.is_task_type(
                self.default_item_type, content_type=str
            ):
                raise ConfigValidationError(
                    "Unsupported value for option `default_item_type`,\n"
                    f"Expected one of {PoeTask.get_task_types(content_type=str)}"
                )

    class TaskSpec(PoeTask.TaskSpec):
        content: list
        options: ParallelTask.TaskOptions
        subtasks: Sequence[PoeTask.TaskSpec]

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
            super().__init__(
                name, task_def, factory, source, parent=parent, group=group
            )

            self.subtasks = []
            # Non-list content is reported by validation
            content = task_def[ParallelTask.__key__]
            for index, sub_task_def in enumerate(
                content if isinstance(content, list) else ()
            ):
                if not isinstance(sub_task_def, str | dict | list):
                    raise ConfigValidationError(
                        f"Item #{index} in parallel task should be a value of "
                        "type: str | dict | list",
                        task_name=self.name,
                    )
                if isinstance(sub_task_def, str) and not sub_task_def.strip():
                    raise ConfigValidationError(
                        f"Item #{index} in parallel task must not be empty",
                        task_name=self.name,
                    )

                subtask_name = (
                    sub_task_def
                    if (
                        isinstance(sub_task_def, str)
                        and (sub_task_def[0].isalpha() or sub_task_def[0] == "_")
                    )
                    else ParallelTask._subtask_name(name, index)
                )
                task_type_key = self.task_type.resolve_task_type(
                    sub_task_def,
                    factory.config,
                    array_item=task_def.get("default_item_type", True),
                )

                try:
                    self.subtasks.append(
                        factory.get(
                            subtask_name, sub_task_def, task_type_key, parent=self
                        )
                    )
                except PoeException as error:
                    raise ConfigValidationError(
                        f"Failed to interpret subtask #{index} in parallel",
                        task_name=self.name,
                    ) from error

        def _task_validations(self, config: PoeConfig, task_specs: TaskSpecFactory):
            """
            Perform validations on this TaskSpec that apply to a specific task type
            """
            for subtask in self.subtasks:
                for banned_option in SUBTASK_OPTIONS_BLOCKLIST:
                    if subtask.options.get(banned_option, None) is not None:
                        raise ConfigValidationError(
                            f"Unsupported option {banned_option!r} for task "
                            "declared inside parallel"
                        )

                subtask.validate(config, task_specs)

    @classmethod
    def __schema_fragment__(cls, ctx: Any) -> dict:
        """
        Override: parallel items reference the recursive task_def union,
        with subtask-level options forbidden per
        ``SUBTASK_OPTIONS_BLOCKLIST``. ``capture_stdout`` is excluded by the
        Disinherited marker on ``TaskOptions``, so no manual drop is needed.
        """
        fragment = super().__schema_fragment__(ctx)
        fragment["properties"]["parallel"]["items"] = {
            "allOf": [
                {"$ref": "#/definitions/task_def"},
                # String items must not be empty (pattern only applies to strings)
                {"pattern": r"\S"},
                *(
                    {
                        "if": {"type": "object", "additionalProperties": True},
                        "then": {
                            "type": "object",
                            "properties": {opt: False},
                            "additionalProperties": True,
                        },
                    }
                    for opt in SUBTASK_OPTIONS_BLOCKLIST
                ),
            ],
        }
        return fragment

    spec: TaskSpec

    def __init__(
        self,
        spec: TaskSpec,
        invocation: tuple[str, ...],
        ctx: TaskContext,
        capture_stdout: bool = False,
    ):
        assert capture_stdout in (False, None)
        super().__init__(spec, invocation, ctx)
        self._subtasks = [
            task_spec.create_task(
                invocation=(self._subtask_name(task_spec.name, index),),
                ctx=TaskContext.from_task(self, task_spec),
            )
            for index, task_spec in enumerate(spec.subtasks)
        ]

    async def _handle_run(
        self, context: RunContext, env: TaskEnv, task_state: PoeTaskRun
    ):
        self._parse_and_register_args(env)

        if len(self._subtasks) > 1:
            # Indicate on the global context that there are multiple stages
            context.multistage = True

        ignore_fail = self.spec.options.ignore_fail
        if ignore_fail in (True, "return_zero"):
            task_state.ignore_failure()

        with context.output_streaming(enabled=True) as streaming_enabled:
            if streaming_enabled:
                task_state.stream_processes(
                    stderr=self._stderr_prefix_template() is not None
                )
            for subtask in self._subtasks:
                subtask_run: PoeTaskRun | None = None
                try:
                    subtask_run = await subtask.run(context=context, parent_env=env)
                    await task_state.add_child(subtask_run)
                except ExecutionError as error:
                    if ignore_fail:
                        self._warn_subtask_failure(context, error.msg)
                    else:
                        raise ExecutionError(
                            "Parallel task aborted after failed subtask "
                            f"{subtask.name!r}"
                        ) from error

            await task_state.finalize()

            # The failure handler only starts once all subtasks have been added,
            # because it only receives events from children present when it starts.
            # It runs in the body of the task group rather than as a task in it, so
            # that a subtask failure doesn't cut the output task short.
            failure: Exception | None = None
            try:
                async with asyncio.TaskGroup() as task_group:
                    if streaming_enabled:
                        # Only collect outputs if output streaming wasn't already
                        # enabled. This avoids double output collection in nested
                        # parallel tasks
                        task_group.create_task(
                            self._collect_output_streams(task_state, task_group),
                            name="collect_output_streams:" + self.name,
                        )
                    failure = await self._handle_task_failures(context, task_state)
            except ExceptionGroup as group:
                # A subtask failure takes precedence over an error collecting output,
                # and either is surfaced as is rather than wrapped in the group
                failure = failure or group.exceptions[0]

            if failure is not None:
                self.ctx.io.print_debug(
                    " x Killing parallel task %r due to error: %r",
                    self.name,
                    failure,
                )
                # Raised outside the except block so the group isn't chained to it
                raise failure

    async def _handle_task_failures(
        self, context: RunContext, task_state: PoeTaskRun
    ) -> ExecutionError | None:
        """
        Report subtasks that fail, and return the error that the parallel task should
        fail with, if any. Unless failures are ignored, the remaining subtasks are
        stopped as soon as one fails.
        """
        ignore_fail = self.spec.options.ignore_fail
        non_zero_subtasks = []
        # listen for completion and error events from subtasks
        async for event in task_state.events():
            if isinstance(event, PoeTaskRunError):
                if event.exception is None:
                    self._warn_subtask_failure(
                        context,
                        "Parallel subtask %r failed with non-zero exit status",
                        event.name,
                    )
                else:
                    self._warn_subtask_failure(
                        context,
                        "Parallel subtask %r failed with exception: %s",
                        event.name,
                        event.exception,
                    )

                if not ignore_fail:
                    task_state.force_failure()
                    # Stop the subtasks, but not this task, which is the one running
                    # this, so it can wait for their output before failing
                    await task_state.kill()
                    return ExecutionError(
                        f"Parallel task {self.name!r} aborted after failed subtask "
                        f"{event.name!r}"
                    )
                non_zero_subtasks.append(event.name)

        if non_zero_subtasks and ignore_fail == "return_non_zero":
            task_state.force_failure()
            plural = "s" if len(non_zero_subtasks) > 1 else ""
            return ExecutionError(
                f"Subtask{plural} {', '.join(repr(st) for st in non_zero_subtasks)} "
                "returned non-zero exit status"
            )
        return None

    def _stderr_prefix_template(self) -> str | None:
        """
        Return the prefix format string to apply to stderr lines, or None if
        stderr should be left unprefixed.
        """
        option = self.spec.options.prefix_stderr
        if option is True:
            return self.spec.options.prefix or None
        if isinstance(option, str) and option:
            return option
        return None

    async def _collect_output_streams(
        self, task_state: PoeTaskRun, task_group: asyncio.TaskGroup
    ):
        stderr_prefix = self._stderr_prefix_template()
        async for task_run, subproc in task_state.processes():
            pipe_stderr = stderr_prefix is not None and subproc.stderr is not None
            if not subproc.stdout and not pipe_stderr:
                continue
            subtask_index = task_state.get_child_index(task_run)
            color_start = self.colors.start(self.ctx.io.ansi_enabled)
            color_end = self.colors.end(self.ctx.io.ansi_enabled)
            if subproc.stdout:
                task_group.create_task(
                    self._format_output_lines(
                        task_run.name,
                        subtask_index,
                        subproc,
                        color_start=color_start,
                        color_end=color_end,
                    ),
                    name=f"format_output_lines:{task_run.name}",
                )
            if pipe_stderr:
                task_group.create_task(
                    self._format_output_lines(
                        task_run.name,
                        subtask_index,
                        subproc,
                        stream="stderr",
                        prefix_format=stderr_prefix,
                        color_start=color_start,
                        color_end=color_end,
                    ),
                    name=f"format_error_lines:{task_run.name}",
                )

    async def _format_output_lines(
        self,
        task_name: str,
        subtask_index: int,
        subproc: PoeProcess,
        stream: Literal["stdout", "stderr"] = "stdout",
        prefix_format: str | None = None,
        color_start: str = "",
        color_end: str = "",
    ) -> None:
        if stream == "stderr":
            if not subproc.stderr:
                return
        elif not subproc.stdout:
            return

        try:
            options = self.spec.options
            effective_prefix = (
                options.prefix if prefix_format is None else prefix_format
            )
            if effective_prefix:
                prefix_content = effective_prefix.format(
                    name=task_name, index=subtask_index
                )
                if len(prefix_content) > options.prefix_max:
                    prefix_content = prefix_content[: options.prefix_max - 1] + "…"
                prefix = options.prefix_template.format(
                    prefix=prefix_content,
                    color_start=color_start,
                    color_end=color_end,
                ).encode("utf-8", errors="replace")
            else:
                prefix = b""
        except Exception as error:
            self.ctx.io.print_warning(
                "Failed to format prefix for parallel subtask '%s': %s",
                task_name,
                error,
            )
            prefix = b""

        output = sys.stderr if stream == "stderr" else sys.stdout
        write = output.buffer.write
        flush = output.flush
        if self.spec.options.output_mode == "buffer":
            buffered_lines: list[bytes] = []
            buffered_size = 0
            # A header is printed once, ahead of the first flush, so a subtask
            # that writes nothing doesn't get an empty header line.
            header = (
                prefix
                if self.spec.options.buffer_prefix == "header" and prefix
                else b""
            )
            try:
                async for line in self._iter_output_lines(subproc, task_name, stream):
                    buffered_lines.append(line)
                    buffered_size += len(line)
                    if buffered_size >= BUFFERED_STDOUT_LIMIT:
                        self._flush_output_buffer(
                            write, flush, prefix, buffered_lines, header
                        )
                        header = b""
                        buffered_lines = []
                        buffered_size = 0
            finally:
                self._flush_output_buffer(write, flush, prefix, buffered_lines, header)
            return

        if prefix:
            async for line in self._iter_output_lines(subproc, task_name, stream):
                write(prefix)
                write(line)
                flush()
        else:
            async for line in self._iter_output_lines(subproc, task_name, stream):
                write(line)
                flush()

    async def _iter_output_lines(
        self,
        subproc: PoeProcess,
        subtask_name: str,
        stream: Literal["stdout", "stderr"] = "stdout",
    ) -> AsyncIterator[bytes]:
        """
        Yield subtask output one line at a time. A complete line is emitted whole; a
        line that reaches BUFFERED_STDOUT_LIMIT before its newline arrives is emitted in
        chunks, and thus wrapped with a line break inserted at each cut, so memory stays
        bounded and every yielded chunk ends in a newline except the final (EOF) tail.
        A warning is emitted for each output line that gets wrapped.
        """
        buffered_output = bytearray()
        cursor = 0
        wrapping_line = False
        reader = subproc.read_stderr if stream == "stderr" else subproc.read_output
        async for chunk in reader(128 * 1024):
            if cursor:
                del buffered_output[:cursor]
                cursor = 0
            buffered_output.extend(chunk)
            while True:
                if (newline_end := buffered_output.find(b"\n", cursor) + 1) != 0:
                    # Emit the next complete line
                    yield bytes(buffered_output[cursor:newline_end])
                    cursor = newline_end
                    wrapping_line = False
                elif len(buffered_output) - cursor >= BUFFERED_STDOUT_LIMIT:
                    if not wrapping_line:
                        # Warn once when a line first starts being wrapped
                        wrapping_line = True
                        self.ctx.io.print_warning(
                            "Parallel subtask '%s' emitted a line exceeding the %dB "
                            "output buffer limit; it was wrapped",
                            subtask_name,
                            BUFFERED_STDOUT_LIMIT,
                            message_verbosity=1,
                        )
                    # No newline detected, but line buffer has reached the limit so
                    # we wrap it (insert a new line and yield)
                    yield bytes(buffered_output[cursor:]) + b"\n"
                    cursor = len(buffered_output)
                else:
                    break

        if cursor < len(buffered_output):
            yield bytes(buffered_output[cursor:])

    def _flush_output_buffer(
        self,
        write: Callable[[bytes], int],
        flush: Callable[[], None],
        prefix: bytes,
        buffered_lines: Sequence[bytes],
        header: bytes = b"",
    ) -> None:
        """
        Write the buffered lines as a single atomic chunk, prefixing each line.

        header, when set, is written once on its own line and the lines follow
        unprefixed. It is only set for the first flush of a subtask.
        """
        if not buffered_lines:
            return

        if header:
            write(header.rstrip(b" ") + b"\n" + b"".join(buffered_lines))
        else:
            write(prefix + prefix.join(buffered_lines))
        flush()

    @classmethod
    def _subtask_name(cls, task_name: str, index: int):
        return f"{task_name}[{index}]"
