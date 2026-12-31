import sys

import pytest


def test_expr_with_args(run_poe):
    result = run_poe("expr_with_args", project="expr")
    assert result.capture == (
        """Poe => "power level is " + (f"only {power_level}" """
        """if int(${power_level}) <= 9000 else 'over nine thousand!\')\n"""
    )
    assert result.stdout == "power level is only 42\n"
    assert result.stderr == ""

    result = run_poe("expr_with_args", "999", project="expr")
    assert result.capture == (
        """Poe => "power level is " + (f"only {power_level}" """
        """if int(${power_level}) <= 9000 else 'over nine thousand!\')\n"""
    )
    assert result.stdout == "power level is only 999\n"
    assert result.stderr == ""

    result = run_poe("expr_with_args", "9001", project="expr")
    assert result.capture == (
        """Poe => "power level is " + (f"only {power_level}" """
        """if int(${power_level}) <= 9000 else 'over nine thousand!\')\n"""
    )
    assert result.stdout == "power level is over nine thousand!\n"
    assert result.stderr == ""


def test_expr_with_argv(run_poe):
    result = run_poe("expr_with_argv", "999", project="expr")
    assert result.capture == (
        """Poe => "power level is " + (f"only {sys.argv[1]}" """
        """if int(sys.argv[1]) <= 9000 else 'over nine thousand!\')\n"""
    )
    assert result.stdout == "power level is only 999\n"
    assert result.stderr == ""

    result = run_poe("expr_with_argv", "9001", project="expr")
    assert result.capture == (
        """Poe => "power level is " + (f"only {sys.argv[1]}" """
        """if int(sys.argv[1]) <= 9000 else 'over nine thousand!\')\n"""
    )
    assert result.stdout == "power level is over nine thousand!\n"
    assert result.stderr == ""


def test_expr_with_env_vars(run_poe):
    result = run_poe(
        "expr_with_env_vars",
        "999",
        project="expr",
        env={"VAR_FOO": "foo", "VAR_BAR": "2", "VAR_BAZ": "boo"},
    )
    assert result.capture == (
        "Poe => [${VAR_FOO} * int(${VAR_BAR})][0] + (f'{${VAR_BAZ}}') + ${NOTHING}\n"
    )
    assert result.stdout == "foofooboo\n"
    assert result.stderr == ""


def test_expr_with_imports(run_poe):
    result = run_poe("expr_with_imports", project="expr")
    assert result.capture == "Poe => bool(re.match(r'^\\S+@\\S+\\.\\S+$', ${EMAIL}))\n"
    assert result.stdout == "True\n"
    assert result.stderr == ""

    result = run_poe("expr_with_imports", project="expr", env={"EMAIL": "lol"})
    assert result.capture == "Poe => bool(re.match(r'^\\S+@\\S+\\.\\S+$', ${EMAIL}))\n"
    assert result.stdout == "False\n"
    assert result.stderr == ""


def test_expr_with_assert(run_poe_subproc):
    result = run_poe_subproc("expr_with_assert", "-2", project="expr")
    assert result.capture == "Poe => min_value < 3\n"
    assert result.stdout == "True\n"
    assert result.stderr == ""
    assert result.code == 0

    result = run_poe_subproc("expr_with_assert", "4", project="expr")
    assert result.capture == "Poe => min_value < 3\n"
    assert result.stdout == "False\n"
    assert result.stderr == ""
    assert result.code == 1


def test_expr_with_uses(run_poe):
    result = run_poe("expr_with_uses", project="expr")
    assert result.capture == (
        "Poe <= 0\n"
        "Poe => f'There have been {${GOOD_DAYS}} since the last failed test.'\n"
    )
    assert result.stdout == "There have been 0 since the last failed test.\n"
    assert result.stderr == ""
    assert result.code == 0


def test_christmas_tree_expr(run_poe):
    result = run_poe("christmas_tree_expr", project="expr")

    # capture is a bit complicated, not that interesting
    assert result.stdout == "True\n"
    assert result.stderr == ""
    assert result.code == 0


@pytest.mark.parametrize(
    ("cli_args", "expected_dict"),
    [
        pytest.param(
            (),
            "{'non': False, 'tru': True, 'fal': False, 'txt': True}",
            id="defaults",
        ),
        pytest.param(
            ("--non", "--tru", "--fal", "--txt"),
            "{'non': True, 'tru': False, 'fal': True, 'txt': False}",
            id="all_toggled",
        ),
        pytest.param(
            ("--non", "--tru"),
            "{'non': True, 'tru': False, 'fal': False, 'txt': True}",
            id="partial",
        ),
    ],
)
def test_expr_boolean_flag(
    run_poe, cli_args: tuple[str, ...], expected_dict: str
) -> None:
    """
    Boolean args reach an expr task as real Python bools — the parser
    coerces both TOML bools (``tru``) and recognised string literals
    (``txt`` → ``"true"``) to True/False before the expr is evaluated.
    """
    result = run_poe("booleans", *cli_args, project="expr")
    assert result.capture == "Poe => {'non':non, 'tru':tru, 'fal':fal, 'txt':txt}\n"
    assert result.stdout == f"{expected_dict}\n"


