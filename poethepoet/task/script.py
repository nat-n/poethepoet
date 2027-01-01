from __future__ import annotations

import os
import shlex
from typing import TYPE_CHECKING, Any

from ..exceptions import ConfigValidationError
from ..helpers.script import parse_script_reference
from .base import PoeTask

if TYPE_CHECKING:
    from ..config import PoeConfig
    from ..context import RunContext
    from ..env.task_env import TaskEnv
    from ..executor.task_run import PoeTaskRun
    from .base import TaskSpecFactory


class ScriptTask(PoeTask):
    """
    Invokes a Python callable or module, optionally with values or expressions
    passed as arguments.
    """

    content: str

    __key__ = "script"

    class TaskOptions(PoeTask.TaskOptions):
        use_exec: bool = False
        """
        Specify that this task should be executed in the same process, instead of
        as a subprocess. Note: This feature has limitations, such as not being
        compatible with tasks that are referenced by other tasks and not working on
        Windows.
        """

        print_result: bool = False
        """
        If true then the return value of the Python callable will be output to
        stdout, unless it is None.
        """

        ignore_fail: bool | list[int] = False
        """
        Return exit code 0 even if the task fails, or specify a list of task exit
        codes to ignore.
        """

        def validate(self):
            super().validate()
            if self.use_exec and self.capture_stdout:
                raise ConfigValidationError(
                    "'use_exec' and 'capture_stdout'"
                    " options cannot be both provided on the same task."
                )

    class TaskSpec(PoeTask.TaskSpec):
        content: str
        options: ScriptTask.TaskOptions

        def _task_validations(self, config: PoeConfig, task_specs: TaskSpecFactory):
            """
            Perform validations on this TaskSpec that apply to a specific task type
            """

            from ..helpers.script import validate_script_or_module_reference

            validate_script_or_module_reference(self.content)

            if ":" not in self.content and self.options.get("print_result"):
                raise ConfigValidationError(
                    "'print_result' is not supported on a script task that "
                    "references a module (it only makes sense when the task "
                    "calls a python callable that returns a value)."
                )

    @classmethod
    def __schema_fragment__(cls, ctx: Any) -> dict:
        """
        Override: attach python-callable examples on the ``script``
        discriminator field, and encode two mutually-exclusive option
        combinations that the runtime also rejects:
        ``use_exec`` + ``capture_stdout`` (``TaskOptions.validate``);
        and ``print_result`` on a module-style script — recognised by the
        ``script`` reference containing no ``:`` (``_task_validations``).
        """
        fragment = super().__schema_fragment__(ctx)
        fragment["properties"]["script"]["examples"] = [
            "my_pkg.my_module",
            "my_pkg.my_module:main",
            "my_pkg.my_module:main(only='images', log_env={'LOG_PATH':'/var/log'})",
        ]
        # Encode the forbidden properties as `{X: false}` rather than
        # `{not: {required: [X]}}`: semantically identical, but the latter
        # fails ajv's strictRequired in schemastore.
        fragment["allOf"] = [
            {
                "if": {
                    "properties": {"use_exec": {"const": True}},
                    "required": ["use_exec"],
                    "additionalProperties": True,
                },
                "then": {
                    "properties": {"capture_stdout": False},
                    "additionalProperties": True,
                },
            },
            {
                "if": {
                    "properties": {"script": {"pattern": "^[^:]*$", "type": "string"}},
                    "required": ["script"],
                    "additionalProperties": True,
                },
                "then": {
                    "properties": {"print_result": False},
                    "additionalProperties": True,
                },
            },
        ]
        return fragment

    spec: TaskSpec

    async def _handle_run(
        self, context: RunContext, env: TaskEnv, task_state: PoeTaskRun
    ):
        from ..helpers.python import QUIET_INTERRUPT_HOOK, format_class

        if ignore_fail := self.spec.options.ignore_fail:
            task_state.ignore_failure(ignore_fail)

        if ":" not in self.spec.content:
            return await self._run_module(context, env, task_state)

        self._parse_and_register_args(env)
        named_arg_values = env.get_args()
        # _extra_args is always available, even if no free args were passed
        named_arg_values.setdefault("_extra_args", [])

        # Only the task's own args are passed implicitly as kwargs, whereas args
        # inherited from a parent task may still be referenced explicitly by name.
        # An inline task can't declare args, so any it has are shared by its parent
        # switch task.
        target_module, function_call = parse_script_reference(
            self.spec.content,
            named_arg_values,
            allowed_vars={"sys", "os", "environ", "_dry_run"},
            own_args={} if self.spec.parent else self.get_parsed_arguments(env)[0],
        )

        argv = [self.name, *self._get_python_argv(env)]

        has_dry_run_ref = "_dry_run" in function_call.referenced_globals
        dry_run = self.ctx.ui["dry_run"]

        src_path = self.ctx.config.project_dir / "src"
        src_path_append = (
            f"sys.path.append({str(src_path)!r});" if src_path.is_dir() else ""
        )

        script = [
            "import asyncio,os,sys;",
            QUIET_INTERRUPT_HOOK,
            "from inspect import isawaitable as _a, iscoroutine as _c;",
            "from importlib import import_module as _i;",
            "environ = os.environ;",
            f"_dry_run = {'True' if dry_run else 'False'};" if has_dry_run_ref else "",
            f"sys.argv = {argv!r};{src_path_append}",
            f"{format_class(named_arg_values)}",
            f"_m = _i('{target_module}');",
            f"_r = _m.{function_call.expression};",
            # Await the result of any async callable, even if it isn't detectable as
            # a coroutine function, e.g. due to a decorator
            "_r = asyncio.run(_r if _c(_r) else asyncio.wait_for(_r, None))",
            " if _a(_r) else _r;",
        ]

        if self.spec.options.get("print_result"):
            script.append("_r is not None and print(_r);")

        # Exactly which python executable to use is usually resolved by the executor
        # It's important that the script contains no line breaks to avoid issues on
        # windows
        cmd = ("python", "-c", "".join(script))

        self._print_action(shlex.join(argv), context.dry)
        executor = self._get_executor(
            context,
            env,
            pipe_stderr=task_state.streams_stderr,
            delegate_dry_run=has_dry_run_ref,
            resolve_python=True,
        )
        process = await executor.execute(
            cmd, use_exec=self.spec.options.get("use_exec", False)
        )
        await task_state.add_process(process, finalize=True)

    def _get_python_argv(self, env: TaskEnv) -> list[str]:
        """
        Get the CLI arguments that Python code run by this task receives in sys.argv,
        after the program name. Declared args are re-emitted from their parsed values
        with defaults applied, followed by any free arguments given after "--".
        Without declared args, all arguments are passed through as given.
        """
        named_arg_values, extra_args = self.get_parsed_arguments(env)
        if task_args := self.task_args:
            return [*task_args.format_argv(named_arg_values, env), *extra_args]
        return list(extra_args)

    async def _run_module(
        self, context: RunContext, env: TaskEnv, task_state: PoeTaskRun
    ):
        """
        Execute the python module referenced by the task content
        """

        self._parse_and_register_args(env)

        # Approximate the callable path's sys.path.append('src') by appending
        # '<project_root>/src' to PYTHONPATH. The absolute form means a task
        # with its own cwd (or invoking poe from a subdirectory) still resolves
        # to the project's src/, rather than the subprocess's cwd-relative src/.
        # All PYTHONPATH entries collectively precede site-packages in sys.path
        # regardless of internal order, so an installed package can still be
        # shadowed by a local src/ — fully mirroring append semantics would
        # require a wrapper script.
        if (src_path := self.ctx.config.project_dir / "src").is_dir():
            src_path_str = str(src_path)
            existing_pythonpath = env.get("PYTHONPATH", "")
            env.set(
                "PYTHONPATH",
                (
                    f"{existing_pythonpath}{os.pathsep}{src_path_str}"
                    if existing_pythonpath
                    else src_path_str
                ),
            )

        argv = self._get_python_argv(env)
        cmd = ("python", "-m", self.spec.content, *argv)

        action_summary = self.name + (f" {shlex.join(argv)}" if argv else "")
        self._print_action(action_summary, context.dry)

        executor = self._get_executor(
            context, env, pipe_stderr=task_state.streams_stderr, resolve_python=True
        )
        process = await executor.execute(
            cmd, use_exec=self.spec.options.get("use_exec", False)
        )
        await task_state.add_process(process, finalize=True)
