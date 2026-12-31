import sys

import pytest


def test_switch_on_platform(run_poe):
    common_prefix = "Poe <= override or sys.platform\n"
    result = run_poe("platform_dependent", project="switch")

    if sys.platform == "win32":
        assert (
            result.capture
            == f"{common_prefix}Poe => import sys; print('You are on windows.')\n"
        )
        assert result.stdout == "You are on windows.\n"

    elif sys.platform == "linux":
        assert (
            result.capture
            == f"{common_prefix}Poe => import sys; print('You are on linux.')\n"
        )
        assert result.stdout == "You are on linux.\n"

    elif sys.platform == "darwin":
        assert result.capture == f"{common_prefix}Poe => 'You are on a mac.'\n"
        assert result.stdout == "You are on a mac.\n"

    else:
        assert result.capture == (
            f"{common_prefix}Poe => import sys; "
            "print('Looks like you are running some exotic OS.')\n"
        )
        assert result.stdout == "Looks like you are running some exotic OS.\n"

    assert result.stderr == ""


def test_switch_on_override_arg(run_poe):
    common_prefix = "Poe <= override or sys.platform\n"
    result = run_poe("platform_dependent", "--override=Ti83", project="switch")
    assert result.capture == (
        f"{common_prefix}Poe => import sys; "
        "print('Looks like you are running some exotic OS.')\n"
    )
    assert result.stdout == "Looks like you are running some exotic OS.\n"
    assert result.stderr == ""


def test_switch_on_env_var(run_poe):
    common_prefix = "Poe <= int(${FOO_VAR}) % 2\n"
    result = run_poe("var_dependent", project="switch", env={"FOO_VAR": "42"})
    assert result.capture == common_prefix + "Poe => f'{${FOO_VAR}} is even'\n"
    assert result.stdout == "42 is even\n"
    assert result.stderr == ""

    result = run_poe("var_dependent", project="switch", env={"FOO_VAR": "99"})
    assert result.capture == (
        f"{common_prefix}Poe => import sys, os; "
        "print(os.environ['FOO_VAR'], 'is odd')\n"
    )
    assert result.stdout == "99 is odd\n"
    assert result.stderr == ""


def test_switch_default_pass(run_poe):
    result = run_poe("default_pass", project="switch")
    assert result.capture == "Poe <= poe_test_echo nothing\n"
    assert result.stdout == ""
    assert result.stderr == ""


def test_switch_default_fail(run_poe):
    result = run_poe("default_fail", project="switch")
    assert result.capture == (
        "Poe <= poe_test_echo nothing\n"
        "Error: Control value 'nothing' did not match any cases in switch task "
        "'default_fail'.\n"
    )
    assert result.stdout == ""
    assert result.stderr == ""


def test_switch_dry_run(run_poe):
    result = run_poe("-d", "var_dependent", project="switch")
    assert result.capture == (
        "Poe <= int(${FOO_VAR}) % 2\nPoe ?? unresolved case for switch task\n"
    )
    assert result.stdout == ""
    assert result.stderr == ""


def test_switch_in_in_graph(run_poe):
    result = run_poe("switcher_user", project="switch")
    assert result.capture == (
        "Poe <= 42\nPoe <= echo matched\nPoe => echo switched=matched\n"
    )
    assert result.stdout == "switched=matched\n"
    assert result.stderr == ""


def test_switch_multivalue_case(run_poe):
    for num in ("1", "3", "5"):
        result = run_poe("multivalue_case", project="switch", env={"WHATEVER": num})
        assert result.capture == (
            f"Poe <= poe_test_echo {num}\nPoe => import sys; print('It is in 1-5')\n"
        )
        assert result.stdout == "It is in 1-5\n"
        assert result.stderr == ""

    result = run_poe("multivalue_case", project="switch", env={"WHATEVER": "6"})
    assert result.capture == (
        "Poe <= poe_test_echo 6\nPoe => import sys; print('It is 6')\n"
    )
    assert result.stdout == "It is 6\n"
    assert result.stderr == ""

    result = run_poe("multivalue_case", project="switch", env={"WHATEVER": "7"})
    assert result.capture == (
        "Poe <= poe_test_echo 7\nPoe => import sys; print('It is not in 1-6')\n"
    )
    assert result.stdout == "It is not in 1-6\n"
    assert result.stderr == ""


