from __future__ import annotations

import re
from itertools import count
from typing import TYPE_CHECKING, Annotated, Any

from ..exceptions import ConfigValidationError, ExpressionParseError
from ..options.annotations import Metadata
from .base import PoeTask

if TYPE_CHECKING:
    import ast
    from collections.abc import Iterable, Iterator, Mapping, Sequence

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

        # The env values class takes a name that no arg or import has, as they share
        # its scope
        taken_names = {*named_arg_values, *_get_import_names(imports)}
        env_class = "__env"
        while env_class in taken_names:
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
        executor = self._get_executor(
            context, env, pipe_stderr=task_state.streams_stderr, resolve_python=True
        )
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

        content = self.spec.content.strip()
        expression, accessed_vars, literal_values = self._substitute_env_vars(
            content, env, env_class
        )

        try:
            expression = resolve_expression(
                source=expression,
                arguments=set(args or ()),
                allowed_vars={"sys", env_class, *imports, *_get_import_names(imports)},
            )
        except ExpressionParseError as error:
            # Quote the expression as written, not with its templates substituted, and
            # keep only the reason for a syntax error, as its details quote the source
            cause = error.__cause__
            if isinstance(cause, SyntaxError):
                cause = SyntaxError(cause.msg)
            raise ExpressionParseError(
                error.msg.replace(expression, content)
            ) from cause
        # Values are inserted into string literals only once the expression is
        # validated, so that error messages don't include them
        if literal_values:
            expression = _insert_literal_values(expression, content, literal_values)

        # Strip out any new lines because they can be problematic on windows
        expression = re.sub(r"((\r\n|\r|\n) | (\r\n|\r|\n))", " ", expression)
        expression = re.sub(r"(\r\n|\r|\n)", " ", expression)

        return expression, accessed_vars

    @classmethod
    def _substitute_env_vars(
        cls, content: str, env: Mapping[str, str], env_class: str = "__env"
    ) -> tuple[str, dict[str, str], dict[str, str]]:
        """
        Substitute ${template} references to env vars with a reference to a python class
        attribute like __env.var, and collect the accessed env vars so we can construct
        that class with the required attributes later.

        An expansion with an operator like ${VAR:-default} is resolved to a single
        string value, which is registered under a generated attribute name. An
        expansion inside a string literal is replaced by a unique marker instead, and
        returned with its value to be inserted later.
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
            return render(()), {}, {}

        # The marker prefix must not occur in the content, or in its literals' values,
        # which escapes, implicit concatenation or text next to a template could make
        # differ from the content. These are found with other markers of the same
        # form, so that the content parses the same way.
        literal_text = "\0".join(
            _iter_literal_values(
                render([f"__poe_other_{index}__" for index in range(len(params))])
            )
        )
        marker_prefix = "__poe_param_"
        while marker_prefix in content or marker_prefix in literal_text:
            marker_prefix += "_"
        markers = [f"{marker_prefix}{index}__" for index in range(len(params))]
        # A template is in a literal if its marker is in a literal and not also in an
        # identifier, as a debug f-string like f"{${X}=}" copies its code into one
        marker_source = render(markers)
        literal_markers = "\0".join(_iter_literal_values(marker_source))
        code_markers = _get_identifiers(marker_source)

        # Generated names must not collide with variables referenced directly
        plain_names = {node.param_name for node in params if not node.operation}
        generated_names = (
            name for index in count() if (name := f"_{index}") not in plain_names
        )

        accessed_vars: dict[str, str] = {}
        literal_values: dict[str, str] = {}
        replacements: list[str] = []
        for node, marker in zip(params, markers, strict=True):
            value = node.expand(env)
            if marker in literal_markers and marker not in code_markers:
                literal_values[marker] = value
                replacements.append(marker)
                continue
            attr_name = next(generated_names) if node.operation else node.param_name
            # An unset variable is still a string value, rather than nothing
            accessed_vars.setdefault(attr_name, value)
            replacements.append(f"{env_class}.{attr_name}")

        return render(replacements), accessed_vars, literal_values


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


def _iter_literal_values(source: str) -> Iterator[str]:
    """
    Yield the value of each string or bytes literal in the given source, or nothing
    if the source isn't a valid expression.
    """
    import ast

    try:
        tree = ast.parse(source, mode="eval")
    except (SyntaxError, RecursionError, MemoryError):
        # Reported, if at all, when the expression is resolved
        return
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant):
            if isinstance(node.value, str):
                yield node.value
            elif isinstance(node.value, bytes):
                yield node.value.decode("utf-8", "surrogateescape")


def _get_identifiers(source: str) -> str:
    """
    Return the identifiers in the given source, i.e. names and names of attributes,
    keyword arguments and parameters, separated by NUL, or nothing if the source
    isn't a valid expression.
    """
    import ast

    try:
        tree = ast.parse(source, mode="eval")
    except (SyntaxError, RecursionError, MemoryError):
        return ""
    return "\0".join(
        identifier
        for node in ast.walk(tree)
        if (
            identifier := (
                node.id
                if isinstance(node, ast.Name)
                else node.attr
                if isinstance(node, ast.Attribute)
                else node.arg
                if isinstance(node, ast.keyword | ast.arg)
                else None
            )
        )
    )


def _insert_literal_values(
    source: str, content: str, literal_values: Mapping[str, str]
) -> str:
    """
    Replace the markers in string literals of the given source with their values, by
    editing its syntax tree as data and generating the source again, so that no value
    can be read as code.
    """
    import ast

    marker_pattern = re.compile("|".join(map(re.escape, literal_values)))

    def insert_values(text: str) -> str:
        return marker_pattern.sub(lambda match: literal_values[match[0]], text)

    error = ExpressionParseError(
        f"Couldn't insert a template value into a string literal in expr: {content}"
    )
    try:
        tree = ast.parse(source, mode="eval")
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant):
                if isinstance(node.value, str):
                    node.value = insert_values(node.value)
                elif isinstance(node.value, bytes):
                    node.value = insert_values(
                        node.value.decode("utf-8", "surrogateescape")
                    ).encode("utf-8", "surrogateescape")
        # A t-string interpolation keeps a copy of its source, which ast.unparse writes
        # as is, so it's generated again from the edited expression
        interpolation_cls = getattr(ast, "Interpolation", None)
        for node in ast.walk(tree):
            if (
                interpolation_cls
                and isinstance(node, interpolation_cls)
                and marker_pattern.search(node.str)
            ):
                node.str = ast.unparse(node.value)
        expression = ast.unparse(tree)
        # The generated source must have exactly the syntax tree that was edited, and
        # be on one line so that no line breaks in literals are stripped later
        generated_tree = ast.parse(expression, mode="eval")
        _normalize_tree(tree)
        _normalize_tree(generated_tree)
        matches_tree = ast.dump(generated_tree) == ast.dump(tree)
    except (SyntaxError, ValueError, UnicodeError, RecursionError, MemoryError):
        raise error from None
    if not matches_tree or "\n" in expression or "\r" in expression:
        raise error
    return expression


def _normalize_tree(tree: ast.AST):
    """
    Remove details from the given syntax tree, in place, that don't change what the
    expression means: empty literal parts of f-strings and t-strings, which aren't
    kept by every Python version, and the u prefix of a string.
    """
    import ast

    template_str_cls = getattr(ast, "TemplateStr", ast.JoinedStr)
    for node in ast.walk(tree):
        if isinstance(node, ast.JoinedStr | template_str_cls):
            node.values = [
                part
                for part in node.values
                if not (isinstance(part, ast.Constant) and part.value == "")
            ]
        elif isinstance(node, ast.Constant):
            node.kind = None