def test_expr_multi_value_typed_list(run_poe):
    """Expr tasks receive multiple args as typed Python lists"""
    result = run_poe(
        "multi_value_expr", "--nums", "1", "2", "3", "--words", "a", "b", project="expr"
    )
    assert result.stdout == "{'nums': [1, 2, 3], 'words': ['a', 'b']}\n"


def test_expr_multi_value_not_provided(run_poe):
    """
    Multiple args not provided (and with no default): expr sees an empty list,
    not None — a multiple arg always surfaces as a list.
    """
    result = run_poe("multi_value_expr", project="expr")
    assert result.stdout == "{'nums': [], 'words': []}\n"


def test_expr_multi_value_empty_flag(run_poe):
    """Multiple args provided with no values (--nums --words): expr sees empty lists"""
    result = run_poe("multi_value_expr", "--nums", "--words", project="expr")
    assert result.stdout == "{'nums': [], 'words': []}\n"


def test_expr_private_arg_accessible(run_poe):
    """Private args are accessible as typed values in expr tasks"""
    result = run_poe("private_arg_expr", project="expr")
    assert result.stdout == "{'_flag': True, '_FLAG': True}\n"


def test_expr_private_arg_negated(run_poe):
    """Inferred option names strip leading underscores for expr arg declarations too"""
    result = run_poe("private_arg_expr", "--flag", project="expr")
    assert result.stdout == "{'_flag': False, '_FLAG': True}\n"


def test_expr_env_access_uses_typed_and_templated_channels(run_poe):
    result = run_poe("bool_env_access_expr", project="expr")
    assert result.stdout == "{'typed': True, 'templated': 'True'}\n"


def test_expr_env_access_unset_bool_arg_preserves_typed_false(run_poe):
    result = run_poe("bool_env_access_expr", "--MY_FLAG", project="expr")
    assert result.stdout == "{'typed': False, 'templated': ''}\n"


def test_expr_task_extra_args_available_as_list(run_poe):
    """Free args are available as _extra_args (list[str]) in expr tasks"""
    result = run_poe("count-extra-args", "foo", "bar", "baz", project="expr")
    assert result.capture == "Poe => len(_extra_args)\n"
    assert result.stdout == "3\n"
    assert result.stderr == ""


def test_expr_task_extra_args_empty_list_without_free_args(run_poe):
    """
    _extra_args is an empty list when no free args are passed
    """
    result = run_poe("count-extra-args", project="expr")
    assert result.capture == "Poe => len(_extra_args)\n"
    assert result.stdout == "0\n"
    assert result.stderr == ""

    result = run_poe("label-extra-args", project="expr")
    assert result.capture == "Poe => f'{label}: {_extra_args}'\n"
    assert result.stdout == "Files: []\n"


def test_expr_task_extra_args_combined_with_named_arg(run_poe):
    """_extra_args can be used alongside named args in expr tasks"""
    result = run_poe(
        "label-extra-args", "--label=Sources", "--", "a.py", "b.py", project="expr"
    )
    assert result.capture == "Poe => f'{label}: {_extra_args}'\n"
    assert result.stdout == "Sources: ['a.py', 'b.py']\n"


# ---------------------------------------------------------------------------
# Parameter expansion operators (:- and :+) in expr tasks
# ---------------------------------------------------------------------------


def test_expr_default_operator_in_env(temp_pyproject, run_poe):
    """
    ${VAR:-default} in an expr task's env: uses the default when the var is
    unset, and the var's value when set.
    """
    project_path = temp_pyproject("""
        [tool.poe.tasks.show]
        expr = "'hello ' + ${GREETING}"

        [tool.poe.tasks.show.env]
        GREETING = "${POE_TEST_NAME:-world}"
        """)
    # When POE_TEST_NAME is unset, the default "world" is used
    result = run_poe("show", cwd=project_path)
    assert result.code == 0
    assert result.stdout == "hello world\n"
    assert result.stderr == ""

    # When POE_TEST_NAME is set, its value is used instead
    result = run_poe("show", cwd=project_path, env={"POE_TEST_NAME": "alice"})
    assert result.code == 0
    assert result.stdout == "hello alice\n"
    assert result.stderr == ""


def test_expr_operator_operands_are_string_values(temp_pyproject, run_poe):
    """
    An expansion with the :- or :+ operator evaluates to one string value, whichever
    branch is taken, rather than pasting the operand into the expression as source.
    """
    project_path = temp_pyproject("""
        [tool.poe.tasks.ops]
        expr = "(${POE_TEST_X:-fb}, ${POE_TEST_X:+alt}, ${POE_TEST_X:-42})"
        """)
    result = run_poe("ops", cwd=project_path)
    assert result.code == 0, result.capture + result.stderr
    assert result.capture == (
        "Poe => (${POE_TEST_X:-fb}, ${POE_TEST_X:+alt}, ${POE_TEST_X:-42})\n"
    )
    assert result.stdout == "('fb', '', '42')\n"
    assert result.stderr == ""

    result = run_poe("ops", cwd=project_path, env={"POE_TEST_X": ""})
    assert result.code == 0, result.capture + result.stderr
    assert result.stdout == "('fb', '', '42')\n"
    assert result.stderr == ""

    result = run_poe("ops", cwd=project_path, env={"POE_TEST_X": "7"})
    assert result.code == 0, result.capture + result.stderr
    assert result.stdout == "('7', 'alt', '7')\n"
    assert result.stderr == ""


