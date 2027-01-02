import uuid

import pytest


def test_ref_task(run_poe, projects, esc_prefix, is_windows):
    # This should be exactly the same as calling the echo task directly
    result = run_poe(
        "also_echo", "foo", "!", env={"POETRY_VIRTUALENVS_CREATE": "false"}
    )
    if is_windows:
        assert result.capture == (  # windows paths need quotes
            "Poe => poe_test_echo "
            f"'POE_ROOT:{projects['example']}' Password1, task_args: foo '!'\n"
        )
    else:
        assert result.capture == (
            "Poe => poe_test_echo "
            f"POE_ROOT:{projects['example']} Password1, task_args: foo '!'\n"
        )
    assert (
        result.stdout == f"POE_ROOT:{projects['example']} Password1, task_args: foo !\n"
    )
    assert result.stderr == ""


def test_ref_passes_named_args_in_definition(run_poe):
    result = run_poe("greet-dave", project="refs")
    assert result.capture == "Poe => poe_test_echo hi dave\n"
    assert result.stdout == "hi dave\n"
    assert result.stderr == ""


def test_ref_interpolates_private_var_in_definition(run_poe):
    result = run_poe("greet-secret", project="refs")
    assert result.capture == "Poe => poe_test_echo hi secret\n"
    assert result.stdout == "hi secret\n"
    assert result.stderr == ""


def test_ref_passes_extra_args_in_definition(run_poe):
    result = run_poe("greet-funny", project="refs")
    assert result.capture == "Poe => poe_test_echo hi 'lol!'\n"
    assert result.stdout == "hi lol!\n"
    assert result.stderr == ""


def test_ref_parses_named_args(run_poe):
    result = run_poe(
        "apologize", "--name=Davey", "--explain=Ah cannae dae that", project="refs"
    )
    assert (
        result.capture == """Poe => echo 'I'"'"'m sorry Davey, Ah cannae dae that'\n"""
    )
    assert result.stdout == "I'm sorry Davey, Ah cannae dae that\n"
    assert result.stderr == ""


def test_ref_forwards_arguments_if_none_defined(run_poe):
    result = run_poe(
        "say-sorry",
        "--name=Davey",
        "--explain=Ah cannae dae that",
        "--",
        ",",
        "anything",
        "else?",
        project="refs",
    )
    assert result.capture == (
        """Poe => echo 'I'"'"'m sorry Davey, Ah cannae dae that'"""
        """ , anything 'else?'\n"""
    )
    assert result.stdout == "I'm sorry Davey, Ah cannae dae that , anything else?\n"
    assert result.stderr == ""


def test_ref_forwards_arguments(run_poe):
    result = run_poe(
        "sorry-dave",
        "I",
        "cant",
        "do",
        "that",
        "--",
        "--",
        ",",
        "anything",
        "else?",
        project="refs",
    )
    assert (
        result.capture
        == """Poe => echo 'I'"'"'m sorry Dave, I cant do that' , anything 'else?'\n"""
    )
    assert result.stdout == "I'm sorry Dave, I cant do that , anything else?\n"
    assert result.stderr == ""

    # Pass extra args including -- if no args defined
    result = run_poe("greet-funny", "OK", project="refs")
    assert result.capture == "Poe => poe_test_echo hi 'lol!' OK\n"
    assert result.stdout == "hi lol! OK\n"
    assert result.stderr == ""


def test_ref_passes_capture_stdout(run_poe):
    arg = uuid.uuid4().hex
    result = run_poe("greet-ref-file", f"--subject={arg}", project="refs")
    assert result.capture == f"Poe <= poe_test_echo hi {arg}\n"
    assert result.stdout == ""
    assert result.stderr == ""
    assert (result.path / "greet-ref.txt").read_text() == f"hi {arg}\n"


def test_ref_passes_task_which_has_capture_stdout(run_poe):
    arg = uuid.uuid4().hex
    result = run_poe("greet-ref-subject-file", f"--subject={arg}", project="refs")
    assert result.capture == f"Poe <= poe_test_echo hi {arg}\n"
    assert result.stdout == ""
    assert result.stderr == ""
    assert (result.path / "greet.txt").read_text() == f"hi {arg}\n"


def test_ref_bool_inheriting_flag(run_poe):
    """Ref task passes boolean args to referenced task via env inheritance"""
    result = run_poe("bool_ref_inheriting", "--flag", project="refs")
    assert result.stdout == "{'flag': True, 'val': True}\n"