def test_switch_capture_out(run_poe, projects):
    result = run_poe("capture_out", project="switch")
    assert result.capture == ("Poe <= 43\nPoe <= echo default\n")
    assert result.stdout == ""
    assert result.stderr == ""

    output_path = projects["switch"].joinpath("out.txt")
    try:
        with output_path.open("r") as output_file:
            assert output_file.read() == "default\n"
    finally:
        output_path.unlink()


@pytest.mark.parametrize(
    ("task", "cli_args", "expected_stdout_tail"),
    [
        pytest.param(
            "booleans-cmd",
            (),
            """case=True
${non}= ${non:+plus}= ${non:-minus}=minus
${fal}= ${fal:+plus}= ${fal:-minus}=minus
${tru}=True ${tru:+plus}=plus ${tru:-minus}=True
${txt}=True ${txt:+plus}=plus ${txt:-minus}=True
""",
            id="cmd_defaults_match_True_arm",
        ),
        pytest.param(
            "booleans-cmd",
            ("--non", "--tru", "--fal", "--txt"),
            "{'non': True, 'tru': False, 'fal': True, 'txt': False}\n",
            id="cmd_toggled_falls_through_to_default_expr_arm",
        ),
        pytest.param(
            "booleans-expr",
            (),
            "{'case': True, 'non': False, 'tru': True, 'fal': False, 'txt': True}\n",
            id="expr_defaults_match_True_arm",
        ),
        pytest.param(
            "booleans-expr",
            ("--non", "--tru", "--fal", "--txt"),
            """${non}=True ${non:+plus}=plus ${non:-minus}=True
${fal}=True ${fal:+plus}=plus ${fal:-minus}=True
${tru}= ${tru:+plus}= ${tru:-minus}=minus
${txt}= ${txt:+plus}= ${txt:-minus}=minus
""",
            id="expr_toggled_falls_through_to_default_cmd_arm",
        ),
    ],
)
def test_switch_boolean_flag(
    run_poe, task: str, cli_args: tuple[str, ...], expected_stdout_tail: str
) -> None:
    """
    Switch task control: the control task's resolved value selects which
    branch runs. For booleans-cmd the control is a cmd echoing ${txt:-minus}
    (matches the "True" arm when txt's truthy default is preserved, else
    falls through). For booleans-expr the control evaluates the tru var
    (same pattern via the True/False bool stringified to "True"/"False").
    Each case asserts the tail of stdout from the selected branch.
    """
    result = run_poe(task, *cli_args, project="switch")
    assert result.stdout.endswith(expected_stdout_tail)


def test_switch_task_forwards_extra_args_via_poe_extra_args(run_poe):
    """Switch task forwards free args to selected branch via POE_EXTRA_ARGS"""
    result = run_poe("echo-extra-branch", "foo", "bar", project="switch")
    assert result.capture == (
        "Poe <= poe_test_echo match\nPoe => poe_test_echo matched: foo bar\n"
    )
    assert result.stdout == "matched: foo bar\n"
    assert result.stderr == ""


def test_switch_task_forwards_extra_args_with_trailing_args(run_poe):
    """$POE_EXTRA_ARGS in a switch branch can have args both before and after"""
    result = run_poe("echo-extra-branch-trailing", "foo", "bar", project="switch")
    assert result.capture == (
        "Poe <= poe_test_echo match\nPoe => poe_test_echo before: foo bar :after\n"
    )
    assert result.stdout == "before: foo bar :after\n"
    assert result.stderr == ""