def test_expr_operator_operand_quoting(temp_pyproject, run_poe):
    """
    Quotes in an operator operand are removed as in the env option and cmd tasks,
    and an escaped quote is kept as a literal character.
    """
    project_path = temp_pyproject("""
        [tool.poe.tasks.quoted]
        expr = \"\"\"(
          ${POE_TEST_X:-'fb'}, ${POE_TEST_X:+'a b'}, ${POE_TEST_X:-"d"}
        )\"\"\"

        [tool.poe.tasks.escaped]
        expr = "${POE_TEST_X:-\\\\'fb\\\\'}"
        """)
    result = run_poe("quoted", cwd=project_path)
    assert result.code == 0, result.capture + result.stderr
    assert result.stdout == "('fb', '', 'd')\n"
    assert result.stderr == ""

    result = run_poe("quoted", cwd=project_path, env={"POE_TEST_X": "x"})
    assert result.code == 0, result.capture + result.stderr
    assert result.stdout == "('x', 'a b', 'x')\n"
    assert result.stderr == ""

    result = run_poe("escaped", cwd=project_path)
    assert result.code == 0, result.capture + result.stderr
    assert result.stdout == "'fb'\n"
    assert result.stderr == ""


def test_expr_operator_operand_with_nested_expansion(temp_pyproject, run_poe):
    """
    A nested expansion inside an operator operand is part of the operand's string
    value.
    """
    project_path = temp_pyproject("""
        [tool.poe.tasks.nested]
        expr = "(${POE_TEST_A:-pre-${POE_TEST_B}}, ${POE_TEST_A:+${POE_TEST_B}-post})"
        """)
    result = run_poe("nested", cwd=project_path)
    assert result.code == 0, result.capture + result.stderr
    assert result.stdout == "('pre-', '')\n"
    assert result.stderr == ""

    result = run_poe("nested", cwd=project_path, env={"POE_TEST_B": "b"})
    assert result.code == 0, result.capture + result.stderr
    assert result.stdout == "('pre-b', '')\n"
    assert result.stderr == ""

    result = run_poe(
        "nested", cwd=project_path, env={"POE_TEST_A": "", "POE_TEST_B": "b"}
    )
    assert result.code == 0, result.capture + result.stderr
    assert result.stdout == "('pre-b', '')\n"
    assert result.stderr == ""

    result = run_poe(
        "nested", cwd=project_path, env={"POE_TEST_A": "a", "POE_TEST_B": "b"}
    )
    assert result.code == 0, result.capture + result.stderr
    assert result.stdout == "('a', 'b-post')\n"
    assert result.stderr == ""


def test_expr_operator_value_converted_explicitly(temp_pyproject, run_poe):
    """
    An operator value is a string even when the operand looks like a number, so it
    must be converted explicitly to be used as one.
    """
    project_path = temp_pyproject("""
        [tool.poe.tasks.next-port]
        expr = "int(${POE_TEST_PORT:-8000}) + 1"

        [tool.poe.tasks.greet]
        expr = "${POE_TEST_NAME:-world}"

        [tool.poe.tasks.unconverted]
        expr = "${POE_TEST_COUNT:-42} + 1"
        """)
    result = run_poe("next-port", cwd=project_path)
    assert result.code == 0, result.capture + result.stderr
    assert result.stdout == "8001\n"

    result = run_poe("next-port", cwd=project_path, env={"POE_TEST_PORT": "9000"})
    assert result.code == 0, result.capture + result.stderr
    assert result.stdout == "9001\n"

    result = run_poe("greet", cwd=project_path)
    assert result.code == 0, result.capture + result.stderr
    assert result.stdout == "world\n"

    result = run_poe("unconverted", cwd=project_path)
    assert result.code != 0
    assert "TypeError" in result.stderr


def test_expr_unparsable_operand_is_config_error(temp_pyproject, run_poe):
    """
    An operand that can't be parsed, like one with an unmatched quote, is reported
    as a config error rather than crashing.
    """
    project_path = temp_pyproject("""
        [tool.poe.tasks.bad]
        expr = "${POE_TEST_X:-it's}"

        [tool.poe.tasks.other]
        cmd = "echo hi"
        """)
    result = run_poe("other", cwd=project_path)
    assert result.code == 1
    assert (
        "Error: Invalid task 'bad'\n"
        "     | Invalid expression: Unexpected end of input with unmatched single quote"
    ) in result.capture


