import pytest


def test_sequence_task(run_poe, esc_prefix):
    result = run_poe("composite_task", project="sequences")
    assert result.capture == (
        "Poe => poe_test_echo Hello\n"
        "Poe => poe_test_echo 'World!'\n"
        "Poe => poe_test_echo ':)!'\n"
    )
    assert result.stdout == "Hello\nWorld!\n:)!\n"
    assert result.stderr == ""


@pytest.mark.flaky(reruns=3, reruns_delay=1)
def test_list_inside_sequence_is_parallel(run_poe_subproc, esc_prefix, delay_factor):
    base = 50 * delay_factor
    d0, d1, d2 = 0, base, 2 * base
    result = run_poe_subproc(
        "sequential_parallel",
        str(d0),
        str(d1),
        str(d2),
        project="sequences",
        env={"NO_COLOR": "1"},
    )
    assert result.capture == (
        "Poe => poe_test_echo First\n"
        f"Poe => poe_test_delayed_echo {d1} second {d1}\n"
        f"Poe => poe_test_delayed_echo {d0} second {d0}\n"
        f"Poe => poe_test_delayed_echo {d2} second {d2}\n"
        f"Poe => poe_test_delayed_echo {d1} third {d1}\n"
        f"Poe => poe_test_delayed_echo {d0} third {d0}\n"
        f"Poe => poe_test_delayed_echo {d2} third {d2}\n"
        "Poe => poe_test_echo Last\n"
    )
    assert result.stdout == (
        "First\n"
        f"sequential_para… | second {d0}\n"
        f"sequential_para… | second {d1}\n"
        f"sequential_para… | second {d2}\n"
        f"sequential_para… | third {d0}\n"
        f"sequential_para… | third {d1}\n"
        f"sequential_para… | third {d2}\n"
        "Last\n"
    )
    assert result.stderr == ""


def test_a_script_sequence_task_with_args(run_poe, esc_prefix):
    # This should be exactly the same as calling the composite_task task directly
    result = run_poe("greet-multiple", "--mouse=Jerry", project="sequences")
    assert result.capture == (
        """Poe => 'my_package:main(environ.get('"'"'cat'"'"'))'\n"""
        """Poe => 'my_package:main(environ['"'"'mouse'"'"'])'\n"""
    )
    assert result.stdout == "hello Tom\nhello Jerry\n"
    assert result.stderr == ""


def test_sequence_task_with_multiple_value_arg(run_poe):
    result = run_poe("multiple-value-arg", "hey", "1", "2", "3", project="sequences")
    assert result.capture == (
        "Poe => poe_test_echo first: hey\nPoe => poe_test_echo second: '1 2 3'\n"
        "Poe => poe_test_echo Done.\n"
    )
    assert result.stdout == "first: hey\nsecond: 1 2 3\nDone.\n"
    assert result.stderr == ""


def test_subtasks_inherit_cwd_option_as_default(run_poe, is_windows):
    result = run_poe("all_cwd", project="sequences")
    assert result.capture == (
        "Poe => os.getcwd()\n"
        "Poe => os.getcwd()\n"
        "Poe => 'all_cwd[2]'\n"
        "Poe => 'all_cwd[3]'\n"
    )
    if is_windows:
        assert result.stdout.split()[0].endswith(
            "tests\\fixtures\\sequences_project\\my_package"
        )
        assert result.stdout.split()[1].endswith("tests\\fixtures\\sequences_project")
        assert result.stdout.split()[2].endswith(
            "tests\\fixtures\\sequences_project\\my_package"
        )
        assert result.stdout.split()[3].endswith("tests\\fixtures\\sequences_project")
    else:
        assert result.stdout.split()[0].endswith(
            "tests/fixtures/sequences_project/my_package"
        )
        assert result.stdout.split()[1].endswith("tests/fixtures/sequences_project")
        assert result.stdout.split()[2].endswith(
            "tests/fixtures/sequences_project/my_package"
        )
        assert result.stdout.split()[3].endswith("tests/fixtures/sequences_project")
    assert result.stderr == ""


