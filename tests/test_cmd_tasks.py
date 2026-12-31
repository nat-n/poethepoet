import gc
import os
import sys
import warnings
from pathlib import Path

import pytest


def test_call_echo_task(run_poe_subproc, projects, esc_prefix, is_windows):
    result = run_poe_subproc("echo", "foo", "!", project="cmds")
    if is_windows:
        assert result.capture == (
            "Poe => poe_test_echo "
            f"'POE_ROOT:{projects['cmds']}' Password1, task_args: foo '!'\n"
        )
    else:
        assert result.capture == (
            "Poe => poe_test_echo "
            f"POE_ROOT:{projects['cmds']} Password1, task_args: foo '!'\n"
        )

    assert result.stdout == f"POE_ROOT:{projects['cmds']} Password1, task_args: foo !\n"
    assert result.stderr == ""


def test_missing_executable_is_reported(run_poe, temp_pyproject):
    """
    A missing executable gives a friendly error on every platform, rather than a
    FileNotFoundError traceback
    """
    project_path = temp_pyproject("""
        [tool.poe.tasks]
        missing = "no_such_binary_for_poe_tests a"
        """)
    result = run_poe("missing", cwd=project_path)
    assert result.code == 1
    assert (
        "Error: executable 'no_such_binary_for_poe_tests' could not be found\n"
    ) in result.capture
    assert result.stdout == ""


@pytest.mark.skipif(sys.platform == "win32", reason="use_exec is ignored on windows")
def test_use_exec_with_missing_executable(run_poe_subproc):
    """
    A use_exec task with a missing executable gives the same friendly error as a
    task run as a subprocess, rather than a FileNotFoundError traceback
    """
    result = run_poe_subproc("exec-missing-executable", project="cmds")
    assert result.code == 1
    assert result.capture.startswith("Poe => no_such_binary_for_poe_tests a\n")
    assert (
        "Error: executable 'no_such_binary_for_poe_tests' could not be found\n"
        "     | From: FileNotFoundError(2, 'No such file or directory')\n"
    ) in result.capture
    assert result.stdout == ""
    assert "Traceback" not in result.stderr


@pytest.mark.skipif(sys.platform == "win32", reason="posix file permissions")
@pytest.mark.parametrize("use_exec", [False, True])
@pytest.mark.parametrize(
    ("script_content", "mode", "reason"),
    [
        ("#!/bin/sh\necho hi\n", 0o644, "Permission denied"),
        ("echo hi\n", 0o755, "Exec format error"),
    ],
)
def test_cmd_with_executable_that_cannot_be_run(
    run_poe_subproc, temp_pyproject, script_content, mode, reason, use_exec
):
    """
    An executable that exists but can't be run gives a clear error rather than a
    PermissionError or OSError traceback
    """
    project_path = temp_pyproject(
        f"""
        [tool.poe.tasks.bad-script]
        cmd = "./script.sh"
        use_exec = {str(use_exec).lower()}
        """
    )
    script_path = project_path / "script.sh"
    script_path.write_text(script_content)
    script_path.chmod(mode)

    result = run_poe_subproc("bad-script", cwd=str(project_path))
    assert result.code == 1
    assert result.capture == (
        "Poe => ./script.sh\n"
        f"Error: executable './script.sh' could not be run: {reason}\n"
    )
    assert result.stdout == ""
    assert "Traceback" not in result.stderr


@pytest.mark.skipif(sys.platform == "win32", reason="posix file permissions")
def test_sequence_ignore_fail_with_executables_that_cannot_run(run_poe, temp_pyproject):
    """
    Failing to start an executable is a task failure, so ignore_fail applies to it
    """
    project_path = temp_pyproject(
        """
        [tool.poe.tasks]
        missing = "./missing.sh"
        not-executable = "./script.sh"
        last = "poe_test_echo last"

        [tool.poe.tasks.all]
        sequence = ["missing", "not-executable", "last"]
        ignore_fail = true
        """
    )
    project_path.joinpath("script.sh").write_text("#!/bin/sh\necho hi\n")

    result = run_poe("all", cwd=project_path)
    assert result.code == 0, result.capture
    assert result.capture == (
        "Poe => ./missing.sh\n"
        "Warning: executable './missing.sh' could not be found\n"
        "Poe => ./script.sh\n"
        "Warning: executable './script.sh' could not be run: Permission denied\n"
        "Poe => poe_test_echo last\n"
    )
    assert result.stdout == "last\n"


requires_file_permissions = pytest.mark.skipif(
    sys.platform == "win32" or os.geteuid() == 0,
    reason="requires posix file permissions, which don't apply to root",
)


@pytest.mark.parametrize(
    ("problem", "reason"),
    [
        pytest.param(
            "locked_cwd",
            "could not be entered: Permission denied",
            marks=requires_file_permissions,
        ),
        ("null_byte", "could not be run: embedded null"),
    ],
)
def test_system_error_on_starting_cmd_is_a_task_failure(
    run_poe, temp_pyproject, problem, reason
):
    project_path = temp_pyproject("""
        [tool.poe.tasks.null]
        shell = "print('a' + chr(0) + 'b')"
        interpreter = "python"

        [tool.poe.tasks.null_byte]
        cmd = "poe_test_echo ${VALUE}"
        uses = { VALUE = "null" }

        [tool.poe.tasks.locked_cwd]
        cmd = "poe_test_echo locked"
        cwd = "locked"

        [tool.poe.tasks]
        last = "poe_test_echo last"
        null_byte_dep = { cmd = "poe_test_echo main", deps = ["null_byte"] }
        locked_cwd_dep = { cmd = "poe_test_echo main", deps = ["locked_cwd"] }
        null_byte_all = { sequence = ["null_byte_dep", "last"], ignore_fail = true }
        locked_cwd_all = { sequence = ["locked_cwd_dep", "last"], ignore_fail = true }
        """)
    locked_path = project_path / "locked"
    locked_path.mkdir()
    locked_path.chmod(0o600)
    try:
        result = run_poe(problem, cwd=project_path)
        ignored_result = run_poe(f"{problem}_all", cwd=project_path)
    finally:
        locked_path.chmod(0o700)

    assert result.code == 1
    assert "Error: " in result.capture
    assert reason in result.capture
    assert result.stdout == ""

    assert ignored_result.code == 0, ignored_result.capture
    assert "Warning: " in ignored_result.capture
    assert reason in ignored_result.capture
    assert ignored_result.stdout == "last\n"