def test_expr_template_in_string_literal(temp_pyproject, run_poe):
    """
    A template inside a string literal is replaced by its value as text, with or
    without an operator, including in the literal parts and format spec of an
    f-string.
    """
    project_path = temp_pyproject("""
        [tool.poe.tasks.literals]
        expr = \"\"\"(
          '${POE_TEST_X:-lit}', "<${POE_TEST_X}>", '''${POE_TEST_X}''',
          f'{${POE_TEST_X:-n}!r}:${POE_TEST_X:-lit}', ${POE_TEST_X}
        )\"\"\"

        [tool.poe.tasks.format-spec]
        expr = "f'{3.14159:.${POE_TEST_PRECISION:-2}f}'"
        """)
    result = run_poe("literals", cwd=project_path)
    assert result.code == 0, result.capture + result.stderr
    assert result.stdout == "('lit', '<>', '', \"'n':lit\", '')\n"
    assert result.stderr == ""

    tricky_value = 'it\'s "q" \\ {b}'
    result = run_poe("literals", cwd=project_path, env={"POE_TEST_X": tricky_value})
    assert result.code == 0, result.capture + result.stderr
    expected = (
        tricky_value,
        f"<{tricky_value}>",
        tricky_value,
        f"{tricky_value!r}:{tricky_value}",
        tricky_value,
    )
    assert result.stdout == f"{expected!r}\n"
    assert result.stderr == ""

    result = run_poe("format-spec", cwd=project_path)
    assert result.code == 0, result.capture + result.stderr
    assert result.stdout == "3.14\n"

    result = run_poe("format-spec", cwd=project_path, env={"POE_TEST_PRECISION": "4"})
    assert result.code == 0, result.capture + result.stderr
    assert result.stdout == "3.1416\n"


def test_expr_template_in_string_literal_is_not_code(temp_pyproject, run_poe):
    """
    A value inserted into a string literal stays text, even if it looks like code
    that would close the literal. An empty value can make up a whole f-string part.
    """
    project_path = temp_pyproject("""
        [tool.poe.tasks.literals]
        expr = \"\"\"(
          '<${POE_TEST_X}>', "<${POE_TEST_X}>", f'<${POE_TEST_X}>', f'${POE_TEST_X}'
        )\"\"\"

        [tool.poe.tasks.whole-spec]
        expr = "f'{3:${POE_TEST_X}}'"
        """)
    for payload in (
        "' + str(1 + 1) + '",
        "\\\\' + str(1 + 1) + \\\\'",
        '" + str(1 + 1) + "',
        "{1 + 1}",
        "}{1 + 1}{",
        "line\nbreak",
        "\r\nx",
    ):
        result = run_poe("literals", cwd=project_path, env={"POE_TEST_X": payload})
        assert result.code == 0, result.capture + result.stderr
        expected = (f"<{payload}>", f"<{payload}>", f"<{payload}>", payload)
        assert result.stdout == f"{expected!r}\n"
        assert result.stderr == ""

    result = run_poe("literals", cwd=project_path)
    assert result.code == 0, result.capture + result.stderr
    assert result.stdout == "('<>', '<>', '<>', '')\n"

    result = run_poe("whole-spec", cwd=project_path)
    assert result.code == 0, result.capture + result.stderr
    assert result.stdout == "3\n"

    # Evaluated as a nested field, {1} would give the format spec 1 and print 3.
    # Instead it's either rejected, or used as is and so an invalid format spec.
    result = run_poe("whole-spec", cwd=project_path, env={"POE_TEST_X": "{1}"})
    assert result.code == 1
    assert result.stdout == ""


def test_expr_template_in_literal_with_marker_like_text(temp_pyproject, run_poe):
    """
    Text in the expression that looks like the markers used to find templates in
    string literals, also once escapes and implicit concatenation are applied, is
    left as is.
    """
    project_path = temp_pyproject("""
        [tool.poe.tasks.plain]
        expr = "('__poe_param_0__', '${POE_TEST_X}')"

        [tool.poe.tasks.concatenated]
        expr = "'__poe_' 'param_0__' + '${POE_TEST_X}'"

        [tool.poe.tasks.escaped]
        expr = "'\\\\x5f_poe_param_0__ ${POE_TEST_X}'"
        """)
    for task, expected in (
        ("plain", "('__poe_param_0__', 'x')"),
        ("concatenated", "__poe_param_0__x"),
        ("escaped", "__poe_param_0__ x"),
    ):
        result = run_poe(task, cwd=project_path, env={"POE_TEST_X": "x"})
        assert result.code == 0, result.capture + result.stderr
        assert result.stdout == f"{expected}\n"
        assert result.stderr == ""


def test_expr_error_quotes_content_as_written(temp_pyproject, run_poe):
    """
    An error about the expression quotes it as written in the task, rather than with
    its templates substituted, and so never includes their values.
    """
    project_path = temp_pyproject("""
        [tool.poe.tasks.walrus]
        expr = "('${POE_TEST_X}', ${POE_TEST_X}, ${POE_TEST_X:-x}, (y := 1))"

        [tool.poe.tasks.syntax]
        expr = "'${POE_TEST_X}' + "
        """)
    result = run_poe("walrus", cwd=project_path, env={"POE_TEST_X": "s3cret"})
    assert result.code == 1
    assert (
        "Error: Expression should not include named expressions:"
        " ('${POE_TEST_X}', ${POE_TEST_X}, ${POE_TEST_X:-x}, (y := 1))"
    ) in result.capture
    assert "s3cret" not in result.capture + result.stderr

    result = run_poe("syntax", cwd=project_path, env={"POE_TEST_X": "s3cret"})
    assert result.code == 1
    assert (
        "Error: Invalid expr content: '${POE_TEST_X}' +\n"
        "     | From: SyntaxError('invalid syntax')"
    ) in result.capture