def test_ref_bool_inheriting_defaults(run_poe):
    """Referenced task inherits typed False from ref's boolean args"""
    result = run_poe("bool_ref_inheriting", project="refs")
    assert result.stdout == "{'flag': False, 'val': True}\n"


def test_ref_bool_inheriting_negate(run_poe):
    """Negate a true-default boolean arg, verify False inherits through ref"""
    result = run_poe("bool_ref_inheriting", "--val", project="refs")
    assert result.stdout == "{'flag': False, 'val': False}\n"


def test_ref_child_arg_defaults_shadow_inherited_bool_args(run_poe):
    """Referenced task defaults override inherited values for matching arg names"""
    result = run_poe("bool_ref_forwarding", "--flag", project="refs")
    assert result.stdout.strip() == "unset:True:parent-marker"


def test_ref_child_defaults_override_inherited_negated_bool_arg(run_poe):
    """Child default wins when inherited value came from parent"""
    result = run_poe("bool_ref_forwarding", "--val", project="refs")
    assert result.stdout.strip() == "unset:True:parent-marker"


def test_ref_definition_args_override_inherited_and_child_defaults(run_poe):
    """Args in the ref definition become child invocation args and win per name"""
    result = run_poe("bool_ref_override", "--flag", project="refs")
    assert result.stdout.strip() == "unset:unset:parent-marker"


def test_ref_child_arg_defaults_shadow_inherited_string_args(run_poe):
    """The same shadowing rule applies to non-boolean args"""
    result = run_poe(
        "word_ref_shadow",
        "--subject=parent-subject",
        "--tone=parent-tone",
        "--marker=parent-marker",
        project="refs",
    )
    assert result.stdout.strip() == "child-subject:child-tone:parent-marker"


def test_ref_definition_args_override_inherited_string_args(run_poe):
    """Explicit args in the ref definition have higher precedence than inherited args"""
    result = run_poe(
        "word_ref_override",
        "--subject=parent-subject",
        "--tone=parent-tone",
        "--marker=parent-marker",
        project="refs",
    )
    assert result.stdout.strip() == "child-subject:ref-tone:parent-marker"


def test_ref_child_multiple_arg_shadows_inherited_list(run_poe):
    """A child multiple arg shadows an inherited list, while other args still inherit"""
    result = run_poe(
        "multi_ref_shadow",
        "--items",
        "parent-a",
        "parent-b",
        "--label=parent-label",
        project="refs",
    )
    assert result.stdout == "{'items': [], 'label': 'parent-label'}\n"


def test_ref_definition_multiple_arg_overrides_inherited_list(run_poe):
    """Explicit list values in the ref definition override inherited multiple args"""
    result = run_poe(
        "multi_ref_override",
        "--items",
        "parent-a",
        "parent-b",
        "--label=parent-label",
        project="refs",
    )
    assert result.stdout == "{'items': ['ref-a', 'ref-b'], 'label': 'parent-label'}\n"


def test_ref_definition_empty_multiple_arg_overrides_inherited_list(run_poe):
    """Empty multiple arg in ref definition overrides inherited list"""
    result = run_poe(
        "multi_ref_empty_override",
        "--items",
        "parent-a",
        "parent-b",
        "--label=parent-label",
        project="refs",
    )
    assert result.stdout == "{'items': [], 'label': 'parent-label'}\n"


def test_ref_bool_sequence_multilevel_flag(run_poe):
    """Sequence -> ref -> expr: boolean args survive two levels of inheritance"""
    result = run_poe("bool_sequence_ref", "--flag", project="refs")
    # cmd subtask sees True via env var, expr subtask sees True via typed arg
    assert "True:True" in result.stdout
    assert "{'flag': True, 'val': True}" in result.stdout


def test_ref_bool_sequence_multilevel_defaults(run_poe):
    """Sequence -> ref -> expr: False survives two levels of clone()"""
    result = run_poe("bool_sequence_ref", project="refs")
    assert "unset:True" in result.stdout
    assert "{'flag': False, 'val': True}" in result.stdout


def test_ref_bool_sequence_multilevel_negate(run_poe):
    """Sequence -> ref -> expr: negated True->False survives two levels"""
    result = run_poe("bool_sequence_ref", "--val", project="refs")
    assert "unset:unset" in result.stdout
    assert "{'flag': False, 'val': False}" in result.stdout