@requires_file_permissions
def test_locked_cwd_with_use_exec_is_reported(run_poe_subproc, temp_pyproject):
    project_path = temp_pyproject("""
        [tool.poe.tasks.locked_cwd]
        cmd = "poe_test_echo locked"
        cwd = "locked"
        use_exec = true
        """)
    locked_path = project_path / "locked"
    locked_path.mkdir()
    locked_path.chmod(0o600)
    try:
        result = run_poe_subproc("locked_cwd", cwd=project_path)
    finally:
        locked_path.chmod(0o700)
    assert result.code == 1
    assert "Error: Working directory " in result.capture
    assert "could not be entered: Permission denied" in result.capture
    assert result.stdout == ""


def test_setting_envvar_in_task(run_poe, projects):
    result = run_poe("show_env", project="cmds")
    assert result.capture == "Poe => poe_test_env\n"
    assert f"POE_ROOT={projects['cmds']}" in result.stdout
    assert result.stderr == ""


def test_cmd_task_with_dash_case_arg(run_poe):
    result = run_poe("greet", "--formal-greeting=hey", "--subject=you", project="cmds")
    assert result.capture == "Poe => poe_test_echo hey you\n"
    assert result.stdout == "hey you\n"
    assert result.stderr == ""


def test_cmd_task_with_args_and_extra_args(run_poe):
    result = run_poe(
        "greet",
        "--formal-greeting=hey",
        "--subject=you",
        "--",
        "guy",
        "!",
        project="cmds",
    )
    assert result.capture == "Poe => poe_test_echo hey you guy '!'\n"
    assert result.stdout == "hey you guy !\n"
    assert result.stderr == ""


def test_cmd_alias_env_var(run_poe):
    result = run_poe("surfin-bird", project="cmds", env={"SOME_INPUT_VAR": "BIRD"})
    assert result.capture == "Poe => poe_test_echo BIRD is the word\n"
    assert result.stdout == "BIRD is the word\n"
    assert result.stderr == ""


def test_cmd_task_with_multiple_value_arg(run_poe):
    result = run_poe("multiple-value-arg", "hey", "1", "2", "3", project="cmds")
    assert result.capture == "Poe => poe_test_echo 'first: hey second: 1 2 3'\n"
    assert result.stdout == "first: hey second: 1 2 3\n"
    assert result.stderr == ""


def test_cmd_multiple_positional_default_reaches_command_line(run_poe):
    # End-to-end mirror of the 0.47.0 break: an absent `multiple` positional
    # with a default must still reach the command line. The default "src tests"
    # is exposed as an env var and word-split into two `$files` tokens.
    result = run_poe("multiple-positional-default", project="cmds")
    assert result.capture == "Poe => poe_test_echo src tests\n"
    assert result.stdout == "src tests\n"
    assert result.stderr == ""


def test_cmd_multiple_positional_default_is_overridden(run_poe):
    # Supplied values replace the default rather than extending it.
    result = run_poe("multiple-positional-default", "a", "b", project="cmds")
    assert result.capture == "Poe => poe_test_echo a b\n"
    assert result.stdout == "a b\n"
    assert result.stderr == ""


def test_cmd_multiple_n_positional_absent_is_empty_not_error(run_poe):
    # An absent (not required) `multiple = N` positional resolves to empty
    # rather than tripping the "expected N values, got 0" exact-count check.
    result = run_poe("multiple-pair-positional", project="cmds")
    assert result.capture == "Poe => poe_test_echo coords\n"
    assert result.stdout == "coords\n"
    assert result.stderr == ""


def test_cmd_task_with_cwd_option(run_poe, poe_project_path):
    result = run_poe("cwd", project="cwd")
    assert result.capture == "Poe => poe_test_pwd\n"
    path_parts = ("tests", "fixtures", "cwd_project", "subdir", "foo")
    assert result.stdout == f"{poe_project_path.joinpath(*path_parts)}\n"
    assert result.stderr == ""


def test_cmd_task_with_cwd_option_env(run_poe, poe_project_path):
    result = run_poe("cwd_env", project="cwd", env={"BAR_ENV": "bar"})
    assert result.capture == "Poe => poe_test_pwd\n"
    path_parts = ["tests", "fixtures", "cwd_project", "subdir", "bar"]
    assert result.stdout == f"{poe_project_path.joinpath(*path_parts)}\n"
    assert result.stderr == ""