def test_expr_template_in_literal_with_line_break(temp_pyproject, run_poe):
    """
    A value with a line break keeps it in a string literal, or is an error where
    Python can't write the literal on one line.
    """
    project_path = temp_pyproject("""
        [tool.poe.tasks.bare]
        expr = "'<${POE_TEST_X}>'"

        [tool.poe.tasks.unicode-prefix]
        expr = "u'<${POE_TEST_X}>'"

        [tool.poe.tasks.nested-in-fstring]
        expr = \"\"\"f"{'<${POE_TEST_X}>'.strip()}" \"\"\"
        """)
    for task in ("bare", "unicode-prefix"):
        result = run_poe(task, cwd=project_path, env={"POE_TEST_X": "a\nb"})
        assert result.code == 0, result.capture + result.stderr
        assert result.stdout.splitlines() == ["<a", "b>"]
        assert result.stderr == ""

    result = run_poe("nested-in-fstring", cwd=project_path, env={"POE_TEST_X": "a\nb"})
    if sys.version_info >= (3, 12):
        assert result.code == 0, result.capture + result.stderr
        assert result.stdout.splitlines() == ["<a", "b>"]
    else:
        # A string inside an f-string can't have an escape before Python 3.12
        assert result.code == 1
        assert (
            "Error: Couldn't insert a template value into a string literal in expr"
        ) in result.capture


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX env var encoding")
def test_expr_template_in_literal_with_undecodable_value(temp_pyproject, run_poe):
    """
    A value from env var bytes that aren't valid UTF-8 can be inserted into a string
    literal, and fails cleanly where it can't be.
    """
    project_path = temp_pyproject("""
        [tool.poe.tasks.plain]
        expr = "ascii('<${POE_TEST_X}>')"

        [tool.poe.tasks.whole-spec]
        expr = "f'{3:${POE_TEST_X}}'"
        """)
    result = run_poe("plain", cwd=project_path, env={"POE_TEST_X": "\udcff"})
    assert result.code == 0, result.capture + result.stderr
    assert result.stdout == "'<\\udcff>'\n"

    result = run_poe("whole-spec", cwd=project_path, env={"POE_TEST_X": "\udcff"})
    assert result.code == 1
    assert result.stdout == ""
    assert "UnicodeEncodeError" not in result.capture


def test_expr_template_in_literal_edge_cases(temp_pyproject, run_poe):
    """
    Content where a template in a string literal can't be handled fails cleanly,
    and text next to a template can't be mistaken for a template.
    """
    project_path = temp_pyproject("""
        [tool.poe.tasks.comment]
        expr = \"\"\"('${POE_TEST_X}'  # a comment
        )\"\"\"

        [tool.poe.tasks.keyword]
        expr = "dict(${POE_TEST_X}=1, y='\\\\\\\\x5f_poe_param_0__')"

        [tool.poe.tasks.adjacent]
        expr = "'${POE_TEST_X}poe_param_1__' + ${POE_TEST_Y}"
        """)
    env = {"POE_TEST_X": "x", "POE_TEST_Y": "y"}
    # Line breaks are stripped from the expression, so the comment swallows the rest
    result = run_poe("comment", cwd=project_path, env=env)
    assert result.code == 1
    assert (
        "Error: Couldn't insert a template value into a string literal in expr"
    ) in result.capture

    result = run_poe("keyword", cwd=project_path, env=env)
    assert result.code == 1
    assert "Error: Invalid expr content: dict(${POE_TEST_X}=1" in result.capture

    result = run_poe("adjacent", cwd=project_path, env=env)
    assert result.code == 0, result.capture + result.stderr
    assert result.stdout == "xpoe_param_1__y\n"
    assert result.stderr == ""


def test_expr_template_in_debug_fstring(temp_pyproject, run_poe):
    """
    A template in the expression of a debug f-string like f"{${X}=}" is a value in
    code, even though Python copies the expression into the label as a literal. A
    template in a literal there is still inserted as text.
    """
    project_path = temp_pyproject("""
        [tool.poe.tasks.direct]
        expr = 'f"{${POE_TEST_X}=}"'

        [tool.poe.tasks.call]
        expr = 'f"{len(${POE_TEST_X})=}"'

        [tool.poe.tasks.conversion]
        expr = 'f"{${POE_TEST_X}=!s}"'

        [tool.poe.tasks.literal]
        expr = \"\"\"f"{'${POE_TEST_X}'=}" \"\"\"
        """)
    env = {"POE_TEST_X": "abc"}
    for task, expected_end in (
        ("direct", "='abc'\n"),
        ("call", ")=3\n"),
        ("conversion", "=abc\n"),
    ):
        result = run_poe(task, cwd=project_path, env=env)
        assert result.code == 0, result.capture + result.stderr
        assert result.stdout.endswith(expected_end)
        assert result.stderr == ""

    result = run_poe("literal", cwd=project_path, env=env)
    assert result.code == 0, result.capture + result.stderr
    assert result.stdout == "'abc'='abc'\n"