def test_unset_var_in_inherited_cwd_is_an_error(run_poe, temp_pyproject):
    project_path = temp_pyproject("""
        [tool.poe.tasks.seq]
        sequence = [{ cmd = "poe_test_pwd" }, { cmd = "poe_test_pwd" }]
        cwd = "${UNSET_DIR}"
        """)
    result = run_poe("seq", cwd=project_path)
    assert result.code == 1
    assert (
        "Variable $UNSET_DIR in the cwd option '${UNSET_DIR}' of task 'seq[0]' is "
        "not set"
    ) in result.capture
    assert result.stdout == ""


@pytest.mark.parametrize(
    ("cli_args", "cmd_shell_lines", "expr_dict"),
    [
        pytest.param(
            (),
            """${non}= ${non:+plus}= ${non:-minus}=minus
${fal}= ${fal:+plus}= ${fal:-minus}=minus
${tru}=True ${tru:+plus}=plus ${tru:-minus}=True
${txt}=True ${txt:+plus}=plus ${txt:-minus}=True
""",
            "{'non': False, 'tru': True, 'fal': False, 'txt': True}",
            id="defaults",
        ),
        pytest.param(
            ("--non", "--tru", "--fal", "--txt"),
            """${non}=True ${non:+plus}=plus ${non:-minus}=True
${fal}=True ${fal:+plus}=plus ${fal:-minus}=True
${tru}= ${tru:+plus}= ${tru:-minus}=minus
${txt}= ${txt:+plus}= ${txt:-minus}=minus
""",
            "{'non': True, 'tru': False, 'fal': True, 'txt': False}",
            id="all_toggled",
        ),
    ],
)
def test_sequences_boolean_flag(
    run_poe,
    cli_args: tuple[str, ...],
    cmd_shell_lines: str,
    expr_dict: str,
) -> None:
    """
    Boolean args propagate consistently through a sequence's cmd + shell +
    expr subtasks: the cmd and shell subtasks both see the resolved values
    via env vars (``"True"``/unset), and the expr subtask sees them as real
    Python bools.
    """
    result = run_poe("booleans", *cli_args, project="sequences")
    expected_tail = f"{cmd_shell_lines}{cmd_shell_lines}{expr_dict}\n"
    assert result.stdout.endswith(expected_tail)


def test_private_env_inherited_and_filtered(run_poe, is_windows):
    """Private vars remain private when inherited by subtasks in a sequence"""
    result = run_poe("private_inherited", project="sequences")
    stdout_lower = result.stdout.lower()
    if not is_windows:
        assert "_secret=hidden" not in result.stdout
    assert "normal=visible" in stdout_lower


def test_private_env_inherited_can_be_remapped_public(run_poe, is_windows):
    """A child task can alias inherited private env vars to public names via env"""
    result = run_poe("private_env_remapped", project="sequences")
    stdout_lower = result.stdout.lower()
    if not is_windows:
        assert "_secret=hidden" not in result.stdout
    assert "public=hidden" in stdout_lower


def test_private_arg_inherited_and_filtered(run_poe, is_windows):
    """Private args inherited by a child stay hidden from the subprocess env"""
    result = run_poe("private_arg_inherited", project="sequences")
    stdout_lower = result.stdout.lower()
    if not is_windows:
        assert "_secret=hidden" not in result.stdout
    assert "public=visible" in stdout_lower


def test_private_arg_inherited_can_be_remapped_public(run_poe, is_windows):
    """A child task can alias inherited private args to public env vars via env"""
    result = run_poe("private_arg_remapped", project="sequences")
    stdout_lower = result.stdout.lower()
    if not is_windows:
        assert "_secret=hidden" not in result.stdout
    assert "public=hidden" in stdout_lower


def test_sequence_task_forwards_extra_args_via_poe_extra_args_in_ref(run_poe):
    """Extra args passed to a sequence task are forwarded via $POE_EXTRA_ARGS in ref"""
    result = run_poe("extra-args-via-ref", "hello", "world", project="sequences")
    assert result.capture == (
        "Poe => poe_test_echo hello world\nPoe => poe_test_echo done\n"
    )
    assert result.stdout == "hello world\ndone\n"
    assert result.stderr == ""


def test_sequence_task_forwards_extra_args_via_poe_extra_args_env(run_poe):
    """Inline subtasks can access POE_EXTRA_ARGS set by the parent sequence task"""
    result = run_poe("extra-args-via-env", "hello", "world", project="sequences")
    assert result.capture == (
        "Poe => poe_test_echo hello world\nPoe => poe_test_echo done\n"
    )
    assert result.stdout == "hello world\ndone\n"
    assert result.stderr == ""