@pytest.mark.parametrize(
    ("task", "env", "expected_dir"),
    [
        ("cwd_env", {"BAR_ENV": ""}, "subdir"),
        ("cwd_env", {"BAR_ENV": "bar"}, "subdir/bar"),
        ("cwd_env_default", {}, "subdir/foo"),
    ],
    ids=["empty", "set", "default"],
)
def test_cmd_task_with_cwd_option_set_or_defaulted_var(
    run_poe, projects, task, env, expected_dir
):
    result = run_poe(task, project="cwd", env=env)
    assert result.capture == "Poe => poe_test_pwd\n"
    assert result.stdout == f"{projects['cwd'].joinpath(*expected_dir.split('/'))}\n"
    assert result.stderr == ""


def test_cmd_task_with_unset_var_in_cwd_is_an_error(run_poe):
    result = run_poe("cwd_env", project="cwd")
    assert result.code == 1
    assert result.capture == (
        "Error: Variable $BAR_ENV in the cwd option './subdir/${BAR_ENV}' of task "
        "'cwd_env' is not set. Use ${BAR_ENV:-} if it may be empty.\n"
    )
    assert result.stdout == ""


def test_cmd_task_runs_in_project_root_by_default(run_poe, poe_project_path, projects):
    result = run_poe(
        "default_pwd",
        project="cwd",
        cwd=poe_project_path.joinpath(
            "tests", "fixtures", "cwd_project", "subdir", "foo"
        ),
    )
    assert result.capture == "Poe => poe_test_pwd\n"
    assert result.stdout == f"{projects['cwd']}\n"
    assert result.stderr == ""


def test_cmd_task_with_cwd_option_pwd(run_poe_subproc, poe_project_path):
    result = run_poe_subproc(
        "cwd_poe_pwd",
        project="cwd",
        cwd=poe_project_path.joinpath(
            "tests", "fixtures", "cwd_project", "subdir", "foo"
        ),
    )
    assert result.capture == "Poe => poe_test_pwd\n"
    path_parts = ["tests", "fixtures", "cwd_project", "subdir", "foo"]
    assert result.stdout == f"{poe_project_path.joinpath(*path_parts)}\n"
    assert result.stderr == ""


@pytest.mark.parametrize(
    "preset_vars",
    [("POE_PWD",), ("POE_CWD",), ("POE_PWD", "POE_CWD")],
    ids=["pwd", "cwd", "both"],
)
def test_cmd_task_with_cwd_option_pwd_override(
    run_poe_subproc, poe_project_path, preset_vars
):
    """
    A POE_PWD inherited from the environment, e.g. from an outer poe process, is
    kept, as is its legacy alias POE_CWD
    """
    path_parts = ["tests", "fixtures", "cwd_project", "subdir", "bar"]
    result = run_poe_subproc(
        "cwd_poe_pwd",
        project="cwd",
        env={
            var_name: str(poe_project_path.joinpath(*path_parts))
            for var_name in preset_vars
        },
        cwd=poe_project_path.joinpath(
            "tests", "fixtures", "cwd_project", "subdir", "foo"
        ),
    )
    assert result.capture == "Poe => poe_test_pwd\n"
    assert result.stdout == f"{poe_project_path.joinpath(*path_parts)}\n"
    assert result.stderr == ""


def test_inherited_poe_pwd_takes_precedence_over_poe_cwd(run_poe):
    """
    POE_PWD and POE_CWD are both set from an inherited POE_PWD, which wins over an
    inherited POE_CWD
    """
    result = run_poe(
        "show_poe_pwd",
        project="cwd",
        env={"POE_PWD": "/from_pwd", "POE_CWD": "/from_cwd"},
    )
    assert result.capture == "Poe => poe_test_echo /from_pwd /from_pwd\n"
    assert result.stdout == "/from_pwd /from_pwd\n"
    assert result.stderr == ""


def test_empty_inherited_poe_pwd_falls_back_to_poe_cwd(run_poe):
    """
    An empty inherited POE_PWD counts as unset, so an inherited POE_CWD is used
    """
    result = run_poe(
        "show_poe_pwd", project="cwd", env={"POE_PWD": "", "POE_CWD": "/from_cwd"}
    )
    assert result.stdout == "/from_cwd /from_cwd\n"
    assert result.stderr == ""


def test_cmd_task_with_cwd_option_arg(run_poe, poe_project_path):
    result = run_poe("cwd_arg", "--foo_var", "foo", project="cwd")
    assert result.capture == "Poe => poe_test_pwd\n"
    path_parts = ["tests", "fixtures", "cwd_project", "subdir", "foo"]
    assert result.stdout == f"{poe_project_path.joinpath(*path_parts)}\n"
    assert result.stderr == ""


def test_cmd_with_complex_token(run_poe):
    result = run_poe("ls_color", project="cmds")
    assert result.capture == "Poe => poe_test_echo --color=always 'a b c'\n"
    assert result.stdout == "--color=always a b c\n"
    assert result.stderr == ""


def test_cmd_task_with_with_glob_arg_and_cwd(run_poe, poe_project_path, is_windows):
    result = run_poe("ls", "--path-arg", "./subdir", project="cwd")
    assert result.capture == "Poe => ls ./subdir\n"
    assert result.stdout == "bar\nfoo\n"
    assert result.stderr == ""

    result = run_poe("ls", "--cwd-arg", "subdir", project="cwd")
    assert result.capture == "Poe => ls\n"
    assert result.stdout == "bar\nfoo\n"
    assert result.stderr == ""

    result = run_poe("ls", "--path-arg", "./f*", "--cwd-arg", "subdir", project="cwd")
    assert result.capture.startswith("Poe => ls ")
    if is_windows:
        assert result.capture.endswith("foo'\n")
    else:
        assert result.capture.endswith("foo\n")
    assert result.stdout == "bar.txt\n"
    assert result.stderr == ""