def test_expr_template_as_identifier_in_debug_fstring(temp_pyproject, run_poe):
    """
    A template used as part of an identifier in a debug f-string, e.g. as a keyword
    or attribute name, is treated as code like elsewhere, so no internal marker gets
    into the output or an error message.
    """
    project_path = temp_pyproject("""
        [tool.poe.tasks.keyword]
        expr = "f'{dict(${POE_TEST_X}=1)=}'"

        [tool.poe.tasks.attribute]
        expr = "f'{str.${POE_TEST_X}=}'"
        """)
    env = {"POE_TEST_X": "upper"}
    result = run_poe("keyword", cwd=project_path, env=env)
    assert result.code == 1
    assert "Error: Invalid expr content: f'{dict(${POE_TEST_X}=1)=}'" in result.capture

    result = run_poe("attribute", cwd=project_path, env=env)
    assert result.code == 1
    assert "__poe_param" not in result.capture + result.stdout + result.stderr


@pytest.mark.skipif(sys.version_info < (3, 14), reason="t-strings need Python 3.14")
def test_expr_template_in_tstring(temp_pyproject, run_poe):
    """
    A template in a t-string is inserted as text in its literal parts and in
    literals inside its interpolations, which also report the inserted value in
    their expression text.
    """
    project_path = temp_pyproject("""
        [tool.poe.tasks.tstring]
        expr = \"\"\"(
          t"${POE_TEST_X}".strings, t"{1}${POE_TEST_X}".strings,
          t"{'${POE_TEST_X}'}".interpolations[0].value,
          t"{len('${POE_TEST_X}')}".interpolations[0].value,
          t"{'${POE_TEST_X}'}".interpolations[0].expression,
        )\"\"\"
        """)
    result = run_poe("tstring", cwd=project_path, env={"POE_TEST_X": "abc"})
    assert result.code == 0, result.capture + result.stderr
    assert result.stdout == "(('abc',), ('', 'abc'), 'abc', 3, \"'abc'\")\n"
    assert result.stderr == ""

    result = run_poe("tstring", cwd=project_path, env={"POE_TEST_X": ""})
    assert result.code == 0, result.capture + result.stderr
    assert result.stdout == "(('',), ('', ''), '', 0, \"''\")\n"
    assert result.stderr == ""


def test_expr_template_in_raw_or_bytes_literal(temp_pyproject, run_poe):
    """
    A template in a raw string gets the value as is, and in a bytes literal gets
    the value encoded as UTF-8.
    """
    project_path = temp_pyproject("""
        [tool.poe.tasks.literals]
        expr = "ascii((r'<${POE_TEST_X}>', b'\\\\xff<${POE_TEST_X}>'))"
        """)
    result = run_poe("literals", cwd=project_path, env={"POE_TEST_X": "a\\b'é"})
    assert result.code == 0, result.capture + result.stderr
    # Printed with ascii() as Windows may not print non-ASCII characters
    expected = ("<a\\b'é>", b"\xff" + "<a\\b'é>".encode())
    assert result.stdout == f"{expected!a}\n"
    assert result.stderr == ""


def test_expr_arg_named_like_env_class(temp_pyproject, run_poe):
    """
    An arg named __env is available by its bare name, and doesn't hide the values
    of templates.
    """
    project_path = temp_pyproject("""
        [tool.poe.tasks.shadow]
        expr = "(__env, ${POE_TEST_X}, ${POE_TEST_X:-fb})"
        args = ["__env"]
        """)
    result = run_poe(
        "shadow", "--env", "arg", cwd=project_path, env={"POE_TEST_X": "x"}
    )
    assert result.code == 0, result.capture + result.stderr
    assert result.stdout == "('arg', 'x', 'x')\n"
    assert result.stderr == ""


def test_expr_env_class_avoids_import_names(temp_pyproject, run_poe):
    """
    The env values class doesn't take the name of an import either.
    """
    project_path = temp_pyproject("""
        [tool.poe.tasks.show]
        expr = "(__env, __env_.pi, ${POE_TEST_X})"
        args = ["__env"]
        imports = ["math as __env_"]
        """)
    result = run_poe("show", "--env", "arg", cwd=project_path, env={"POE_TEST_X": "x"})
    assert result.code == 0, result.capture + result.stderr
    assert result.stdout == "('arg', 3.141592653589793, 'x')\n"
    assert result.stderr == ""


def test_expr_operator_values_dont_collide_with_vars(temp_pyproject, run_poe):
    """
    The values of operator expansions don't clash with variables referenced
    directly, even ones named like the generated attributes.
    """
    project_path = temp_pyproject("""
        [tool.poe.tasks.collide]
        expr = "(${_0}, ${POE_TEST_X:-fb}, ${_1}, ${POE_TEST_X:+alt}, ${_0})"
        """)
    result = run_poe(
        "collide", cwd=project_path, env={"_0": "zero", "_1": "one", "POE_TEST_X": ""}
    )
    assert result.code == 0, result.capture + result.stderr
    assert result.stdout == "('zero', 'fb', 'one', '', 'zero')\n"
    assert result.stderr == ""