def test_switch_case_may_not_declare_uses_env(temp_pyproject, run_poe):
    """A switch case may not redeclare uses_env, like uses and deps"""
    project_path = temp_pyproject("""
        [tool.poe.tasks._producer]
        cmd = "poe_test_echo_lines X=1"

        [tool.poe.tasks.sw]
        control.cmd = "poe_test_echo a"

        [[tool.poe.tasks.sw.switch]]
        case = "a"
        cmd = "poe_test_echo hi"
        uses_env = "_producer"
        """)
    result = run_poe("sw", cwd=project_path)
    assert "Error: Invalid task 'sw'" in result.capture
    assert "Case 'a' includes incompatible option 'uses_env'" in result.capture
    assert result.stdout == ""


@pytest.mark.parametrize(
    ("cli_args", "expected"),
    [((), "loud=\n"), (("--loud",), "loud=True\n")],
)
def test_switch_case_boolean_arg_with_self_referencing_default(
    temp_pyproject, run_poe, cli_args, expected
):
    """
    Case tasks resolve the switch's args against the env as the switch found it, so
    a default referencing the arg's own variable can't see the switch's value for it
    """
    project_path = temp_pyproject("""
        [tool.poe.tasks.sw]
        control.expr = "'x'"
        switch = [{ case = "x", cmd = "poe_test_echo loud=${loud}" }]
        args = [{ name = "loud", type = "boolean", default = "${loud}" }]
        """)
    result = run_poe("sw", *cli_args, cwd=project_path)
    assert result.code == 0, result.capture
    assert result.stdout == expected


@pytest.mark.parametrize(
    ("cli_args", "expected"),
    [((), "loud=no\n"), (("--loud",), "loud=yes\n")],
)
def test_switch_case_boolean_arg_with_custom_strings(
    temp_pyproject, run_poe, cli_args, expected
):
    project_path = temp_pyproject("""
        [tool.poe.tasks.sw]
        control.expr = "'x'"
        switch = [{ case = "x", cmd = "poe_test_echo loud=${loud}" }]

        [[tool.poe.tasks.sw.args]]
        name = "loud"
        type = "boolean"
        default = "${loud}"
        true_string = "yes"
        false_string = "no"
        """)
    result = run_poe("sw", *cli_args, cwd=project_path)
    assert result.code == 0, result.capture
    assert result.stdout == expected


def test_switch_case_arg_defaults_match_the_switch(temp_pyproject, run_poe):
    """
    A default referencing another arg of the same task can't see that arg's value,
    and a switch case resolves it the same way as the switch itself
    """
    project_path = temp_pyproject("""
        [tool.poe.tasks.sw]
        control.expr = "f'{region}/{bucket}'"
        switch = [{ case = "us/none-bucket", cmd = "poe_test_echo bucket=${bucket}" }]
        args = [
            { name = "region", default = "eu" },
            { name = "bucket", default = "${region:-none}-bucket" },
        ]
        """)
    result = run_poe("sw", "--region", "us", cwd=project_path)
    assert result.code == 0, result.capture
    assert result.stdout.endswith("bucket=none-bucket\n")


def test_switch_case_module_script_receives_args(temp_pyproject, run_poe):
    project_path = temp_pyproject("""
        [tool.poe.tasks.sw]
        control.expr = "'x'"
        switch = [{ case = "x", script = "probe" }]
        args = [
            { name = "size", type = "integer", default = 1 },
            { name = "loud", type = "boolean" },
        ]
        """)
    (project_path / "probe.py").write_text("import sys\nprint(sys.argv[1:])\n")
    result = run_poe("sw", "--size", "3", "--loud", cwd=project_path)
    assert result.code == 0, result.capture
    assert result.stdout.endswith("['--size', '3', '--loud']\n")