def test_cmd_with_capture_stdout(run_poe_subproc, projects, poe_project_path):
    result = run_poe_subproc(
        "-C",
        str(projects["cmds"]),
        "meeseeks",
        project="cmds",
        cwd=poe_project_path,
    )
    assert (
        result.capture
        == """Poe <= poe_test_echo 'I'"'"'m Mr. Meeseeks! Look at me!'\n"""
    )
    assert result.stdout == ""
    assert result.stderr == ""

    output_path = Path("message.txt")
    try:
        with output_path.open("r") as output_file:
            assert output_file.read() == "I'm Mr. Meeseeks! Look at me!\n"
    finally:
        output_path.unlink()


CAPTURE_PROJECT = """
    [tool.poe.tasks.capture]
    cmd = "poe_test_echo hi"
    capture_stdout = "${OUT_PREFIX}out.txt"

    [tool.poe.tasks.capture_default]
    cmd = "poe_test_echo hi"
    capture_stdout = "${OUT_PREFIX:-default-}out.txt"

    [tool.poe.tasks.target]
    cmd = "poe_test_echo hi"

    [tool.poe.tasks.capture_ref]
    ref = "target"
    capture_stdout = "${OUT_PREFIX}out.txt"
    """


@pytest.mark.parametrize(
    ("task", "env", "output_file"),
    [
        ("capture", {"OUT_PREFIX": ""}, "out.txt"),
        ("capture", {"OUT_PREFIX": "pre-"}, "pre-out.txt"),
        ("capture_default", {}, "default-out.txt"),
        ("capture_default", {"OUT_PREFIX": "pre-"}, "pre-out.txt"),
    ],
    ids=["empty", "set", "default", "default-overridden"],
)
def test_cmd_with_capture_stdout_set_or_defaulted_var(
    run_poe, temp_pyproject, task, env, output_file
):
    project_path = temp_pyproject(CAPTURE_PROJECT)
    result = run_poe(task, cwd=project_path, env=env)
    assert result.capture == "Poe <= poe_test_echo hi\n"
    assert result.stdout == ""
    assert result.stderr == ""
    assert project_path.joinpath(output_file).read_text() == "hi\n"


@pytest.mark.parametrize(
    ("task", "resolving_task"),
    [("capture", "capture"), ("capture_ref", "target")],
    ids=["own", "via-ref"],
)
def test_cmd_with_unset_var_in_capture_stdout_is_an_error(
    run_poe, temp_pyproject, task, resolving_task
):
    project_path = temp_pyproject(CAPTURE_PROJECT)
    result = run_poe(task, cwd=project_path)
    assert result.code == 1
    assert (
        "Error: Variable $OUT_PREFIX in the capture_stdout option "
        f"'${{OUT_PREFIX}}out.txt' of task {resolving_task!r} is not set. "
        "Use ${OUT_PREFIX:-} if it may be empty.\n"
    ) in result.capture
    assert not project_path.joinpath("out.txt").exists()


@pytest.mark.parametrize(
    "task_def",
    [
        'cmd = "poe_test_pwd"\ncwd = "sub/${dir}"\nargs = ["dir"]',
        'sequence = [{ cmd = "poe_test_pwd" }]\ncwd = "sub/${dir}"\nargs = ["dir"]',
    ],
    ids=["own_cwd", "inherited_cwd"],
)
def test_declared_arg_not_passed_in_cwd_is_not_an_error(
    run_poe, temp_pyproject, task_def
):
    project_path = temp_pyproject(f"""
        [tool.poe.tasks.t]
        {task_def}
        """)
    project_path.joinpath("sub").mkdir()
    result = run_poe("t", cwd=project_path)
    assert result.code == 0
    assert result.stdout == f"{project_path / 'sub'}\n"


def test_extra_args_in_cwd_is_an_error(run_poe, temp_pyproject):
    """
    _extra_args never resolves to a value in cwd, even with free args given
    """
    project_path = temp_pyproject("""
        [tool.poe.tasks.xa]
        cmd = "poe_test_pwd"
        cwd = "${_extra_args}"
        """)
    result = run_poe("xa", "foo", cwd=project_path)
    assert result.code == 1
    assert "Error: Variable $_extra_args in the cwd option" in result.capture


@pytest.mark.parametrize(
    "task_def",
    [
        'cmd = "poe_test_echo hi"',
        'expr = "1"',
        'shell = "poe_test_echo hi"',
        'script = "os:getcwd"',
    ],
    ids=["cmd", "expr", "shell", "script"],
)
def test_unset_var_in_cwd_is_reported_before_capture_stdout(
    run_poe, temp_pyproject, task_def
):
    project_path = temp_pyproject(f"""
        [tool.poe.tasks.t]
        {task_def}
        cwd = "${{UNSET_DIR}}"
        capture_stdout = "${{UNSET_OUT}}out.txt"
        """)
    result = run_poe("t", cwd=project_path)
    assert result.code == 1
    assert "Error: Variable $UNSET_DIR in the cwd option" in result.capture
    assert "UNSET_OUT" not in result.capture


def test_capture_stdout_file_is_closed_by_poe(run_poe, temp_pyproject):
    """
    Poe closes its own handle on the capture_stdout file once the task has started
    """
    project_path = temp_pyproject("""
        [tool.poe.tasks.capture]
        cmd = "poe_test_echo hi"
        capture_stdout = "out.txt"
        """)
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always", ResourceWarning)
        result = run_poe("capture", cwd=project_path)
        gc.collect()
    assert result.code == 0
    assert project_path.joinpath("out.txt").read_text() == "hi\n"
    assert not [
        warning
        for warning in caught
        if issubclass(warning.category, ResourceWarning)
        and "out.txt" in str(warning.message)
    ]