def test_expr_alternate_operator_in_env(temp_pyproject, run_poe):
    """
    ${VAR:+alternate} in an expr task's env: uses the alternate when the var
    is set, and empty string when unset.
    """
    project_path = temp_pyproject("""
        [tool.poe.tasks.show]
        expr = "'mode: ' + ${MODE}"

        [tool.poe.tasks.show.env]
        MODE = "${DEBUG:+debug}"
        """)
    # When DEBUG is set, the alternate "debug" is used
    result = run_poe("show", cwd=project_path, env={"DEBUG": "1"})
    assert result.code == 0
    assert result.stdout == "mode: debug\n"
    assert result.stderr == ""

    # When DEBUG is unset, the result is empty
    result = run_poe("show", cwd=project_path)
    assert result.code == 0
    assert result.stdout == "mode: \n"
    assert result.stderr == ""


def test_expr_method_call_on_arg(run_poe):
    result = run_poe("method-on-arg", "--name", "Ab", project="expr")
    assert result.capture == (
        "Poe => name.upper() + ''.join(part.lower() for part in [name])\n"
    )
    assert result.stdout == "ABab\n"
    assert result.stderr == ""


def test_expr_references_dotted_and_aliased_imports(run_poe):
    """
    Names bound by imports like `pkg.mod` or `pkg.mod as alias` can be referenced,
    whether or not they're called.
    """
    result = run_poe("dotted-import-call", project="expr")
    assert result.code == 0, result.capture + result.stderr
    assert result.stdout == "&lt;a&gt;&amp;xml.sax.saxutilsos\n"
    assert result.stderr == ""


def test_expr_method_call_on_undefined_name(run_poe):
    result = run_poe("undefined-call-target", project="expr")
    assert result.code == 1
    assert (
        "Error: Invalid variable reference in expr: undefined_module" in result.capture
    )


def test_expr_arg_in_dict_comprehension_value(temp_pyproject, run_poe):
    """
    An arg referenced in the value of a dict comprehension is resolved, just like one
    referenced in its key
    """
    project_path = temp_pyproject("""
        [tool.poe.tasks.show]
        expr = "{prefix + key: key + suffix for key in 'ab'}"
        args = ["prefix", "suffix"]
        """)
    result = run_poe("show", "--prefix=x", "--suffix=y", cwd=project_path)
    assert result.code == 0, result.capture + result.stderr
    assert result.stdout == "{'xa': 'ay', 'xb': 'by'}\n"
    assert result.stderr == ""


def test_expr_undefined_name_in_dict_comprehension_value(temp_pyproject, run_poe):
    project_path = temp_pyproject("""
        [tool.poe.tasks.show]
        expr = "{key: _nope for key in 'ab'}"
        """)
    result = run_poe("show", cwd=project_path)
    assert result.code == 1
    assert "Error: Invalid variable reference in expr: _nope" in result.capture


@pytest.mark.parametrize(
    ("expr", "expected_output"),
    [
        # every kind of lambda parameter is scoped to the lambda
        pytest.param(
            "(lambda first, /, *rest, sep, **extra: sep.join([first, *rest, *extra]))"
            "('a', 'b', sep=joiner, c=1)",
            "a-b-c\n",
            id="parameter_kinds",
        ),
        # a parameter default is evaluated outside of the lambda, so may be an arg
        pytest.param("(lambda sep=joiner: sep * 2)()", "--\n", id="default"),
        pytest.param("(lambda *, sep=joiner: sep * 2)()", "--\n", id="kwonly_default"),
    ],
)
def test_expr_lambda_parameters(temp_pyproject, run_poe, expr, expected_output):
    project_path = temp_pyproject(f"""
        [tool.poe.tasks.show]
        expr = "{expr}"
        args = ["joiner"]
        """)
    result = run_poe("show", "--joiner=-", cwd=project_path)
    assert result.code == 0, result.capture + result.stderr
    assert result.stdout == expected_output
    assert result.stderr == ""


def test_expr_unset_env_var_is_empty_string(temp_pyproject, run_poe):
    """
    An unset ${VAR} in expr content evaluates to an empty string value rather than
    vanishing from the expression source.
    """
    project_path = temp_pyproject("""
        [tool.poe.tasks.show]
        expr = "(${POE_TEST_UNSET_VAR}, len(${POE_TEST_UNSET_VAR}))"

        [tool.poe.tasks.venv-active]
        expr   = "${POE_TEST_UNSET_VENV}.endswith(target_venv)"
        assert = true
        args   = [{ name = "target-venv", default = ".venv", positional = true }]
        """)
    result = run_poe("show", cwd=project_path)
    assert result.code == 0, result.capture + result.stderr
    assert result.stdout == "('', 0)\n"
    assert result.stderr == ""

    result = run_poe("venv-active", cwd=project_path)
    assert result.code == 1, result.capture + result.stderr
    assert result.stdout == "False\n"
    assert result.stderr == ""

    result = run_poe(
        "venv-active", cwd=project_path, env={"POE_TEST_UNSET_VENV": "/x/.venv"}
    )
    assert result.code == 0, result.capture + result.stderr
    assert result.stdout == "True\n"


def test_expr_operator_depends_on_value_of_set_var(temp_pyproject, run_poe):
    """
    The default and alternate value operators treat a set but empty variable as
    empty.
    """
    project_path = temp_pyproject("""
        [tool.poe.tasks.ops]
        expr = "(${POE_TEST_EMPTY:-1}, ${POE_TEST_EMPTY:+2})"
        """)
    result = run_poe("ops", cwd=project_path, env={"POE_TEST_EMPTY": ""})
    assert result.code == 0, result.capture + result.stderr
    assert result.stdout == "('1', '')\n"
    assert result.stderr == ""