def test_sequence_task_forwards_extra_args_with_trailing_args(run_poe):
    """$POE_EXTRA_ARGS in a sequence subtask can have args both before and after"""
    result = run_poe("extra-args-trailing", "hello", "world", project="sequences")
    assert result.capture == (
        "Poe => poe_test_echo before hello world after\nPoe => poe_test_echo done\n"
    )
    assert result.stdout == "before hello world after\ndone\n"
    assert result.stderr == ""


@pytest.mark.parametrize(
    ("option", "option_toml"),
    [
        ("args", 'args = ["target"]'),
        ("deps", 'deps = ["_load"]'),
        ("uses", 'uses = { CFG = "_load" }'),
        ("uses_env", 'uses_env = "_load"'),
        ("deps", "deps = []"),
    ],
)
def test_sequence_rejects_unsupported_inline_subtask_option(
    temp_pyproject, run_poe, option, option_toml
):
    """
    Options that only work for a task run via the task graph are rejected when
    declared on a task defined inline within a sequence
    """
    project_path = temp_pyproject(f"""
        [tool.poe.tasks._load]
        cmd = "poe_test_echo loaded"

        [tool.poe.tasks.composite]
        sequence = [{{ cmd = "poe_test_echo hi", {option_toml} }}]
        """)
    result = run_poe("composite", cwd=project_path)
    assert "Error: Invalid task 'composite'" in result.capture
    assert (
        f"Unsupported option {option!r} for task declared inside sequence"
    ) in result.capture
    assert result.stdout == ""


def test_sequence_subtask_ref_to_task_with_deps_and_uses(temp_pyproject, run_poe):
    """
    A named task with deps and uses still has them honoured when it is referenced
    from a sequence
    """
    project_path = temp_pyproject("""
        [tool.poe.tasks._dep]
        cmd = "poe_test_echo dep-ran"

        [tool.poe.tasks._load]
        cmd = "poe_test_echo loaded"

        [tool.poe.tasks.consumer]
        cmd = "poe_test_echo cfg=${CFG}"
        deps = ["_dep"]
        uses = { CFG = "_load" }

        [tool.poe.tasks.composite]
        sequence = ["consumer"]
        """)
    result = run_poe("composite", cwd=project_path)
    assert result.code == 0, result.capture
    assert "dep-ran" in result.stdout
    assert "cfg=loaded" in result.stdout


@pytest.mark.parametrize(
    ("task_def", "expected_error"),
    [
        ("sequence = 5", "Content for SequenceTask must be a list"),
        ('sequence = [{ help = "x" }]', "Failed to interpret subtask #0 in sequence"),
    ],
)
def test_sequence_with_invalid_content(
    temp_pyproject, run_poe, task_def, expected_error
):
    """
    Invalid sequence content is reported as a config error rather than crashing
    """
    project_path = temp_pyproject(f"""
        [tool.poe.tasks.seq]
        {task_def}
        """)
    result = run_poe("seq", cwd=project_path)
    assert result.code == 1
    assert f"Error: Invalid task 'seq'\n     | {expected_error}\n" in result.capture
    assert result.stdout == ""


@pytest.mark.parametrize(
    "executor",
    ['"simple"', '{ type = "simple" }', "{}"],
    ids=["string", "table", "empty_table"],
)
def test_sequence_rejects_executor(temp_pyproject, run_poe, executor):
    """
    A sequence task doesn't run in an executor, so it may not set one
    """
    project_path = temp_pyproject(f"""
        [tool.poe.tasks.seq]
        sequence = [{{ cmd = "poe_test_echo hi" }}]
        executor = {executor}
        """)
    result = run_poe("seq", cwd=project_path)
    assert result.code == 1
    assert (
        "Error: Invalid task 'seq'\n"
        "     | Option 'executor' is not supported by this task type\n"
    ) in result.capture
    assert result.stdout == ""