@pytest.mark.parametrize(
    "testcase",
    [
        "multiline_no_comments",
        "multiline_with_single_last_line_comment",
        "multiline_with_many_comments",
    ],
)
def test_cmd_multiline(run_poe, testcase):
    result = run_poe(testcase, project="cmds")
    assert result.capture == "Poe => poe_test_echo first_arg second_arg\n"
    assert result.stdout == "first_arg second_arg\n"
    assert result.stderr == ""


def test_cmd_with_empty_glob_pass(run_poe, is_windows):
    result = run_poe("try-globs-pass", project="cmds")
    assert result.capture.startswith("Poe => poe_test_echo ")
    if is_windows:
        assert result.capture.endswith("tests\\fixtures\\cmds_project' - 'n*thing'\n")
        assert result.stdout.endswith("tests\\fixtures\\cmds_project - n*thing\n")
    else:
        assert result.capture.endswith("tests/fixtures/cmds_project - 'n*thing'\n")
        assert result.stdout.endswith("tests/fixtures/cmds_project - n*thing\n")
    assert result.stderr == ""


def test_cmd_with_empty_glob_null(run_poe, is_windows):
    result = run_poe("try-globs-null", project="cmds")
    assert result.capture.startswith("Poe => poe_test_echo ")
    if is_windows:
        assert result.capture.endswith("tests\\fixtures\\cmds_project' -\n")
        assert result.stdout.endswith("tests\\fixtures\\cmds_project -\n")
    else:
        assert result.capture.endswith("tests/fixtures/cmds_project -\n")
        assert result.stdout.endswith("tests/fixtures/cmds_project -\n")
    assert result.stderr == ""


def test_cmd_with_empty_glob_fail(run_poe):
    result = run_poe("try-globs-fail", project="cmds")
    assert result.capture.startswith(
        "Error: Glob pattern 'n*thing' did not match any files in working directory"
    )
    assert result.stderr == ""


@pytest.mark.parametrize(
    ("cli_args", "expected_env_lines"),
    [
        pytest.param(
            (),
            """${non}= ${non:+plus}= ${non:-minus}=minus
${fal}= ${fal:+plus}= ${fal:-minus}=minus
${tru}=True ${tru:+plus}=plus ${tru:-minus}=True
${txt}=True ${txt:+plus}=plus ${txt:-minus}=True
""",
            id="defaults",
        ),
        pytest.param(
            ("--non", "--tru", "--fal", "--txt"),
            """${non}=True ${non:+plus}=plus ${non:-minus}=True
${fal}=True ${fal:+plus}=plus ${fal:-minus}=True
${tru}= ${tru:+plus}= ${tru:-minus}=minus
${txt}= ${txt:+plus}= ${txt:-minus}=minus
""",
            id="all_toggled",
        ),
        pytest.param(
            ("--tru",),
            """${non}= ${non:+plus}= ${non:-minus}=minus
${fal}= ${fal:+plus}= ${fal:-minus}=minus
${tru}= ${tru:+plus}= ${tru:-minus}=minus
${txt}=True ${txt:+plus}=plus ${txt:-minus}=True
""",
            id="negate_tru",
        ),
        pytest.param(
            ("--txt",),
            """${non}= ${non:+plus}= ${non:-minus}=minus
${fal}= ${fal:+plus}= ${fal:-minus}=minus
${tru}=True ${tru:+plus}=plus ${tru:-minus}=True
${txt}= ${txt:+plus}= ${txt:-minus}=minus
""",
            id="negate_txt",
        ),
    ],
)
def test_cmd_boolean_flag(
    run_poe, cli_args: tuple[str, ...], expected_env_lines: str
) -> None:
    """
    Boolean args toggle: --flag flips a default-truthy value to False (env
    var unset) and a default-falsy value to True (env var "True"). Holds
    regardless of whether the default was written as a TOML bool (``tru``)
    or as a recognised string literal (``txt`` → ``"true"``).
    """
    result = run_poe("booleans", *cli_args, project="cmds")
    assert result.stdout.endswith(expected_env_lines)


def test_cmd_int_zero_default(run_poe):
    result = run_poe("int_zero_default", project="cmds")
    assert result.capture == "Poe => poe_test_echo 0\n"
    assert result.stdout.strip() == "0"


def test_cmd_int_zero_explicit(run_poe):
    result = run_poe("int_zero_default", "--count", "0", project="cmds")
    assert result.capture == "Poe => poe_test_echo 0\n"
    assert result.stdout.strip() == "0"


def test_cmd_bool_env_collision_flag_set(run_poe):
    result = run_poe("bool_env_collision", "--MY_FLAG", project="cmds")
    assert result.capture == "Poe => poe_test_echo True\n"
    assert result.stdout.strip() == "True"


def test_cmd_bool_env_collision_flag_unset(run_poe):
    result = run_poe("bool_env_collision", project="cmds")
    assert result.capture == "Poe => poe_test_echo fallback\n"
    assert result.stdout.strip() == "fallback"


def test_cmd_bool_env_presence_true(run_poe):
    result = run_poe("bool_env_presence", project="cmds")
    assert result.stdout.strip() == "True 'True'"


def test_cmd_bool_env_presence_false_is_unset(run_poe):
    result = run_poe("bool_env_presence", "--MY_FLAG", project="cmds")
    assert result.stdout.strip() == "False None"