def test_ref_error_on_sequence_with_capture_stdout(run_poe):
    result = run_poe("capture-sequence", project="refs_error")
    assert "Error: Invalid task 'capture-sequence'" in result.capture
    assert (
        "Option 'capture_stdout' cannot be set on a ref task referencing 'sequence' "
        "task: 'do-sequence'"
    ) in result.capture

    assert result.stdout == ""
    assert result.stderr == ""
    assert not (result.path / "echo.txt").exists()


# ---------------------------------------------------------------------------
# Parameter expansion operators (:- and :+) in ref definitions
# ---------------------------------------------------------------------------


def test_ref_default_value_operator(temp_pyproject, run_poe):
    project_path = temp_pyproject("""
        [tool.poe.tasks.greet]
        cmd = "poe_test_echo hi ${subject}"
        args = ["subject"]

        [tool.poe.tasks.greet-default]
        ref = "greet --subject ${NAME:-world}"
        """)
    result = run_poe("greet-default", cwd=project_path)
    assert result.code == 0
    assert result.stdout == "hi world\n"
    assert result.stderr == ""


def test_ref_default_value_overridden(temp_pyproject, run_poe):
    project_path = temp_pyproject("""
        [tool.poe.tasks.greet]
        cmd = "poe_test_echo hi ${subject}"
        args = ["subject"]

        [tool.poe.tasks.greet-default]
        ref = "greet --subject ${NAME:-world}"
        """)
    result = run_poe("greet-default", cwd=project_path, env={"NAME": "alice"})
    assert result.code == 0
    assert result.stdout == "hi alice\n"
    assert result.stderr == ""


def test_ref_with_similarly_named_var_still_appends_extra_args(run_poe):
    """$POE_EXTRA_ARGS_CUSTOM in a ref is distinct; extra args must still be appended"""
    result = run_poe(
        "ref-with-custom-var-not-extra-args", "extra1", "extra2", project="refs"
    )
    assert result.capture == "Poe => poe_test_echo hi world extra1 extra2\n"
    assert result.stdout == "hi world extra1 extra2\n"
    assert result.stderr == ""


def test_ref_alternate_value_operator(temp_pyproject, run_poe):
    project_path = temp_pyproject("""
        [tool.poe.tasks.greet]
        cmd = "poe_test_echo hi ${subject}"
        args = ["subject"]

        [tool.poe.tasks.greet-maybe]
        ref = "greet --subject ${NAME:+friend}"
        """)
    result = run_poe("greet-maybe", cwd=project_path, env={"NAME": "alice"})
    assert result.code == 0
    assert result.stdout == "hi friend\n"
    assert result.stderr == ""


def test_ref_to_task_with_deps_propagates_error(temp_pyproject, run_poe):
    """
    An error raised by the referenced task is reported when it runs as the sink of a
    task graph, as it is when it has no deps
    """
    project_path = temp_pyproject("""
        [tool.poe.tasks.ok]
        cmd = "poe_test_echo OK"

        [tool.poe.tasks.failing]
        cmd = "poe_test_echo *.nomatch"
        empty_glob = "fail"
        deps = ["ok"]

        [tool.poe.tasks.r]
        ref = "failing"

        [tool.poe.tasks.r_ignore]
        ref = "failing"
        ignore_fail = true
        """)
    result = run_poe("r", cwd=project_path)
    assert result.code == 1, result.capture
    assert result.stdout == "OK\n"
    assert "Error: Glob pattern '*.nomatch' did not match any files" in (result.capture)

    result = run_poe("r_ignore", cwd=project_path)
    assert result.code == 0, result.capture
    assert "Warning: Glob pattern '*.nomatch' did not match any files" in (
        result.capture
    )


@pytest.mark.parametrize(
    ("sink_def", "expected_code", "expected_error"),
    [
        pytest.param("""cmd = "poe_test_fail 0 3" """, 3, None, id="exit_code"),
        pytest.param(
            """expr = "'x' + _nope" """,
            1,
            "Error: Invalid variable reference in expr: _nope",
            id="invalid_expr",
        ),
    ],
)
def test_ref_to_task_with_deps_fails_like_the_task_itself(
    temp_pyproject, run_poe, sink_def, expected_code, expected_error
):
    project_path = temp_pyproject(f"""
        [tool.poe.tasks.ok]
        cmd = "poe_test_echo OK"

        [tool.poe.tasks.failing]
        {sink_def}
        deps = ["ok"]

        [tool.poe.tasks.r]
        ref = "failing"
        """)
    for task_name in ("failing", "r"):
        result = run_poe(task_name, cwd=project_path)
        assert result.code == expected_code, result.capture
        assert result.stdout == "OK\n"
        if expected_error:
            assert expected_error in result.capture