@pytest.mark.parametrize(
    ("case_task", "expected_error"),
    [
        (
            'cmd = "poe_test_echo *.nomatch"\nempty_glob = "fail"',
            "Error: Glob pattern '*.nomatch' did not match any files",
        ),
        ("expr = \"f'{1} is even')\"", "Error: Invalid expr content: f'{1} is even')"),
    ],
    ids=["execution_error", "invalid_expr"],
)
def test_switch_case_error_propagates(
    temp_pyproject, run_poe, case_task, expected_error
):
    """
    An error raised while running the selected case task fails the switch with the
    case's error message
    """
    project_path = temp_pyproject(f"""
        [tool.poe.tasks.sw]
        control.expr = "'a'"

        [[tool.poe.tasks.sw.switch]]
        case = "a"
        {case_task}
        """)
    result = run_poe("sw", cwd=project_path)
    assert result.code == 1, result.capture
    assert expected_error in result.capture


@pytest.mark.parametrize(
    ("case_def", "expected_error"),
    [
        pytest.param(
            """expr = "'only ' + _nope" """,
            "Error: Invalid variable reference in expr: _nope",
            id="expr",
        ),
        pytest.param(
            """sequence = [
                { cmd = "poe_test_echo first" },
                { expr = "'second ' + _nope" },
                { cmd = "poe_test_echo third" },
            ]""",
            "Error: Invalid variable reference in expr: _nope",
            id="sequence",
        ),
        pytest.param(
            """control.expr = "'nothing'"
            switch = [{ case = "something", cmd = "poe_test_echo third" }]""",
            "Error: Control value 'nothing' did not match any cases in switch task "
            "'sw[a]'.",
            id="nested_switch",
        ),
    ],
)
def test_switch_case_error_is_not_swallowed(
    temp_pyproject, run_poe, case_def, expected_error
):
    """
    An error raised by the selected case task before it spawns a process must fail
    the switch task, just like it would for the same task outside of a switch
    """
    project_path = temp_pyproject(f"""
        [tool.poe.tasks.sw]
        control.expr = "_p"
        args = [{{ name = "_p", options = ["--p"], default = "a" }}]

        [[tool.poe.tasks.sw.switch]]
        case = "a"
        {case_def}
        """)
    result = run_poe("sw", cwd=project_path)
    assert result.code == 1, result.capture
    assert expected_error in result.capture
    assert "third" not in result.stdout


@pytest.mark.parametrize(
    ("case_def", "expected_code", "expected_error"),
    [
        pytest.param("""cmd = "poe_test_fail 0 3" """, 3, None, id="cmd"),
        pytest.param(
            """sequence = [
                { cmd = "poe_test_fail 0 3" },
                { cmd = "poe_test_echo third" },
            ]""",
            3,
            "Error: Sequence aborted after failed subtask 'sw[a][0]'",
            id="sequence",
        ),
    ],
)
def test_switch_case_exit_code_matches_the_same_task_outside_a_switch(
    temp_pyproject, run_poe, case_def, expected_code, expected_error
):
    """
    A failing case fails the switch with the exit code of the process that failed,
    and with the same error as that task reports outside of a switch
    """
    project_path = temp_pyproject(f"""
        [tool.poe.tasks.sw]
        control.expr = "'a'"

        [[tool.poe.tasks.sw.switch]]
        case = "a"
        {case_def}
        """)
    result = run_poe("sw", cwd=project_path)
    assert result.code == expected_code, result.capture
    if expected_error:
        assert expected_error in result.capture
    else:
        assert "Error" not in result.capture
    assert "third" not in result.stdout