def test_private_env_var_filtered_from_subprocess(run_poe, is_windows):
    """Env vars starting with _ (no uppercase) are filtered from subprocess"""
    result = run_poe("private_env_vars", project="cmds")
    stdout_lower = result.stdout.lower()
    assert "normal=visible" in stdout_lower
    if is_windows:
        # Windows env vars are case-insensitive so _secret and _SECRET
        # collide; only one survives and it won't be filtered as private
        assert "_secret=" in stdout_lower
    else:
        assert "_secret=hidden" not in result.stdout
        assert "_SECRET=VISIBLE" in result.stdout


def test_private_env_var_accessible_in_template(run_poe):
    """Private vars are still available for template resolution"""
    result = run_poe("private_env_template", project="cmds")
    assert result.stdout.strip() == "hidden:VISIBLE:visible"


def test_private_arg_filtered_from_subprocess(
    run_poe,
    is_windows,
):
    """Boolean arg named _flag (no uppercase) is private, _FLAG is not"""
    result = run_poe("private_arg", project="cmds")
    stdout_lower = result.stdout.lower()
    if is_windows:
        assert "_flag=" in stdout_lower
    else:
        assert "_flag=True" not in result.stdout
        assert "_FLAG=True" in result.stdout


def test_private_arg_negated_not_in_subprocess(run_poe):
    """Inferred option names strip leading underscores from arg names"""
    result = run_poe("private_arg", "--flag", "--FLAG", project="cmds")
    assert result.capture == "Poe => poe_test_env\n"
    stdout_lower = result.stdout.lower()
    assert "_flag=" not in stdout_lower
    assert result.stderr == ""


def test_private_arg_accessible_in_template(run_poe):
    """Private args resolve in cmd templates despite subprocess filtering"""
    result = run_poe("private_arg_in_template", project="cmds")
    assert result.stdout.strip() == "True:True"


def test_private_shorthand_arg_uses_stripped_inferred_option_names(run_poe):
    """Short-form arg names infer CLI options without leading underscores"""
    result = run_poe(
        "private_shorthand_arg",
        "--secret",
        "hidden",
        "--PUBLIC",
        "VISIBLE",
        project="cmds",
    )
    assert result.capture == "Poe => poe_test_echo hidden:VISIBLE\n"
    assert result.stdout == "hidden:VISIBLE\n"
    assert result.stderr == ""


def test_private_shorthand_arg_old_option_name_is_rejected(run_poe):
    """The old inferred option form with the leading underscore is no longer accepted"""
    result = run_poe("private_shorthand_arg", "--_secret", "hidden", project="cmds")
    assert "unrecognized arguments: --_secret hidden" in result.capture
    assert result.stdout == ""
    assert result.stderr == ""


def test_private_arg_explicit_option_keeps_leading_underscore(run_poe):
    """Explicitly configured options are unaffected by shorthand inference changes"""
    result = run_poe("private_explicit_option", "--_secret", "hidden", project="cmds")
    assert result.capture == "Poe => poe_test_echo hidden\n"
    assert result.stdout == "hidden\n"
    assert result.stderr == ""


def test_multi_value_not_provided_is_unset(run_poe):
    """Multiple arg not provided at all: env var is unset (argparse returns None)"""
    result = run_poe("multi_value_env", project="cmds")
    assert result.stdout.strip() == "False None"


def test_multi_value_provided_with_values(run_poe):
    """Multiple arg with values: env var is space-separated string"""
    result = run_poe("multi_value_env", "--items", "1", "2", "3", project="cmds")
    assert result.stdout.strip() == "True '1 2 3'"


def test_multi_value_provided_empty(run_poe):
    """Multiple arg provided with no values (--items with nothing): env var is unset"""
    result = run_poe("multi_value_env", "--items", project="cmds")
    assert result.stdout.strip() == "False None"


def test_cmd_task_with_poe_extra_args(run_poe):
    """A cmd task referencing $POE_EXTRA_ARGS expands them rather than appending"""
    result = run_poe("echo-extra-args", "foo", "bar", project="cmds")
    assert result.capture == "Poe => poe_test_echo extra: foo bar\n"
    assert result.stdout == "extra: foo bar\n"
    assert result.stderr == ""


def test_cmd_task_with_poe_extra_args_and_named_arg(run_poe):
    """A cmd task with both named args and $POE_EXTRA_ARGS references works correctly"""
    result = run_poe(
        "echo-extra-args-with-named",
        "--prefix=hello",
        "--",
        "foo",
        "bar",
        project="cmds",
    )
    assert result.capture == "Poe => poe_test_echo hello extra: foo bar\n"
    assert result.stdout == "hello extra: foo bar\n"
    assert result.stderr == ""


def test_cmd_task_with_poe_extra_args_and_trailing_args(run_poe):
    """$POE_EXTRA_ARGS in a cmd task can have args both before and after"""
    result = run_poe("echo-extra-args-trailing", "foo", "bar", project="cmds")
    assert result.capture == "Poe => poe_test_echo before: foo bar :after\n"
    assert result.stdout == "before: foo bar :after\n"
    assert result.stderr == ""


def test_cmd_task_with_similarly_named_var_still_appends_extra_args(run_poe):
    """$POE_EXTRA_ARGS_CUSTOM is distinct; extra args must still be appended"""
    result = run_poe("echo-custom-var-not-extra-args", "foo", "bar", project="cmds")
    assert result.capture == "Poe => poe_test_echo custom: my-custom foo bar\n"
    assert result.stdout == "custom: my-custom foo bar\n"
    assert result.stderr == ""