@pytest.mark.parametrize("dep_options", ["", "ignore_fail = true"])
def test_ref_to_task_with_failing_dep_fails_like_the_task_itself(
    temp_pyproject, run_poe, dep_options
):
    """
    An error that stops a dep from running is reported, and isn't ignored by its
    ignore_fail option, which only applies to exit codes
    """
    project_path = temp_pyproject(f"""
        [tool.poe.tasks.broken]
        cmd = "poe_test_echo *.nomatch"
        empty_glob = "fail"
        {dep_options}

        [tool.poe.tasks.main]
        cmd = "poe_test_echo main"
        deps = ["broken"]

        [tool.poe.tasks.r]
        ref = "main"
        """)
    for task_name in ("main", "r"):
        result = run_poe(task_name, cwd=project_path)
        assert result.code == 1, result.capture
        assert result.capture.startswith(
            "Error: Glob pattern '*.nomatch' did not match any files"
        ), task_name
        assert result.stdout == ""


def test_ignore_fail_covers_any_error_from_a_dep_of_the_target(temp_pyproject, run_poe):
    project_path = temp_pyproject("""
        [tool.poe.tasks.broken]
        cmd = "poe_test_echo broken"
        cwd = "missing"

        [tool.poe.tasks.main]
        cmd = "poe_test_echo main"
        deps = ["broken"]

        [tool.poe.tasks.after]
        cmd = "poe_test_echo after"

        [tool.poe.tasks.r]
        ref = "main"

        [tool.poe.tasks.r_ignore]
        ref = "main"
        ignore_fail = true

        [tool.poe.tasks.seq_ignore]
        sequence = ["main", "after"]
        ignore_fail = true
        """)
    for task_name, code, prefix, stdout in (
        ("r", 1, "Error", ""),
        ("r_ignore", 0, "Warning", ""),
        ("seq_ignore", 0, "Warning", "after\n"),
    ):
        result = run_poe(task_name, cwd=project_path)
        assert result.code == code, result.capture
        assert f"{prefix}: Working directory " in result.capture
        assert result.stdout == stdout


@pytest.mark.parametrize(
    ("dep", "expected_error"),
    [
        (
            "bad_default",
            "Error: Invalid default for argument 'flag' in task 'target': "
            "Cannot interpret 'maybe' as a boolean",
        ),
        ("bad_syntax", "near line 1, position "),
    ],
)
def test_error_from_a_dep_of_the_target_keeps_its_details(
    temp_pyproject, run_poe, dep, expected_error
):
    project_path = temp_pyproject(f"""
        [tool.poe.tasks.target]
        cmd = "poe_test_echo target"
        args = [{{ name = "flag", type = "boolean", default = "${{FLAG}}" }}]

        [tool.poe.tasks.bad_default]
        ref = "target"

        [tool.poe.tasks.bad_syntax]
        cmd = "poe_test_echo ${{1}}"

        [tool.poe.tasks.main]
        cmd = "poe_test_echo main"
        deps = ["{dep}"]

        [tool.poe.tasks.r]
        ref = "main"
        """)
    result = run_poe("r", cwd=project_path, env={"FLAG": "maybe"})
    assert result.code == 1
    assert expected_error in result.capture
    assert result.stdout == ""


@pytest.mark.parametrize("executor", ['"simple"', "{}"], ids=["string", "empty_table"])
def test_ref_rejects_executor(temp_pyproject, run_poe, executor):
    """
    A ref task may not set an executor, even an empty one
    """
    project_path = temp_pyproject(f"""
        [tool.poe.tasks.target]
        cmd = "poe_test_echo target"

        [tool.poe.tasks.r]
        ref = "target"
        executor = {executor}
        """)
    result = run_poe("r", cwd=project_path)
    assert result.code == 1
    assert (
        "Error: Invalid task 'r'\n"
        "     | Option 'executor' cannot be set on a ref task\n"
    ) in result.capture
    assert result.stdout == ""