def test_switch_case_error_can_be_ignored_by_parent_sequence(temp_pyproject, run_poe):
    """
    An execution error from a switch case is handled by ignore_fail on an enclosing
    sequence like any other subtask failure: it is reported and the sequence continues
    """
    project_path = temp_pyproject("""
        [tool.poe.tasks.sw]
        control.expr = "'a'"

        [[tool.poe.tasks.sw.switch]]
        case = "a"
        cmd = "poe_test_echo *.nomatch"
        empty_glob = "fail"

        [tool.poe.tasks.seq]
        sequence = ["sw", { cmd = "poe_test_echo after" }]
        ignore_fail = true
        """)
    result = run_poe("seq", cwd=project_path)
    assert result.code == 0, result.capture
    assert "Warning: Glob pattern '*.nomatch' did not match any files" in result.capture
    assert result.stdout == "after\n"


@pytest.mark.parametrize(
    ("switch_value", "expected_error"),
    [
        ("5", "Content for SwitchTask must be a list"),
        (
            '["poe_test_echo one"]',
            "Item #0 in switch task should be a value of type: dict",
        ),
        ("[[1]]", "Item #0 in switch task should be a value of type: dict"),
    ],
)
@pytest.mark.parametrize("cli_args", [("sw",), ()])
def test_switch_with_invalid_content(
    temp_pyproject, run_poe, switch_value, expected_error, cli_args
):
    """
    Invalid switch content is reported as a config error rather than crashing
    """
    project_path = temp_pyproject(f"""
        [tool.poe.tasks.sw]
        control = "poe_test_echo one"
        switch = {switch_value}
        """)
    result = run_poe(*cli_args, cwd=project_path)
    assert result.code == 1
    assert f"Error: Invalid task 'sw'\n     | {expected_error}\n" in result.capture
    assert result.stdout == ""


def test_switch_case_without_task_type(temp_pyproject, run_poe):
    """
    A switch case with no task type is reported as a config error
    """
    project_path = temp_pyproject("""
        [tool.poe.tasks.sw]
        control = "poe_test_echo one"
        switch = [{ case = "one", help = "no task here" }]
        """)
    result = run_poe("sw", cwd=project_path)
    assert result.code == 1
    assert (
        "Error: Invalid task 'sw[one]'\n"
        "     | Task definition must be a string, a list, or a table including "
        "exactly one task key\n"
    ) in result.capture
    assert result.stdout == ""


@pytest.mark.parametrize(
    "executor",
    ['"simple"', '{ type = "simple" }', "{}"],
    ids=["string", "table", "empty_table"],
)
def test_switch_rejects_executor(temp_pyproject, run_poe, executor):
    """
    A switch task doesn't run in an executor, so it may not set one
    """
    project_path = temp_pyproject(f"""
        [tool.poe.tasks.sw]
        control = "poe_test_echo a"
        switch = [{{ case = "a", cmd = "poe_test_echo hi" }}]
        executor = {executor}
        """)
    result = run_poe("sw", cwd=project_path)
    assert result.code == 1
    assert (
        "Error: Invalid task 'sw'\n"
        "     | Option 'executor' is not supported by this task type\n"
    ) in result.capture
    assert result.stdout == ""


def test_switch_rejects_executor_on_inline_composite_case(temp_pyproject, run_poe):
    """
    A composite case task defined inline within a switch may not set an executor
    """
    project_path = temp_pyproject("""
        [tool.poe.tasks.sw]
        control = "poe_test_echo a"
        [[tool.poe.tasks.sw.switch]]
        case = "a"
        sequence = [{ cmd = "poe_test_echo hi" }]
        executor = "simple"
        """)
    result = run_poe("sw", cwd=project_path)
    assert result.code == 1
    assert (
        "Error: Invalid task 'sw[a]'\n"
        "     | Option 'executor' is not supported by this task type\n"
    ) in result.capture
    assert result.stdout == ""


