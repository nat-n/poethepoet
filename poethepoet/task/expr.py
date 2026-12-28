from __future__ import annotations

import re
from itertools import count
from typing import TYPE_CHECKING, Annotated, Any

from ..exceptions import ConfigValidationError, ExpressionParseError
from ..options.annotations import Metadata
from .base import PoeTask

if TYPE_CHECKING:
    from collections import Counter
    from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence

    from ..config import PoeConfig
    from ..context import RunContext
    from ..env.task_env import TaskEnv
    from ..executor.task_run import PoeTaskRun
    from .base import TaskSpecFactory


class ExprTask(PoeTask):
    """
    Evaluates a Python expression to produce a result. Can reference
    environment variables and arguments, and leverage most python builtins.
    """

    content: str

    __key__ = "expr"

    class TaskOptions(PoeTask.TaskOptions):
        imports: Sequence[str] = ()
        """
        A list of Python modules to be imported for use in the expression.
        """

        assert_: Annotated[bool | int, Metadata(config_name="assert")] = False
        """
        A boolean indicating if the task will fail when the result of the
        expression is falsy. If an integer is given, the task will exit with that
        code when the result is falsy.
        """

        use_exec: bool = False
        """
        Specify that this task should be executed in the same process, instead of
        as a subprocess. Note: This feature has limitations, such as not being
        compatible with tasks that are referenced by other tasks and not working on
        Windows.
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
        options: ExprTask.TaskOptions

        def _task_validations(self, config: PoeConfig, task_specs: TaskSpecFactory):
            """
            Perform validations on this TaskSpec that apply to a specific task type
            """
            from ..helpers.parse.core import ParseError

            try:
                self.task_type._substitute_env_vars(self.content.strip(), {})  # type: ignore[attr-defined]
            except (ValueError, ExpressionParseError, ParseError) as error:
                raise ConfigValidationError(f"Invalid expression: {error}")

    @classmethod
    def __schema_fragment__(cls, ctx: Any) -> dict:
        """
        Override: forbid the ``use_exec`` + ``capture_stdout`` combination
        (runtime ``TaskOptions.validate`` rejects it too).
        """
        fragment = super().__schema_fragment__(ctx)
        fragment["if"] = {
            "properties": {"use_exec": {"const": True}},
            "required": ["use_exec"],
            "additionalProperties": True,
        }
        # Encode the forbidden property as `{capture_stdout: false}`
        # rather than `{not: {required: [capture_stdout]}}`: semantically
        # identical, but the later fails ajv's strictRequired in schemastore
        fragment["then"] = {
            "properties": {"capture_stdout": False},
            "additionalProperties": True,
        }
        return fragment

    spec: TaskSpec

    async def _handle_run(
        self, context: RunContext, env: TaskEnv, task_state: PoeTaskRun
    ):
        from ..helpers.python import QUIET_INTERRUPT_HOOK, format_class

        if ignore_fail := self.spec.options.ignore_fail:
            task_state.ignore_failure(ignore_fail)

        self._parse_and_register_args(env)
        named_arg_values = env.get_args()
        # _extra_args is always available, even if no free args were passed
        named_arg_values.setdefault("_extra_args", [])

        imports = self.spec.options.imports

        # The env values class takes a name that no arg has, as args share its scope
        env_class = "__env"
        while env_class in named_arg_values:
            env_class += "_"

        expr, env_values = self.parse_content(
            named_arg_values, env, imports, env_class=env_class
        )
        argv = [self.spec.name, *self._get_python_argv(env)]

        src_path = self.ctx.config.project_dir / "src"
        src_path_append = (
            f"sys.path.append({str(src_path)!r});" if src_path.is_dir() else ""
        )

        script = [
            "import sys;",
            QUIET_INTERRUPT_HOOK,
            f"{src_path_append}sys.argv = {argv!r};",
            (f"import {', '.join(imports)}; " if imports else ""),
            f"{format_class(named_arg_values)}",
            f"{format_class(env_values, classname=env_class)}",
            f"result = ({expr});",
            "print(result);",
        ]

        falsy_return_code = int(self.spec.options.get("assert"))
        if falsy_return_code:
            script.append(f"exit(0 if result else {falsy_return_code});")

        # Exactly which python executable to use is usually resolved by the executor
        # It's important that the script contains no line breaks to avoid issues on
        # windows
        cmd = ("python", "-c", "".join(script))

        self._print_action(self.spec.content.strip(), context.dry)
        executor = self._get_executor(context, env, resolve_python=True)
        process = await executor.execute(cmd, use_exec=self.spec.options.use_exec)
        await task_state.add_process(process, finalize=True)

    def _get_python_argv(self, env: TaskEnv) -> list[str]:
        """
        Get the CLI arguments that the expression receives in sys.argv, after the
        program name. Declared args are re-emitted from their parsed values with
        defaults applied, followed by any free arguments given after "--". Without
        declared args, all arguments are passed through as given.
        """
        named_arg_values, extra_args = self.get_parsed_arguments(env)
        if task_args := self.task_args:
            return [*task_args.format_argv(named_arg_values, env), *extra_args]
        return list(extra_args)

    def parse_content(
        self,
        args: dict[str, Any] | None,
        env: TaskEnv,
        imports: Iterable[str],
        env_class: str = "__env",
    ) -> tuple[str, dict[str, str]]:
        """
        Returns the expression to evaluate and the subset of env vars that it references

        Templated referenced to env vars are resolve before parsing the expression.

        Will raise an exception if the content contains invalid syntax or references
        python variables that are not in scope.
        """

        from ..helpers.python import resolve_expression

        expression, accessed_vars = self._substitute_env_vars(
            self.spec.content.strip(), env, env_class
        )

        expression = resolve_expression(
            source=expression,
            arguments=set(args or ()),
            allowed_vars={"sys", env_class, *imports, *_get_import_names(imports)},
        )
        # Strip out any new lines because they can be problematic on windows
        expression = re.sub(r"((\r\n|\r|\n) | (\r\n|\r|\n))", " ", expression)
        expression = re.sub(r"(\r\n|\r|\n)", " ", expression)

        return expression, accessed_vars

    @classmethod
    def _substitute_env_vars(
        cls, content: str, env: Mapping[str, str], env_class: str = "__env"
    ) -> tuple[str, dict[str, str]]:
        """
        Substitute ${template} references to env vars with a reference to a python class
        attribute like __env.var, and collect the accessed env vars so we can construct
        that class with the required attributes later.

        An expansion with an operator like ${VAR:-default} is resolved to a single
        string value, which is registered under a generated attribute name. An
        expansion inside a string literal is replaced by its value as text.
        """

        from ..helpers.parse import parse_template
        from ..helpers.parse.command import ParamExpansion

        template_nodes = list(parse_template(content, require_braces=True))
        params = [node for node in template_nodes if isinstance(node, ParamExpansion)]

        def render(replacements: Sequence[str]) -> str:
            replacement_iter = iter(replacements)
            return "".join(
                next(replacement_iter)
                if isinstance(node, ParamExpansion)
                else node.content
                for node in template_nodes
            )

        if not params:
            return render(()), {}

        values = [node.expand(env) for node in params]
        literal_params, expected_literals = _find_params_in_literals(
            content, values, render
        )

        # Generated names must not collide with variables referenced directly
        plain_names = {node.param_name for node in params if not node.operation}
        generated_names = (
            name for index in count() if (name := f"_{index}") not in plain_names
        )

        accessed_vars: dict[str, str] = {}
        replacements: list[str] = []
        for index, (node, value) in enumerate(zip(params, values, strict=True)):
            if (in_fstring := literal_params.get(index)) is not None:
                replacements.append(_escape_for_literal(value, in_fstring))
                continue
            attr_name = next(generated_names) if node.operation else node.param_name
            # An unset variable is still a string value, rather than nothing
            accessed_vars.setdefault(attr_name, value)
            replacements.append(f"{env_class}.{attr_name}")

        expression = render(replacements)
        if literal_params:
            _check_literal_values(expression, content, expected_literals)
        return expression, accessed_vars


def _get_import_names(imports: Iterable[str]) -> Iterator[str]:
    """
    Yield the names bound by each of the given imports, i.e. the alias if the import
    is like `module as alias`, or else the top level package name.
    """
    for import_ref in imports:
        match import_ref.split():
            case [_, "as", alias]:
                yield alias
            case [module_name, *_]:
                yield module_name.split(".")[0]


def _find_params_in_literals(
    content: str, values: Sequence[str], render: Callable[[Sequence[str]], str]
) -> tuple[dict[int, bool], Counter[str]]:
    """
    Find which of the template's params are inside a Python string literal, by
    rendering each as a unique marker and looking for the markers in the literals.

    Returns whether each such param is in the literal part of an f-string, and the
    values that the literals should have once the param values are inserted.
    """
    import ast
    from collections import Counter

    marker_prefix = "__poe_param_"
    while marker_prefix in content:
        marker_prefix += "_"
    try:
        tree = ast.parse(
            render([f"{marker_prefix}{index}__" for index in range(len(values))])
        )
    except SyntaxError:
        # Reported when the expression is resolved
        return {}, Counter()

    marker_pattern = re.compile(re.escape(marker_prefix) + r"(\d+)__")
    fstring_parts = {
        id(part)
        for node in ast.walk(tree)
        if isinstance(node, ast.JoinedStr)
        for part in node.values
    }
    literal_params: dict[int, bool] = {}
    expected_literals: Counter[str] = Counter()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Constant):
            continue
        if isinstance(node.value, bytes) and marker_prefix.encode() in node.value:
            raise ExpressionParseError(
                f"Templates can't be used in a bytes literal in expr: {content}"
            )
        if isinstance(node.value, str) and marker_pattern.search(node.value):
            for match in marker_pattern.finditer(node.value):
                literal_params[int(match[1])] = id(node) in fstring_parts
            # An empty part of an f-string isn't kept as a literal, and is safe
            if expected := marker_pattern.sub(
                lambda match: values[int(match[1])], node.value
            ):
                expected_literals[expected] += 1
    return literal_params, expected_literals


def _escape_for_literal(value: str, in_fstring: bool) -> str:
    """
    Escape the value to be inserted as text into a (not raw) string literal with any
    quote style.
    """
    escaped = value.replace("\\", "\\\\").replace("'", "\\'").replace('"', '\\"')
    escaped = re.sub(
        r"[\x00-\x1f\x7f]", lambda match: f"\\x{ord(match[0]):02x}", escaped
    )
    if in_fstring:
        escaped = escaped.replace("{", "{{").replace("}", "}}")
    return escaped


def _check_literal_values(expression: str, content: str, expected: Counter[str]):
    """
    Check that inserting values into string literals gave them the expected values,
    which isn't the case for example in a raw string.
    """
    import ast
    from collections import Counter

    try:
        actual = Counter(
            node.value
            for node in ast.walk(ast.parse(expression))
            if isinstance(node, ast.Constant) and isinstance(node.value, str)
        )
    except SyntaxError:
        actual = Counter()
    if expected - actual:
        raise ExpressionParseError(
            "Couldn't insert a template value into a string literal in expr, e.g."
            f" because it's a raw string: {content}"
        )