def test_expr_lazy_env_var(run_poe):
    """
    Lazily resolved variables like POE_GIT_DIR aren't mistaken for unset variables,
    with or without an operator.
    """
    result = run_poe("git-dir", project="expr")
    assert result.code == 0, result.capture + result.stderr
    assert result.stdout == "(True, 'True', True)\n"
    assert result.stderr == ""


def test_expr_alternate_operator_unset_var(temp_pyproject, run_poe):
    """
    An unset variable with the alternate value operator evaluates to an empty string
    value, matching a set-but-empty variable rather than vanishing from source.
    """
    project_path = temp_pyproject("""
        [tool.poe.tasks.ops]
        expr = "(${POE_TEST_UNSET:-1}, ${POE_TEST_UNSET:+2})"

        [tool.poe.tasks.fallback]
        expr = "(${POE_TEST_UNSET:+True} or False,)"

        [tool.poe.tasks.pair]
        expr = "(${POE_TEST_UNSET:+1}, ${POE_TEST_SET:+2})"
        """)
    result = run_poe("ops", cwd=project_path)
    assert result.code == 0, result.capture + result.stderr
    assert result.stdout == "('1', '')\n"
    assert result.stderr == ""

    result = run_poe("fallback", cwd=project_path)
    assert result.code == 0, result.capture + result.stderr
    assert result.stdout == "(False,)\n"
    assert result.stderr == ""

    result = run_poe("fallback", cwd=project_path, env={"POE_TEST_UNSET": "1"})
    assert result.code == 0, result.capture + result.stderr
    assert result.stdout == "('True',)\n"
    assert result.stderr == ""

    result = run_poe("pair", cwd=project_path, env={"POE_TEST_SET": "x"})
    assert result.code == 0, result.capture + result.stderr
    assert result.stdout == "('', '2')\n"
    assert result.stderr == ""


def test_expr_nested_param_expansion_unset_var(temp_pyproject, run_poe):
    """
    A nested ${VAR} inside a :- or :+ operator argument evaluates to an empty string
    when unset, rather than vanishing from the expression source.
    """
    project_path = temp_pyproject("""
        [tool.poe.tasks.default-nested]
        expr = "${POE_TEST_OUTER:-${POE_TEST_INNER}} == ''"

        [tool.poe.tasks.alt-nested]
        expr = "${POE_TEST_OUTER:+${POE_TEST_INNER}} == ''"

        [tool.poe.tasks.value-nested]
        expr = "(${POE_TEST_OUTER:-${POE_TEST_INNER}},)"
        """)
    result = run_poe("default-nested", cwd=project_path)
    assert result.code == 0, result.capture + result.stderr
    assert result.stdout == "True\n"
    assert result.stderr == ""

    result = run_poe("alt-nested", cwd=project_path, env={"POE_TEST_OUTER": "1"})
    assert result.code == 0, result.capture + result.stderr
    assert result.stdout == "True\n"
    assert result.stderr == ""

    result = run_poe("value-nested", cwd=project_path, env={"POE_TEST_INNER": "val"})
    assert result.code == 0, result.capture + result.stderr
    assert result.stdout == "('val',)\n"
    assert result.stderr == ""


def test_expr_nested_operator_empty_var(temp_pyproject, run_poe):
    """
    Nested :- and :+ operators inspect the actual env value of the inner variable
    rather than the __env.<name> placeholder string.
    """
    project_path = temp_pyproject("""
        [tool.poe.tasks.nested-default]
        expr = "${POE_TEST_OUTER:-${POE_TEST_INNER:-42}}"

        [tool.poe.tasks.nested-alt]
        expr = "${POE_TEST_OUTER:-${POE_TEST_INNER:+99}}"
        """)
    result = run_poe("nested-default", cwd=project_path, env={"POE_TEST_INNER": ""})
    assert result.code == 0, result.capture + result.stderr
    assert result.stdout == "42\n"
    assert result.stderr == ""

    result = run_poe(
        "nested-default",
        cwd=project_path,
        env={"POE_TEST_OUTER": "", "POE_TEST_INNER": ""},
    )
    assert result.code == 0, result.capture + result.stderr
    assert result.stdout == "42\n"
    assert result.stderr == ""

    result = run_poe(
        "nested-default",
        cwd=project_path,
        env={"POE_TEST_OUTER": "first", "POE_TEST_INNER": ""},
    )
    assert result.code == 0, result.capture + result.stderr
    assert result.stdout == "first\n"
    assert result.stderr == ""

    result = run_poe("nested-alt", cwd=project_path, env={"POE_TEST_INNER": ""})
    assert result.code == 0, result.capture + result.stderr
    assert result.stdout == "\n"
    assert result.stderr == ""

    result = run_poe("nested-alt", cwd=project_path, env={"POE_TEST_INNER": "1"})
    assert result.code == 0, result.capture + result.stderr
    assert result.stdout == "99\n"
    assert result.stderr == ""