@pytest.mark.parametrize(
    "case",
    [
        pytest.param('sequence = [{ cmd = "poe_test_echo hi" }]', id="sequence"),
        pytest.param('parallel = [{ cmd = "poe_test_echo hi" }]', id="parallel"),
        pytest.param('ref = "seq"', id="ref_to_sequence"),
        pytest.param(
            'control = "poe_test_echo x", switch = [{ ref = "seq" }]',
            id="nested_switch",
        ),
    ],
)
def test_switch_error_on_uncapturable_case_with_capture_stdout(
    temp_pyproject, run_poe, case
):
    """
    capture_stdout is reported as a config error if any case can't be captured,
    even one that wouldn't be selected
    """
    project_path = temp_pyproject(f"""
        [tool.poe.tasks]
        seq = [{{ cmd = "poe_test_echo hi" }}]

        [tool.poe.tasks.sw]
        capture_stdout = "out.txt"
        control = "poe_test_echo one"
        switch = [
          {{ case = "one", cmd = "poe_test_echo matched" }},
          {{ case = "two", {case} }},
        ]
        """)
    result = run_poe("sw", cwd=project_path)
    assert result.code == 1
    assert (
        "Error: Invalid task 'sw'\n"
        "     | Option 'capture_stdout' cannot be set on a switch task with a case "
        "that runs a sequence or parallel task: 'sw[two]'\n"
    ) in result.capture
    assert result.stdout == ""
    assert not (project_path / "out.txt").exists()


@pytest.mark.parametrize(
    ("case", "expected_output"),
    [("seq", "from sequence\n"), ("par", "from parallel\n")],
)
def test_switch_empty_capture_stdout_allows_uncapturable_cases(
    run_poe, case, expected_output
):
    """
    An empty capture_stdout disables capture, so doesn't restrict the cases
    """
    result = run_poe("capture_disabled", project="switch", env={"CASE": case})
    assert result.code == 0
    assert result.stdout == expected_output


def test_switch_with_sequence_case_and_capture_stdout_on_other_case(
    temp_pyproject, run_poe
):
    """
    capture_stdout can still be set on an individual case
    """
    project_path = temp_pyproject("""
        [tool.poe.tasks.sw]
        control = "poe_test_echo one"
        switch = [
          { case = "one", cmd = "poe_test_echo matched", capture_stdout = "out.txt" },
          { case = "two", sequence = [{ cmd = "poe_test_echo hi" }] },
        ]
        """)
    result = run_poe("sw", cwd=project_path)
    assert result.code == 0
    assert result.stdout == ""
    assert (project_path / "out.txt").read_text() == "matched\n"


@pytest.mark.parametrize("capture_stdout", ["out.txt", ""], ids=["path", "empty"])
def test_switch_control_task_may_not_set_capture_stdout(
    temp_pyproject, run_poe, capture_stdout
):
    project_path = temp_pyproject(f"""
        [tool.poe.tasks.sw]
        control = {{ cmd = "poe_test_echo one", capture_stdout = "{capture_stdout}" }}
        switch = [{{ case = "one", cmd = "poe_test_echo matched" }}]
        """)
    result = run_poe("sw", cwd=project_path)
    assert result.code == 1
    assert (
        "Error: Invalid task 'sw'\n"
        "     | Option 'capture_stdout' cannot be set on the control task of a switch "
        "task, since its output selects the case to run\n"
    ) in result.capture
    assert result.stdout == ""


@pytest.mark.parametrize(
    ("option", "option_toml", "switch_toml"),
    [
        ("args", 'args = ["x"]', ""),
        ("args", 'args = ["x"]', 'args = ["y"]'),
        ("deps", 'deps = ["_dep"]', ""),
        ("uses", 'uses = { X = "_dep" }', ""),
        ("uses_env", 'uses_env = "_dep"', ""),
    ],
    ids=["args", "args-with-switch-args", "deps", "uses", "uses_env"],
)
def test_switch_control_task_may_not_declare_args_or_dependencies(
    temp_pyproject, run_poe, option, option_toml, switch_toml
):
    """
    The control task can't declare args, deps, uses or uses_env, since they would be
    ignored or crash, even when the switch declares args that replace the control's
    """
    project_path = temp_pyproject(f"""
        [tool.poe.tasks._dep]
        cmd = "poe_test_echo_lines X=1"

        [tool.poe.tasks.sw]
        {switch_toml}
        control = {{ cmd = "poe_test_echo a", {option_toml} }}
        switch = [{{ case = "a", cmd = "poe_test_echo A" }}]
        """)
    result = run_poe("sw", cwd=project_path)
    assert result.code == 1
    assert (
        "Error: Invalid task 'sw'\n"
        f"     | Control task includes incompatible option {option!r}\n"
    ) in result.capture
    assert result.stdout == ""


