from __future__ import annotations

from typing import TYPE_CHECKING, Any, ClassVar, Literal

from ..exceptions import ConfigValidationError, ExecutionError
from .base import PoeTask, TaskContext

if TYPE_CHECKING:
    from collections.abc import Mapping, MutableMapping

    from ..config import ConfigPartition, PoeConfig
    from ..config.partition import GroupConfig
    from ..context import RunContext
    from ..env.task_env import TaskEnv
    from ..executor.task_run import PoeTaskRun
    from .base import TaskSpecFactory


DEFAULT_CASE = "__default__"
SUBTASK_OPTIONS_BLOCKLIST = ("args", "deps", "uses", "uses_env")
CONTROL_TASK_TYPES = ("expr", "cmd", "script")


class SwitchTask(PoeTask):
    """
    Runs one of several subtasks based on the output of a control task.
    The control task is executed first; its output is matched against
    each case to select which subtask to run.
    """

    __key__ = "switch"
    __content_type__: ClassVar[type] = list

    class TaskOptions(PoeTask.TaskOptions):
        control: str | dict
        """
        A required definition for a task to be executed to determine which case
        task to run. It can't declare args, deps, uses, uses_env or capture_stdout.
        """

        default: Literal["pass", "fail"] = "fail"
        """
        Defines the default behavior if no cases are matched. Can either pass or
        fail.
        """

        @classmethod
        def normalize(
            cls,
            source: Mapping[str, Any] | list[Mapping[str, Any]],
            strict: bool = True,
        ):
            """
            Perform validations that require access to to the raw config.
            """

            for item in super().normalize(source, strict):
                if strict:
                    # Subtasks may not declare certain options
                    # Invalid cases are reported by validation
                    cases = item.get("switch", ())
                    for subtask_def in cases if isinstance(cases, list) else ():
                        if not isinstance(subtask_def, dict):
                            continue
                        for banned_option in SUBTASK_OPTIONS_BLOCKLIST:
                            if banned_option in subtask_def:
                                if "case" not in subtask_def:
                                    raise ConfigValidationError(
                                        "Default case includes incompatible option "
                                        f"{banned_option!r}"
                                    )
                                raise ConfigValidationError(
                                    f"Case {subtask_def.get('case')!r} includes "
                                    f"incompatible option {banned_option!r}"
                                )

                    # Check the raw control def, since the switch's args replace its
                    # own. A string control can't declare options.
                    if isinstance(control_def := item.get("control"), dict):
                        for banned_option in SUBTASK_OPTIONS_BLOCKLIST:
                            if banned_option in control_def:
                                raise ConfigValidationError(
                                    "Control task includes incompatible option "
                                    f"{banned_option!r}"
                                )

                yield item

    class TaskSpec(PoeTask.TaskSpec):
        control_task_spec: PoeTask.TaskSpec
        case_task_specs: tuple[tuple[tuple[Any, ...], PoeTask.TaskSpec], ...]
        options: SwitchTask.TaskOptions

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
            from datetime import date, time

            switch_args = task_def.get("args")
            control_task_def = task_def["control"]

            if switch_args:
                if isinstance(control_task_def, str):
                    control_task_def = {
                        factory.config.default_task_type: control_task_def
                    }
                control_task_def = dict(control_task_def, args=switch_args)

            self.control_task_spec = factory.get(
                task_name=f"{name}[__control__]", task_def=control_task_def, parent=self
            )

            case_task_specs = []
            # Non-list content is reported by validation
            content = task_def["switch"]
            for index, switch_item in enumerate(
                content if isinstance(content, list) else ()
            ):
                if not isinstance(switch_item, dict):
                    raise ConfigValidationError(
                        f"Item #{index} in switch task should be a value of type: dict",
                        task_name=self.name,
                    )
                case_task_def = dict(switch_item, args=switch_args)
                case = case_task_def.pop("case", DEFAULT_CASE)
                case_values = case if isinstance(case, list) else (case,)
                # TOML dates and times also work as cases, as they always have,
                # though the schema doesn't accept them
                if not case_values or not all(
                    isinstance(value, str | bool | int | float | date | time)
                    for value in case_values
                ):
                    raise ConfigValidationError(
                        f"Invalid case {case!r}, expected a string, number, boolean, "
                        "or a non-empty array of these",
                        task_name=self.name,
                    )
                case_tuple = (
                    tuple(str(value) for value in case)
                    if isinstance(case, list)
                    else (str(case),)
                )
                case_task_index = ",".join(case_tuple)
                case_task_specs.append(
                    (
                        case_tuple,
                        factory.get(
                            task_name=f"{name}[{case_task_index}]",
                            task_def=case_task_def,
                            parent=self,
                        ),
                    )
                )

            self.case_task_specs = tuple(case_task_specs)

        def _task_validations(self, config: PoeConfig, task_specs: TaskSpecFactory):
            from collections import defaultdict

            if self.control_task_spec.task_type.__key__ not in CONTROL_TASK_TYPES:
                raise ConfigValidationError(
                    f"Control task must have a type that is one of "
                    f"{CONTROL_TASK_TYPES!r}"
                )

            if self.control_task_spec.options.get("capture_stdout") is not None:
                raise ConfigValidationError(
                    "Option 'capture_stdout' cannot be set on the control task of a "
                    "switch task, since its output selects the case to run"
                )

            cases: MutableMapping[Any, int] = defaultdict(int)
            for case_keys, _ in self.case_task_specs:
                for case_key in case_keys:
                    cases[case_key] += 1

            # Ensure case keys don't overlap (and only one default case)
            for case, count in cases.items():
                if count > 1:
                    if case is DEFAULT_CASE:
                        raise ConfigValidationError(
                            "Switch array includes more than one default case"
                        )
                    raise ConfigValidationError(
                        f"Switch array includes more than one case for {case!r}"
                    )

            if self.options.default != "fail" and DEFAULT_CASE in cases:
                raise ConfigValidationError(
                    "switch tasks should not declare both a default case and the "
                    "'default' option"
                )

            # Validate subtask specs
            self.control_task_spec.validate(config, task_specs)
            for _, case_task_spec in self.case_task_specs:
                case_task_spec.validate(config, task_specs)

                if self.options.capture_stdout and not case_task_spec.accepts_option(
                    "capture_stdout", task_specs
                ):
                    raise ConfigValidationError(
                        "Option 'capture_stdout' cannot be set on a switch task with a "
                        "case that runs a sequence or parallel task: "
                        f"{case_task_spec.name!r}"
                    )

        def accepts_option(
            self,
            option_name: str,
            task_specs: TaskSpecFactory,
            _seen: set[int] | None = None,
        ) -> bool:
            """
            A switch forwards capture_stdout to the selected case at runtime, so
            it can be captured only if every case can. Other options use the
            default.
            """
            if option_name == "capture_stdout":
                return all(
                    case_spec.accepts_option(option_name, task_specs, _seen)
                    for _, case_spec in self.case_task_specs
                )
            return super().accepts_option(option_name, task_specs, _seen)

    @classmethod
    def __schema_fragment__(cls, ctx: Any) -> dict:
        """
        Override: the `switch` content's items are case-aware task defs,
        not plain task defs. Reference `task_def_with_case` (registered
        by the orchestrator in build_schema). The `control` field is
        constrained to the task types the runtime accepts as a control
        task, sourced from ``CONTROL_TASK_TYPES``, and may not declare
        ``capture_stdout`` or the options in ``SUBTASK_OPTIONS_BLOCKLIST``.
        ``capture_stdout`` is forbidden alongside inline sequence or parallel
        cases, including those of nested switches (the runtime also rejects cases
        that reference such a task).
        """
        fragment = super().__schema_fragment__(ctx)
        fragment["properties"]["switch"]["items"] = {
            "allOf": [
                {"$ref": "#/definitions/task_def_with_case"},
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
        control_description = fragment["properties"]["control"].get("description")
        control_schema: dict[str, Any] = {
            "oneOf": [
                {"type": "string"},
                *({"$ref": f"#/definitions/{key}_task"} for key in CONTROL_TASK_TYPES),
            ],
            # The control task's output is always captured to select the case, and
            # it can't declare args or dependencies of its own
            "properties": {
                "capture_stdout": False,
                **dict.fromkeys(SUBTASK_OPTIONS_BLOCKLIST, False),
            },
        }
        if control_description:
            control_schema["description"] = control_description
        fragment["properties"]["control"] = control_schema
        # Nested switches inherit capture_stdout, so this applies recursively
        capturable_cases_ref = ctx.register(
            "capturable_switch_cases",
            {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "sequence": False,
                        "parallel": False,
                        "switch": {"$ref": "#/definitions/capturable_switch_cases"},
                    },
                    "additionalProperties": True,
                },
            },
        )
        fragment["if"] = {
            "properties": {"capture_stdout": {"type": "string", "minLength": 1}},
            "required": ["capture_stdout"],
            "additionalProperties": True,
        }
        fragment["then"] = {
            "properties": {"switch": {"$ref": capturable_cases_ref}},
            "additionalProperties": True,
        }
        return fragment

    spec: TaskSpec
    control_task: PoeTask
    switch_tasks: dict[str, PoeTask]

    def __init__(
        self,
        spec: TaskSpec,
        invocation: tuple[str, ...],
        ctx: TaskContext,
        capture_stdout: bool = False,
    ):
        super().__init__(spec, invocation, ctx, capture_stdout)

        control_task_name = f"{spec.name}[__control__]"
        control_invocation: tuple[str, ...] = (control_task_name,)
        options = self.spec.options
        if options.get("args"):
            control_invocation = (*control_invocation, *invocation[1:])

        self.control_task = self.spec.control_task_spec.create_task(
            invocation=control_invocation,
            ctx=TaskContext.from_task(self, self.spec.control_task_spec),
            capture_stdout=True,
        )

        self.switch_tasks = {}
        for case_keys, case_spec in spec.case_task_specs:
            task_invocation: tuple[str, ...] = (f"{spec.name}[{','.join(case_keys)}]",)
            if options.get("args"):
                task_invocation = (*task_invocation, *invocation[1:])

            case_task = case_spec.create_task(
                invocation=task_invocation,
                ctx=TaskContext.from_task(self, case_spec),
                capture_stdout=self.capture_stdout,
            )
            for case_key in case_keys:
                self.switch_tasks[case_key] = case_task

    async def _handle_run(
        self, context: RunContext, env: TaskEnv, task_state: PoeTaskRun
    ):
        if not self.spec.options.get("args"):
            # Otherwise the control and case tasks receive and register these args
            # themselves, so they must resolve them against the env as this task did
            self._parse_and_register_args(env)

        # Indicate on the global context that there are multiple stages to this task
        context.multistage = True

        control_task_run = await self.control_task.run(context=context, parent_env=env)
        await task_state.add_child(control_task_run)
        await control_task_run.wait(suppress_errors=False)
        if control_task_run.has_failure:
            raise ExecutionError(
                f"Switch task {self.name!r} aborted after failed control task"
            )

        if context.dry:
            self._print_action(
                "unresolved case for switch task", dry=True, unresolved=True
            )
            return

        control_task_output = context.get_task_output(self.control_task.invocation)
        case_task = self.switch_tasks.get(
            control_task_output, self.switch_tasks.get(DEFAULT_CASE)
        )

        if case_task is None:
            if self.spec.options.default == "pass":
                if self.capture_stdout is True:
                    # No case task ran, so the output of this task is empty
                    context.save_task_output(self.invocation, b"")
                return
            raise ExecutionError(
                f"Control value {control_task_output!r} did not match any cases in "
                f"switch task {self.name!r}."
            )

        case_task_run = await case_task.run(context=context, parent_env=env)
        await task_state.add_child(case_task_run)
        await task_state.finalize()
        # Errors from child task runs are otherwise suppressed, so they must be
        # raised here to fail this task
        await case_task_run.wait(suppress_errors=False)

        if self.capture_stdout is True:
            # The executor saved output for the case task, but we need it to be
            # registered for this switch task as well
            context.save_task_output(
                self.invocation,
                context.get_task_output(
                    case_task.invocation, collapse_whitespace=False
                ).encode(),
            )