@pytest.mark.parametrize(
    ("ref_content", "expected_error"),
    [
        ('""', "Ref task content must name a task to run"),
        ('"   "', "Ref task content must name a task to run"),
        (
            '"ok \'unterminated"',
            'Invalid ref content "ok \'unterminated": No closing quotation',
        ),
    ],
    ids=["empty", "whitespace", "unbalanced_quotes"],
)
def test_ref_rejects_invalid_content(
    temp_pyproject, run_poe, ref_content, expected_error
):
    project_path = temp_pyproject(f"""
        [tool.poe.tasks.ok]
        cmd = "poe_test_echo OK"

        [tool.poe.tasks.r]
        ref = {ref_content}
        """)
    result = run_poe("ok", cwd=project_path)
    assert result.code == 1
    assert "Error: Invalid task 'r'" in result.capture
    assert expected_error in result.capture


@pytest.mark.parametrize(
    "task", ["via_ref", "via_deps", "via_uses", "via_uses_env", "via_sequence"]
)
def test_unbalanced_quotes_in_expanded_invocation_is_reported(
    temp_pyproject, run_poe, task
):
    """
    An arg value that makes a task invocation unparseable is reported as an error,
    rather than raising an unhandled exception
    """
    project_path = temp_pyproject("""
        [tool.poe.tasks.show]
        cmd = "poe_test_echo shown"
        args = [{ name = "value", positional = true }]

        [tool.poe.tasks.via_ref]
        ref = "show ${x}"
        args = ["x"]

        [tool.poe.tasks.via_deps]
        cmd = "poe_test_echo main"
        deps = ["show ${x}"]
        args = ["x"]

        [tool.poe.tasks.via_uses]
        cmd = "poe_test_echo main"
        uses = { V = "show ${x}" }
        args = ["x"]

        [tool.poe.tasks.via_uses_env]
        cmd = "poe_test_echo main"
        uses_env = "show ${x}"
        args = ["x"]

        [tool.poe.tasks.via_sequence]
        sequence = ["show ${x}"]
        args = ["x"]
        """)
    result = run_poe(task, "--x", "it's", cwd=project_path)
    assert result.code == 1
    assert "Invalid task invocation" in result.capture
    assert "No closing quotation" in result.capture
    assert result.stdout == ""


@pytest.mark.parametrize(
    ("used_task", "expected_stdout"),
    [
        ("r", "got hi\n"),
        ("chain", "got hi\n"),
        ("with_deps", "dep\ngot hi\n"),
        ("sw", "got hi\n"),
        ("ignored", "got\n"),
        ("ignored_missing", "got\n"),
        ("greet_ref --who you", "got hi you\n"),
        ("sw_outer", "got hi\n"),
    ],
    ids=[
        "ref",
        "ref_chain",
        "ref_to_task_with_deps",
        "switch_ref_case",
        "ignore_fail",
        "ignored_with_no_output",
        "ref_with_args",
        "nested_switch_ref_cases",
    ],
)
def test_output_of_ref_can_be_used(temp_pyproject, run_poe, used_task, expected_stdout):
    """
    A ref's output is that of the task it references, so another task can use it,
    including via a switch case that is a ref
    """
    project_path = temp_pyproject(f"""
        [tool.poe.tasks.hi]
        cmd = "poe_test_echo hi"

        [tool.poe.tasks.r]
        ref = "hi"

        [tool.poe.tasks.chain]
        ref = "r"

        [tool.poe.tasks.hi_with_deps]
        cmd = "poe_test_echo hi"
        deps = ["dep"]

        [tool.poe.tasks.dep]
        cmd = "poe_test_echo dep"

        [tool.poe.tasks.with_deps]
        ref = "hi_with_deps"

        [tool.poe.tasks.sw]
        control.expr = "'x'"
        switch = [{{ case = "x", ref = "hi" }}]

        [tool.poe.tasks.ignored]
        ref = "fail"
        ignore_fail = true

        [tool.poe.tasks.fail]
        cmd = "poe_test_fail 1"

        [tool.poe.tasks.ignored_missing]
        ref = "missing"
        ignore_fail = true

        [tool.poe.tasks.missing]
        cmd = "no_such_executable_for_poe_tests"

        [tool.poe.tasks.greet]
        cmd = "poe_test_echo hi ${{who}}"
        args = ["who"]

        [tool.poe.tasks.greet_ref]
        ref = "greet --who ${{who}}"
        args = ["who"]

        [tool.poe.tasks.sw_outer]
        control.expr = "'x'"
        switch = [{{ case = "x", ref = "sw" }}]

        [tool.poe.tasks.consumer]
        cmd = "poe_test_echo got ${{V}}"
        uses = {{ V = "{used_task}" }}
        """)
    result = run_poe("consumer", cwd=project_path)
    assert result.code == 0, result.capture
    assert result.stdout == expected_stdout