def test_cmd_task_with_extra_args_only_in_comment_still_appends_extra_args(run_poe):
    """$POE_EXTRA_ARGS only in a comment must not suppress extra arg appending"""
    result = run_poe("echo-comment-mentions-extra-args", "foo", "bar", project="cmds")
    assert result.capture == "Poe => poe_test_echo actual foo bar\n"
    assert result.stdout == "actual foo bar\n"
    assert result.stderr == ""


@pytest.fixture
def glob_project(temp_pyproject, tmp_path):
    """
    Create some files to match, and return a function that writes a project with a
    single try-glob task running poe_test_echo with the given arguments
    """
    for file_path in ("glob_a.txt", "glob_b.txt", "nested/glob_c.txt"):
        tmp_path.joinpath(file_path).parent.mkdir(exist_ok=True)
        tmp_path.joinpath(file_path).touch()

    def generator(cmd: str, empty_glob: str = "pass"):
        return temp_pyproject(
            "[tool.poe.tasks.try-glob]\n"
            f"cmd = '''poe_test_echo {cmd}'''\n"
            f'empty_glob = "{empty_glob}"\n'
            # run from elsewhere to prove absolute patterns ignore the working dir
            'cwd = "nested"\n'
        )

    return generator


def test_cmd_with_absolute_glob(run_poe, glob_project, tmp_path):
    project_path = glob_project(f"{tmp_path.as_posix()}/glob_*.txt")
    result = run_poe("try-glob", cwd=project_path)
    assert result.code == 0, result.capture
    assert sorted(result.stdout.split()) == [
        str(tmp_path / "glob_a.txt"),
        str(tmp_path / "glob_b.txt"),
    ]
    assert result.stderr == ""


def test_cmd_with_absolute_recursive_glob(run_poe, glob_project, tmp_path):
    project_path = glob_project(f"{tmp_path.as_posix()}/**/glob_c.*")
    result = run_poe("try-glob", cwd=project_path)
    assert result.code == 0, result.capture
    assert result.stdout == f"{tmp_path / 'nested' / 'glob_c.txt'}\n"
    assert result.stderr == ""


def test_cmd_with_absolute_empty_glob_pass(run_poe, glob_project, tmp_path):
    pattern = f"{tmp_path.as_posix()}/n*thing"
    project_path = glob_project(pattern)
    result = run_poe("try-glob", cwd=project_path)
    assert result.code == 0, result.capture
    assert result.stdout == f"{pattern}\n"
    assert result.stderr == ""


def test_cmd_with_absolute_empty_glob_fail(run_poe, glob_project, tmp_path):
    pattern = f"{tmp_path.as_posix()}/n*thing"
    project_path = glob_project(pattern, empty_glob="fail")
    result = run_poe("try-glob", cwd=project_path)
    assert result.code == 1
    assert result.capture.startswith(
        f"Error: Glob pattern {pattern!r} did not match any files\n"
    )
    assert result.stderr == ""


@pytest.mark.parametrize(
    "pattern", ["../glob_**.txt", "../glob_***", "../**glob_?.txt"]
)
def test_cmd_with_glob_stars_inside_path_component(
    run_poe, glob_project, tmp_path, pattern
):
    """
    Like in bash (without globstar) ** is only recursive as a whole path component
    """
    project_path = glob_project(pattern)
    result = run_poe("try-glob", cwd=project_path)
    assert result.code == 0, result.capture
    # ../ segments are preserved rather than resolved in the matched paths
    assert sorted(result.stdout.split()) == [
        str(tmp_path / "nested" / ".." / "glob_a.txt"),
        str(tmp_path / "nested" / ".." / "glob_b.txt"),
    ]
    assert result.stderr == ""


def test_cmd_with_glob_error_is_reported_cleanly(run_poe, glob_project, monkeypatch):
    project_path = glob_project("b*om")
    original_glob = Path.glob

    def failing_glob(self, pattern, **kwargs):
        if pattern == "b*om":
            raise ValueError("Unacceptable pattern")
        return original_glob(self, pattern, **kwargs)

    monkeypatch.setattr(Path, "glob", failing_glob)

    result = run_poe("try-glob", cwd=project_path)
    assert result.code == 1
    assert result.capture.startswith(
        "Error: Failed to expand glob pattern 'b*om' in cmd task 'try-glob'\n"
    )
    assert "Unacceptable pattern" in result.capture
    assert result.stderr == ""


def test_cmd_with_absolute_glob_from_param_expansion(run_poe, glob_project, tmp_path):
    project_path = glob_project("${GLOB_DIR}/glob_*.txt")
    result = run_poe(
        "try-glob", cwd=project_path, env={"GLOB_DIR": tmp_path.as_posix()}
    )
    assert result.code == 0, result.capture
    assert sorted(result.stdout.split()) == [
        str(tmp_path / "glob_a.txt"),
        str(tmp_path / "glob_b.txt"),
    ]
    assert result.stderr == ""


def test_cmd_with_quoted_glob_stars_inside_path_component(run_poe, glob_project):
    """
    Quoted stars only match themselves, so they must not be collapsed into a wildcard
    """
    project_path = glob_project('../glob_"**"?.txt')
    result = run_poe("try-glob", cwd=project_path)
    assert result.code == 0, result.capture
    assert result.stdout == "../glob_**?.txt\n"
    assert result.stderr == ""


def test_cmd_parse_error_reports_one_based_position(run_poe, temp_pyproject):
    project_path = temp_pyproject(
        """
        [tool.poe.tasks]
        bad = 'echo "unterminated'
        """
    )
    result = run_poe("bad", cwd=project_path)
    assert result.code == 1
    assert (
        "Unexpected end of input with unmatched double quote, near line 1, "
        "position 19." in result.capture
    )