@pytest.mark.parametrize(
    "control_toml",
    [
        '"poe_test_echo ${arg}-${VAL}-${E}"',
        '{ cmd = "poe_test_echo ${arg}-${VAL}-${E}" }',
    ],
    ids=["string", "dict"],
)
def test_switch_task_args_and_dependencies_reach_control_task(
    temp_pyproject, run_poe, control_toml
):
    """
    The switch's own args, deps, uses and uses_env are available to its control task
    """
    project_path = temp_pyproject(f"""
        [tool.poe.tasks._dep]
        cmd = "poe_test_echo dep"

        [tool.poe.tasks._val]
        cmd = "poe_test_echo v"

        [tool.poe.tasks._env]
        cmd = "poe_test_echo_lines E=e"

        [tool.poe.tasks.sw]
        args = ["arg"]
        deps = ["_dep"]
        uses = {{ VAL = "_val" }}
        uses_env = "_env"
        control = {control_toml}
        switch = [
          {{ case = "a-v-e", cmd = "poe_test_echo matched" }},
          {{ cmd = "poe_test_echo unmatched" }},
        ]
        """)
    result = run_poe("sw", "--arg=a", cwd=project_path)
    assert result.code == 0, result.capture
    assert result.stdout == "dep\nmatched\n"


def test_switch_rejects_empty_case_array(temp_pyproject, run_poe):
    """
    An empty case array could never match, so it's rejected
    """
    project_path = temp_pyproject("""
        [tool.poe.tasks.sw]
        control.expr = "'a'"
        switch = [{ case = [], cmd = "poe_test_echo A" }]
        """)
    result = run_poe("sw", cwd=project_path)
    assert result.code == 1
    assert (
        "Error: Invalid task 'sw'\n"
        "     | Invalid case [], expected a value or a non-empty array\n"
    ) in result.capture
    assert result.stdout == ""


@pytest.mark.parametrize(
    ("control", "case_toml"),
    [
        ("1.5", "1.5"),
        ("1.5", "[1, 1.5]"),
        ("True", "true"),
        ("2", "[1, 2]"),
        ("'1979-05-27'", "1979-05-27"),
        ("'07:32:00'", "[07:32:00]"),
        ("'1979-05-27 07:32:00'", "1979-05-27T07:32:00"),
        ("[1, 2]", "[[1, 2]]"),
        ("{'a': 1}", "{ a = 1 }"),
        ("[]", "[[]]"),
    ],
    ids=[
        "float",
        "float-in-array",
        "bool",
        "int-in-array",
        "date",
        "time",
        "datetime",
        "nested-array",
        "table",
        "nested-empty-array",
    ],
)
def test_switch_case_values_match_as_strings(
    temp_pyproject, run_poe, control, case_toml
):
    """
    Case values match the control task's output after conversion with str(),
    including values the schema doesn't accept, such as dates and tables
    """
    project_path = temp_pyproject(f"""
        [tool.poe.tasks.sw]
        control.expr = "{control}"
        switch = [{{ case = {case_toml}, cmd = "poe_test_echo HIT" }}]
        """)
    result = run_poe("sw", cwd=project_path)
    assert result.code == 0, result.capture
    assert result.stdout == "HIT\n"