@pytest.mark.parametrize(
    "subtask",
    [
        pytest.param('{ sequence = [{ cmd = "poe_test_echo hi" }]', id="sequence"),
        pytest.param('{ parallel = [{ cmd = "poe_test_echo hi" }]', id="parallel"),
        pytest.param(
            '{ control = "poe_test_echo a", '
            'switch = [{ case = "a", cmd = "poe_test_echo hi" }]',
            id="switch",
        ),
    ],
)
def test_sequence_rejects_executor_on_inline_composite_subtask(
    temp_pyproject, run_poe, subtask
):
    """
    A composite task defined inline within a sequence may not set an executor
    """
    project_path = temp_pyproject(f"""
        [tool.poe.tasks.seq]
        sequence = [{subtask}, executor = "simple" }}]
        """)
    result = run_poe("seq", cwd=project_path)
    assert result.code == 1
    assert (
        "Error: Invalid task 'seq'\n"
        "     | Failed to interpret subtask #0 in sequence\n"
        "     | From: ConfigValidationError(\"Option 'executor' is not supported by "
        'this task type")\n'
    ) in result.capture
    assert result.stdout == ""


def test_sequence_inline_subtask_may_set_executor(temp_pyproject, run_poe):
    """
    A subtask of a sequence can still set its own executor
    """
    project_path = temp_pyproject("""
        [tool.poe]
        executor = { type = "virtualenv", location = "no_such_venv" }

        [tool.poe.tasks.seq]
        sequence = [{ cmd = "poe_test_echo active=${POE_ACTIVE}", executor = "simple" }]
        """)
    result = run_poe("seq", cwd=project_path)
    assert result.code == 0, result.capture
    assert result.stdout == "active=simple\n"


@pytest.mark.parametrize("item", ['""', '"  "'], ids=["empty", "whitespace"])
def test_sequence_rejects_empty_item(temp_pyproject, run_poe, item):
    project_path = temp_pyproject(f"""
        [tool.poe.tasks.ok]
        cmd = "poe_test_echo OK"

        [tool.poe.tasks.seq]
        sequence = ["ok", {item}]
        """)
    result = run_poe("ok", cwd=project_path)
    assert result.code == 1
    assert "Error: Invalid task 'seq'" in result.capture
    assert "Item #1 in sequence task must not be empty" in result.capture


@pytest.mark.parametrize(
    ("option", "expected_error"),
    [
        ('deps = [""]', "Option 'deps[0]' value '' does not match pattern"),
        ('deps = ["  "]', "Option 'deps[0]' value '  ' does not match pattern"),
        (
            'deps = ["ok \'x"]',
            "'deps' option includes invalid task invocation \"ok 'x\": "
            "No closing quotation",
        ),
        ('uses = { X = "" }', "Option 'uses.X' value '' does not match pattern"),
        (
            'uses = { X = "ok \'x" }',
            "'uses' option includes invalid task invocation",
        ),
        ('uses_env = ""', "Option 'uses_env' must have a value of type"),
        (
            'uses_env = ["ok \'x"]',
            "'uses_env' option includes invalid task invocation",
        ),
    ],
    ids=[
        "deps_empty",
        "deps_whitespace",
        "deps_unbalanced_quotes",
        "uses_empty",
        "uses_unbalanced_quotes",
        "uses_env_empty",
        "uses_env_unbalanced_quotes",
    ],
)
def test_invalid_upstream_task_invocations_are_rejected(
    temp_pyproject, run_poe, option, expected_error
):
    project_path = temp_pyproject(f"""
        [tool.poe.tasks.ok]
        cmd = "poe_test_echo OK"

        [tool.poe.tasks.main]
        cmd = "poe_test_echo main"
        {option}
        """)
    result = run_poe("ok", cwd=project_path)
    assert result.code == 1
    assert "Error: Invalid task 'main'" in result.capture
    assert expected_error in result.capture


def test_quoted_task_name_in_deps_is_accepted(temp_pyproject, run_poe):
    project_path = temp_pyproject("""
        [tool.poe.tasks.ok]
        cmd = "poe_test_echo OK"

        [tool.poe.tasks.main]
        cmd = "poe_test_echo main"
        # A quoted name, and one after a tab, which is ignored
        deps = ["'ok'", "\\tok"]
        """)
    result = run_poe("main", cwd=project_path)
    assert result.code == 0, result.capture
    assert result.stdout == "OK\nmain\n"