def test_env_output_of_ref_can_be_used(temp_pyproject, run_poe):
    project_path = temp_pyproject("""
        [tool.poe.tasks.producer]
        cmd = "poe_test_echo FOO=bar"

        [tool.poe.tasks.env_ref]
        ref = "producer"

        [tool.poe.tasks.consumer]
        cmd = "poe_test_echo got ${FOO}"
        uses_env = "env_ref"
        """)
    result = run_poe("consumer", cwd=project_path)
    assert result.code == 0, result.capture
    assert result.stdout == "got bar\n"


@pytest.mark.parametrize(
    "value",
    ["pa$HOME", "${HOME}", "${1}", "two words", r"C:\work\dist", r"\\server\share"],
)
def test_quoted_value_in_ref_is_passed_on_unchanged(temp_pyproject, run_poe, value):
    """
    Variables are only expanded in the ref itself, and not in the resulting values
    """
    project_path = temp_pyproject("""
        [tool.poe.tasks.show]
        expr = "value"
        args = ["value"]

        [tool.poe.tasks.r]
        ref = "show --value='${given}'"
        args = ["given"]
        """)
    result = run_poe("r", f"--given={value}", cwd=project_path)
    assert result.code == 0, result.capture
    assert result.stdout == f"{value}\n"


def test_escaped_variable_in_ref_is_not_expanded(temp_pyproject, run_poe):
    project_path = temp_pyproject("""
        [tool.poe.tasks.show]
        expr = "value"
        args = ["value"]

        [tool.poe.tasks.r]
        ref = 'show --value=\\$HOME'
        """)
    result = run_poe("r", cwd=project_path)
    assert result.code == 0, result.capture
    assert result.stdout == "$HOME\n"


def test_poe_extra_args_in_ref_are_passed_on_unchanged(temp_pyproject, run_poe):
    project_path = temp_pyproject("""
        [tool.poe.tasks.show]
        expr = "values"
        args = [{ name = "values", positional = true, multiple = true }]

        [tool.poe.tasks.r]
        ref = "show $POE_EXTRA_ARGS"
        """)
    result = run_poe("r", "$HOME", "it's", "two words", cwd=project_path)
    assert result.code == 0, result.capture
    assert result.stdout == """['$HOME', "it's", 'two words']\n"""


def test_ref_reports_malformed_parameter_expansion(temp_pyproject, run_poe):
    project_path = temp_pyproject("""
        [tool.poe.tasks.target]
        cmd = "poe_test_echo target"

        [tool.poe.tasks.r]
        ref = "target '${1}'"
        """)
    result = run_poe("r", cwd=project_path)
    assert result.code == 1
    assert "Error: Couldn't parse content of task 'r'\n" in result.capture
    assert "Bad substitution" in result.capture
    assert result.stdout == ""


def test_ref_with_ignore_fail_does_not_reuse_stale_output(temp_pyproject, run_poe):
    """
    When a ref's target fails in its dependency graph on a later run and ignore_fail
    swallows the error, the ref produces empty output rather than reusing the earlier
    run's captured output
    """
    project_path = temp_pyproject("""
        [tool.poe.tasks.all]
        sequence = ["consumer", "cleanup", "consumer"]

        [tool.poe.tasks.cleanup]
        script = "shutil:rmtree('work')"

        [tool.poe.tasks.consumer]
        cmd = "poe_test_echo got:${VALUE}"
        uses = { VALUE = "r" }

        [tool.poe.tasks.r]
        ref = "target"
        ignore_fail = true

        [tool.poe.tasks.target]
        cmd = "poe_test_echo fresh"
        deps = ["dep"]

        [tool.poe.tasks.dep]
        cmd = "poe_test_echo ok"
        cwd = "work"
        """)
    (project_path / "work").mkdir()
    result = run_poe("all", cwd=project_path)
    assert result.code == 0, result.capture
    assert result.stdout == "ok\ngot:fresh\ngot:\n"