@pytest.mark.parametrize(
    ("switch_toml", "control_toml", "expected_capture"),
    [
        ("", ", verbosity = -1", "Poe => poe_test_echo A\n"),
        ("verbosity = -1", ", verbosity = 0", "Poe <= poe_test_echo a\n"),
        ("verbosity = -1", "", ""),
    ],
    ids=["control-quiet", "control-overrides-switch", "control-inherits-switch"],
)
def test_switch_control_task_verbosity(
    temp_pyproject, run_poe, switch_toml, control_toml, expected_capture
):
    """
    The control task's own verbosity option applies to it, and otherwise it inherits
    the switch's verbosity
    """
    project_path = temp_pyproject(f"""
        [tool.poe.tasks.sw]
        {switch_toml}
        control = {{ cmd = "poe_test_echo a"{control_toml} }}
        switch = [{{ case = "a", cmd = "poe_test_echo A" }}]
        """)
    result = run_poe("sw", cwd=project_path)
    assert result.code == 0, result.capture
    assert result.capture == expected_capture
    assert result.stdout == "A\n"


@pytest.mark.parametrize(
    ("task", "expected"),
    [("consumer", "X=.\n"), ("env_consumer", "A=.\n")],
    ids=["uses", "uses_env"],
)
def test_switch_default_pass_without_match_has_empty_output(
    temp_pyproject, run_poe, task, expected
):
    """
    A switch with default = "pass" that matches no case has empty output when used
    via uses or uses_env
    """
    project_path = temp_pyproject("""
        [tool.poe.tasks._sw]
        control.expr = "'zzz'"
        default = "pass"
        switch = [{ case = "a", cmd = "poe_test_echo A=1" }]

        [tool.poe.tasks.consumer]
        cmd = "poe_test_echo X=${X}."
        uses = { X = "_sw" }

        [tool.poe.tasks.env_consumer]
        cmd = "poe_test_echo A=${A}."
        uses_env = "_sw"
        """)
    result = run_poe(task, cwd=project_path)
    assert result.code == 0, result.capture
    assert result.stdout == expected


def test_parallel_switch_controls_do_not_collide(temp_pyproject, run_poe):
    """
    Concurrent runs of the same switch task each read their own control task output
    instead of overwriting one another in a shared cache
    """
    project_path = temp_pyproject("""
        [tool.poe.tasks.pick]
        control.script = "poe_ctl:next_case"
        switch = [
            { case = "1", cmd = "poe_test_echo case-1" },
            { case = "2", cmd = "poe_test_echo case-2" },
            { case = "3", cmd = "poe_test_echo case-3" },
            { case = "4", cmd = "poe_test_echo case-4" },
        ]

        [tool.poe.tasks.all4]
        parallel = ["pick", "pick", "pick", "pick"]
        """)
    (project_path / "poe_ctl.py").write_text(
        "import pathlib, time\n"
        "def next_case():\n"
        "    counter_file = pathlib.Path('counter.txt')\n"
        "    lock_file = pathlib.Path('counter.lock')\n"
        "    while True:\n"
        "        try:\n"
        "            with lock_file.open('x'):\n"
        "                break\n"
        "        except FileExistsError:\n"
        "            time.sleep(0.01)\n"
        "    try:\n"
        "        raw = counter_file.read_text() if counter_file.exists() else '0'\n"
        "        count = int(raw) + 1\n"
        "        counter_file.write_text(str(count))\n"
        "    finally:\n"
        "        lock_file.unlink(missing_ok=True)\n"
        "    time.sleep(0.2)\n"
        "    print(count)\n",
        encoding="utf-8",
    )
    result = run_poe("all4", cwd=project_path)
    assert result.code == 0, result.capture
    cases = sorted(
        line.rsplit("|", 1)[-1].strip()
        for line in result.stdout.splitlines()
        if "case-" in line
    )
    assert cases == ["case-1", "case-2", "case-3", "case-4"]