@pytest.mark.parametrize(
    ("task_name", "env"),
    [
        ("empty-after-expansion", {}),
        ("empty-after-expansion", {"UNSET_CMD_VAR": "   "}),
        ("empty-after-null-glob", {}),
    ],
)
@pytest.mark.parametrize("dry_run", [False, True])
def test_cmd_resolving_to_empty_command_line(run_poe, task_name, env, dry_run):
    """
    A cmd that resolves to zero tokens gives a clear error rather than crashing
    """
    run_args = ("-d", task_name) if dry_run else (task_name,)
    result = run_poe(*run_args, project="cmds", env=env)
    assert result.code == 1
    assert result.capture == (
        f"Error: Task {task_name!r} resolved to an empty command line\n"
    )
    assert result.stdout == ""
    assert result.stderr == ""


@pytest.mark.parametrize("use_exec", [False, True])
@pytest.mark.parametrize("cmd", ["''", "'' arg"])
def test_cmd_resolving_to_empty_command(run_poe_subproc, temp_pyproject, cmd, use_exec):
    """
    A cmd whose first word is empty gives a clear error rather than crashing
    """
    project_path = temp_pyproject(
        f"""
        [tool.poe.tasks.empty-command]
        cmd = '''{cmd}'''
        use_exec = {str(use_exec).lower()}
        """
    )
    result = run_poe_subproc("empty-command", cwd=str(project_path))
    assert result.code == 1
    assert (
        result.capture == "Error: Task 'empty-command' resolved to an empty command\n"
    )
    assert result.stdout == ""
    assert "Traceback" not in result.stderr


@pytest.mark.parametrize(
    ("task_def", "expected_error"),
    [
        (
            'cmd = "poe_test_pwd"\ncwd = "${}"',
            "Error: Couldn't parse the cwd option of task 't'\n"
            "     | Bad substitution: ${}",
        ),
        (
            'cmd = "poe_test_echo hi"\ncapture_stdout = "${X:?e}"',
            "Error: Couldn't parse the capture_stdout option of task 't'\n"
            "     | Bad substitution: Unsupported operator ':?'",
        ),
        (
            'sequence = [{ cmd = "poe_test_pwd" }]\ncwd = "${X"',
            "Error: Couldn't parse the cwd option of task 't[0]'\n"
            "     | Unexpected end of input, expected closing '}' after '${'",
        ),
        (
            'ref = "target"\ncapture_stdout = "${X"\n'
            '[tool.poe.tasks.target]\ncmd = "poe_test_echo hi"',
            "Error: Couldn't parse the capture_stdout option of task 'target'\n"
            "     | Unexpected end of input, expected closing '}' after '${'",
        ),
    ],
    ids=["cwd", "capture_stdout", "inherited_cwd", "capture_stdout_via_ref"],
)
def test_invalid_template_in_option_is_reported(
    run_poe, temp_pyproject, task_def, expected_error
):
    project_path = temp_pyproject(f"""
        [tool.poe.tasks.t]
        {task_def}
        """)
    result = run_poe("t", cwd=project_path)
    assert result.code == 1
    assert expected_error in result.capture
    assert "Traceback" not in result.capture + result.stderr


def test_include_script_cwd_is_expanded(run_poe, tmp_path):
    """
    Unlike the project dir, an include_script cwd may reference variables
    """
    tmp_path.joinpath("sub-a").mkdir()
    tmp_path.joinpath("tasks.py").write_text(
        'def get():\n    return {"tasks": {"where": "poe_test_pwd"}}\n'
    )
    tmp_path.joinpath("pyproject.toml").write_text(
        "[tool.poe]\n"
        'include_script = [{ script = "tasks:get", cwd = "sub${SUFFIX}" }]\n'
    )
    result = run_poe("where", cwd=tmp_path, env={"SUFFIX": "-a"})
    assert result.stdout == f"{tmp_path / 'sub-a'}\n"


def test_project_path_with_dollar_is_not_expanded(run_poe, tmp_path):
    project_path = tmp_path / "p$HOME"
    project_path.mkdir()
    project_path.joinpath("pyproject.toml").write_text(
        '[tool.poe.tasks]\nt = "poe_test_pwd"\nseq = [{ cmd = "poe_test_pwd" }]\n'
    )
    result = run_poe("t", cwd=project_path)
    assert result.stdout == f"{project_path}\n"
    result = run_poe("seq", cwd=project_path)
    assert result.stdout == f"{project_path}\n"


@pytest.mark.parametrize(
    ("capture_stdout", "expected_path"),
    [
        ("missing_dir/out.txt", "missing_dir/out.txt"),
        ("existing_dir", "existing_dir"),
        ("${UNSET_CAPTURE_PATH:-}", ""),
    ],
    ids=["missing_dir", "existing_dir", "empty_default"],
)
def test_cmd_with_capture_stdout_to_unwritable_path(
    run_poe, temp_pyproject, capture_stdout, expected_path
):
    """
    A capture_stdout path that cannot be opened for writing gives a clear error
    """
    project_path = temp_pyproject(
        "[tool.poe.tasks.capture]\n"
        'cmd = "poe_test_echo hi"\n'
        f'capture_stdout = "{capture_stdout}"\n'
    )
    project_path.joinpath("existing_dir").mkdir()

    result = run_poe("capture", cwd=project_path)
    assert result.code == 1
    assert result.capture.startswith(
        "Poe <= poe_test_echo hi\n"
        "Error: Cannot open file "
        f"{str(project_path.joinpath(expected_path))!r} for capture_stdout"
    )
    assert result.stdout == ""
    assert result.stderr == ""
