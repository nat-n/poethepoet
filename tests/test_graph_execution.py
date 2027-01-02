import pytest


def test_call_attr_func(run_poe):
    result = run_poe("deep-graph-with-args", project="graphs")
    assert result.capture == (
        "Poe => poe_test_echo here we go...\n"
        "Poe => :\n"
        "Poe <= poe_test_echo about\n"
        "Poe <= poe_test_echo hello\n"
        "Poe => poe_test_echo Thinking about and\n"
        "Poe => poe_test_echo hello and hello\n"
    )
    assert result.stdout == ("here we go...\nThinking about and\nhello and hello\n")
    assert result.stderr == ""


def test_uses_dry_run(run_poe):
    result = run_poe("-d", "deep-graph-with-args", project="graphs")
    assert result.capture == (
        "Poe => poe_test_echo here we go...\n"
        "Poe => :\n"
        "Poe <= poe_test_echo about\n"
        "Poe <= poe_test_echo hello\n"
        "Poe ?? unresolved dependency task results via uses option for task 'think'\n"
        "Poe ?? unresolved dependency task results via uses option for task"
        " 'deep-graph-with-args'\n"
    )
    assert result.stdout == ""
    assert result.stderr == ""


def test_task_graph_in_sequence(run_poe):
    result = run_poe("ab", project="graphs")
    assert result.capture == (
        "Poe <= echo A1\n"
        "Poe <= echo A2\n"
        "Poe => 'a1: ' + ${a1} + ', a2: ' + ${a2}\n"
        "Poe => echo b\n"
    )
    assert result.stdout == ("a1: A1, a2: A2\nb\n")
    assert result.stderr == ""


def test_uses_private_var_filtered_from_subprocess(run_poe, is_windows):
    """Private vars introduced via uses stay private in downstream subprocess envs"""
    result = run_poe("uses_private_env", project="graphs")
    assert result.capture == (
        "Poe <= poe_test_echo hidden\n"
        "Poe <= poe_test_echo VISIBLE\n"
        "Poe <= poe_test_echo visible\n"
        "Poe => poe_test_env\n"
    )
    stdout_lower = result.stdout.lower()
    if not is_windows:
        assert "_secret=hidden" not in result.stdout
    assert "_public=visible" in stdout_lower
    assert "normal=visible" in stdout_lower
    assert result.stderr == ""


def test_uses_private_var_accessible_in_template(run_poe):
    """Private vars introduced via uses are still available for template resolution"""
    result = run_poe("uses_private_template", project="graphs")
    assert result.capture == (
        "Poe <= poe_test_echo hidden\n"
        "Poe <= poe_test_echo VISIBLE\n"
        "Poe <= poe_test_echo visible\n"
        "Poe => poe_test_echo hidden:VISIBLE:visible\n"
    )
    assert result.stdout == "hidden:VISIBLE:visible\n"
    assert result.stderr == ""


def test_uses_private_var_inherited_and_filtered(run_poe, is_windows):
    """Private vars introduced via uses stay private when inherited by subtasks"""
    result = run_poe("uses_private_inherited", project="graphs")
    assert result.capture == (
        "Poe <= poe_test_echo hidden\n"
        "Poe <= poe_test_echo VISIBLE\n"
        "Poe <= poe_test_echo visible\n"
        "Poe => poe_test_env\n"
    )
    stdout_lower = result.stdout.lower()
    if not is_windows:
        assert "_secret=hidden" not in result.stdout
    assert "_public=visible" in stdout_lower
    assert "normal=visible" in stdout_lower
    assert result.stderr == ""


def test_uses_private_var_inherited_can_be_remapped_public(run_poe, is_windows):
    """A child task can alias inherited private uses vars to public env vars via env"""
    result = run_poe("uses_private_remapped", project="graphs")
    assert result.capture == ("Poe <= poe_test_echo hidden\nPoe => poe_test_env\n")
    stdout_lower = result.stdout.lower()
    if not is_windows:
        assert "_secret=hidden" not in result.stdout
    assert "public=hidden" in stdout_lower
    assert result.stderr == ""


def test_uses_env_imports_multiple_vars(run_poe, is_windows):
    """uses_env parses a task's stdout as an env file, importing several vars"""
    result = run_poe("uses_env_basic", project="graphs")
    assert result.capture == (
        "Poe <= poe_test_echo_lines 'export AWS_KEY=abc123' "
        "AWS_SECRET=s3cr3t/xyz _token=hidden\n"
        "Poe => poe_test_env\n"
    )
    # The leading `export` is stripped and the slash in the value is preserved
    # (output is parsed as an env file, not whitespace-collapsed like uses)
    assert "AWS_KEY=abc123" in result.stdout
    assert "AWS_SECRET=s3cr3t/xyz" in result.stdout
    # The lowercase underscore-prefixed var stays private to the subprocess env
    if not is_windows:
        assert "_token=hidden" not in result.stdout
    assert result.stderr == ""


def test_uses_env_vars_available_in_template(run_poe):
    """Vars imported via uses_env are available for parameter expansion"""
    result = run_poe("uses_env_template", project="graphs")
    assert result.capture == (
        "Poe <= poe_test_echo_lines 'export AWS_KEY=abc123' "
        "AWS_SECRET=s3cr3t/xyz _token=hidden\n"
        "Poe => poe_test_echo abc123:s3cr3t/xyz:hidden\n"
    )
    assert result.stdout == "abc123:s3cr3t/xyz:hidden\n"
    assert result.stderr == ""


def test_uses_env_from_switch_task(run_poe):
    """
    A switch task's selected-case output is preserved as raw multiline text, so
    uses_env can parse every variable it emits rather than collapsing them onto
    a single line (which would fold all but the first var into one value).
    """
    result = run_poe("uses_env_from_switch", project="graphs")
    assert result.stdout == "abc:xyz\n"
    assert result.stderr == ""


def test_uses_env_multiple_tasks_later_wins(run_poe):
    """Multiple uses_env tasks merge in order; later entries override earlier ones"""
    result = run_poe("uses_env_multiple", project="graphs")
    assert result.capture == (
        "Poe <= poe_test_echo_lines 'export AWS_KEY=abc123' "
        "AWS_SECRET=s3cr3t/xyz _token=hidden\n"
        "Poe <= poe_test_echo_lines AWS_KEY=overridden EXTRA=more\n"
        "Poe => poe_test_echo overridden:s3cr3t/xyz:more\n"
    )
    assert result.stdout == "overridden:s3cr3t/xyz:more\n"
    assert result.stderr == ""


def test_uses_overrides_uses_env_on_collision(run_poe):
    """An explicit uses entry takes precedence over a uses_env import of the same var"""
    result = run_poe("uses_env_uses_precedence", project="graphs")
    assert result.capture == (
        "Poe <= poe_test_echo visible\n"
        "Poe <= poe_test_echo_lines 'export AWS_KEY=abc123' "
        "AWS_SECRET=s3cr3t/xyz _token=hidden\n"
        "Poe => poe_test_echo visible\n"
    )
    assert result.stdout == "visible\n"
    assert result.stderr == ""


def test_uses_env_empty_output_is_noop(run_poe):
    """A uses_env task that yields no assignments (comment only) runs cleanly"""
    result = run_poe("uses_env_empty", project="graphs")
    assert result.capture == (
        "Poe <= poe_test_echo_lines '# just a comment'\nPoe => poe_test_echo done\n"
    )
    assert result.stdout == "done\n"
    assert result.stderr == ""


def test_uses_env_output_supports_parameter_expansion(run_poe):
    """
    ${VAR} in a uses_env task's output is expanded as an env file against the
    accumulating task env - here referencing a var from an earlier uses_env entry.
    """
    result = run_poe("uses_env_expansion", project="graphs")
    assert result.capture == (
        "Poe <= poe_test_echo_lines BASE=hello\n"
        "Poe <= poe_test_echo_lines 'GREETING=${BASE}_world'\n"
        "Poe => poe_test_echo hello_world\n"
    )
    assert result.stdout == "hello_world\n"
    assert result.stderr == ""


def test_uses_env_passes_args_with_parameter_expansion(run_poe):
    """
    A uses_env invocation accepts arguments and parameter expansion: the host's
    own arg is expanded into the invocation and passed on to the producer task.
    """
    result = run_poe("uses_env_with_args", "--profile", "prod", project="graphs")
    assert result.capture == (
        "Poe <= poe_test_echo_lines TOKEN=prod-secret\n"
        "Poe => poe_test_echo prod-secret\n"
    )
    assert result.stdout == "prod-secret\n"
    assert result.stderr == ""


def test_uses_env_args_fall_back_to_defaults(run_poe):
    """When the host arg is unset, the producer's arg default applies"""
    result = run_poe("uses_env_with_args", project="graphs")
    assert result.capture == (
        "Poe <= poe_test_echo_lines TOKEN=dev-secret\nPoe => poe_test_echo dev-secret\n"
    )
    assert result.stdout == "dev-secret\n"
    assert result.stderr == ""


def test_uses_env_vars_available_to_task_env(run_poe):
    """
    uses_env vars are applied before the task's own env, so an env entry can
    reference (and extend) a variable provided via uses_env.
    """
    result = run_poe("uses_env_referenced_in_task_env", project="graphs")
    assert result.capture == (
        "Poe <= poe_test_echo_lines _secret=s3kr3t\n"
        "Poe => poe_test_echo prefix-s3kr3t\n"
    )
    assert result.stdout == "prefix-s3kr3t\n"
    assert result.stderr == ""


def test_uses_env_unparseable_output_reports_clean_error(run_poe):
    """Output that isn't valid env file syntax yields a clear error, not a traceback"""
    result = run_poe("uses_env_unparseable", project="graphs")
    assert result.code == 1
    assert (
        "Could not parse the output of uses_env task '_unparseable_out' as an "
        "env file: Expected '=' after variable name 'this'"
    ) in result.capture
    assert result.stdout == ""


@pytest.mark.parametrize("io_encoding", ["", "ascii", "utf-8:strict"])
def test_uses_undecodable_output_reports_clean_error(
    temp_pyproject, run_poe, io_encoding
):
    project_path = temp_pyproject("""
        [tool.poe.tasks.binary]
        shell = "import sys; sys.stdout.buffer.write(bytes([255, 254]))"
        interpreter = "python"

        [tool.poe.tasks.consumer]
        cmd = "poe_test_echo ${VALUE}"
        uses = { VALUE = "binary" }

        [tool.poe.tasks.r]
        ref = "consumer"
        """)
    for task_name in ("consumer", "r"):
        result = run_poe(
            task_name, cwd=project_path, env={"PYTHONIOENCODING": io_encoding}
        )
        assert result.code == 1
        assert result.capture.endswith(
            "Error: Output of task 'binary' could not be decoded as UTF-8 text "
            "(invalid start byte at byte 0)\n"
        )
        assert result.stdout == ""


def test_uses_env_dry_run(run_poe):
    """In a dry run uses_env dependencies are reported as unresolved"""
    result = run_poe("-d", "uses_env_basic", project="graphs")
    assert result.capture == (
        "Poe <= poe_test_echo_lines 'export AWS_KEY=abc123' "
        "AWS_SECRET=s3cr3t/xyz _token=hidden\n"
        "Poe ?? unresolved dependency task results via uses_env option for task"
        " 'uses_env_basic'\n"
    )
    assert result.stdout == ""
    assert result.stderr == ""


def test_uses_env_error_on_unknown_task(temp_pyproject, run_poe):
    project_path = temp_pyproject("""
        [tool.poe.tasks.consumer]
        cmd = "poe_test_echo hi"
        uses_env = "nope"
        """)
    result = run_poe("consumer", cwd=project_path)
    assert "Error: Invalid task 'consumer'" in result.capture
    assert (
        "'uses_env' option includes reference to unknown task: 'nope'"
    ) in result.capture
    assert result.stdout == ""


def test_uses_env_error_on_capture_stdout_task(temp_pyproject, run_poe):
    project_path = temp_pyproject("""
        [tool.poe.tasks._producer]
        cmd = "poe_test_echo hi"
        capture_stdout = "out.txt"

        [tool.poe.tasks.consumer]
        cmd = "poe_test_echo hi"
        uses_env = "_producer"
        """)
    result = run_poe("consumer", cwd=project_path)
    assert "Error: Invalid task 'consumer'" in result.capture
    assert (
        "'uses_env' option references task with 'capture_stdout' option set: "
        "'_producer'"
    ) in result.capture
    assert result.stdout == ""


def test_uses_env_error_on_use_exec_task(temp_pyproject, run_poe):
    project_path = temp_pyproject("""
        [tool.poe.tasks._producer]
        cmd = "poe_test_echo hi"
        use_exec = true

        [tool.poe.tasks.consumer]
        cmd = "poe_test_echo hi"
        uses_env = "_producer"
        """)
    result = run_poe("consumer", cwd=project_path)
    assert "Error: Invalid task 'consumer'" in result.capture
    assert (
        "'uses_env' option references task with 'use_exec' set to true: '_producer'"
    ) in result.capture
    assert result.stdout == ""


def test_uses_env_also_a_dep(run_poe):
    """
    A task referenced by both deps and uses_env is captured for the uses_env
    consumer even though the deps reference alone would leave it uncaptured.
    """
    result = run_poe("uses_env_also_a_dep", project="graphs")
    assert result.stderr == ""
    # The uses_env import resolves (SECRET is set), rather than raising
    assert "Got: s3cr3t" in result.stdout


def test_uses_error_on_sequence_task(temp_pyproject, run_poe):
    """
    Referencing a sequence task via uses is rejected with a curated config
    error at validation time, not an unhandled AssertionError at runtime.
    """
    project_path = temp_pyproject("""
        [tool.poe.tasks._seq]
        sequence = [{ cmd = "poe_test_echo A" }, { cmd = "poe_test_echo B" }]

        [tool.poe.tasks.consumer]
        cmd = "poe_test_echo hi"
        uses = { X = "_seq" }
        """)
    result = run_poe("consumer", cwd=project_path)
    assert "Error: Invalid task 'consumer'" in result.capture
    assert (
        "'uses' option references task that does not support output capture: '_seq'"
    ) in result.capture
    assert result.stdout == ""


def test_uses_env_error_on_sequence_task(temp_pyproject, run_poe):
    """
    Referencing a sequence task via uses_env is rejected with a curated config
    error at validation time, not an unhandled AssertionError at runtime.
    """
    project_path = temp_pyproject("""
        [tool.poe.tasks._seq]
        sequence = [{ cmd = "poe_test_echo A" }, { cmd = "poe_test_echo B" }]

        [tool.poe.tasks.consumer]
        cmd = "poe_test_echo hi"
        uses_env = "_seq"
        """)
    result = run_poe("consumer", cwd=project_path)
    assert "Error: Invalid task 'consumer'" in result.capture
    assert (
        "'uses_env' option references task that does not support output capture: '_seq'"
    ) in result.capture
    assert result.stdout == ""


def test_uses_env_error_on_parallel_task(temp_pyproject, run_poe):
    """
    Referencing a parallel task via uses_env is likewise rejected with a curated
    config error rather than an unhandled AssertionError.
    """
    project_path = temp_pyproject("""
        [tool.poe.tasks._par]
        parallel = [{ cmd = "poe_test_echo A" }, { cmd = "poe_test_echo B" }]

        [tool.poe.tasks.consumer]
        cmd = "poe_test_echo hi"
        uses_env = "_par"
        """)
    result = run_poe("consumer", cwd=project_path)
    assert "Error: Invalid task 'consumer'" in result.capture
    assert (
        "'uses_env' option references task that does not support output capture: '_par'"
    ) in result.capture
    assert result.stdout == ""


def test_uses_env_via_ref_to_sequence_rejected(temp_pyproject, run_poe):
    """
    A ref forwards capture to its target, so uses_env referencing a ref that
    points at a sequence is rejected at config time via the recursive
    accepts_option check (rather than tracebacking at runtime).
    """
    project_path = temp_pyproject("""
        [tool.poe.tasks._seq]
        sequence = [{ cmd = "poe_test_echo A" }, { cmd = "poe_test_echo B" }]

        [tool.poe.tasks._myref]
        ref = "_seq"

        [tool.poe.tasks.consumer]
        cmd = "poe_test_echo hi"
        uses_env = "_myref"
        """)
    result = run_poe("consumer", cwd=project_path)
    assert "Error: Invalid task 'consumer'" in result.capture
    assert (
        "'uses_env' option references task that does not support output capture:"
        " '_myref'"
    ) in result.capture
    assert result.stdout == ""


def test_uses_env_via_switch_with_sequence_case_rejected(temp_pyproject, run_poe):
    """
    A switch forwards capture to the selected case, so uses_env referencing a
    switch with a non-capturable (sequence) case is rejected at config time.
    """
    project_path = temp_pyproject("""
        [tool.poe.tasks.consumer]
        cmd = "poe_test_echo hi"
        uses_env = "_sw"

        [tool.poe.tasks._sw]
        control.expr = "1"

          [[tool.poe.tasks._sw.switch]]
          case = "1"
          sequence = [{ cmd = "poe_test_echo A" }]
        """)
    result = run_poe("consumer", cwd=project_path)
    assert "Error: Invalid task 'consumer'" in result.capture
    assert (
        "'uses_env' option references task that does not support output capture: '_sw'"
    ) in result.capture
    assert result.stdout == ""


@pytest.mark.parametrize(
    ("tasks_config", "expected_cycle"),
    [
        (
            """
            [tool.poe.tasks.a]
            cmd = "poe_test_echo a"
            deps = ["b"]

            [tool.poe.tasks.b]
            cmd = "poe_test_echo b"
            deps = ["a"]
            """,
            "a -> b -> a",
        ),
        (
            """
            [tool.poe.tasks.a]
            cmd = "poe_test_echo a"
            deps = ["a"]
            """,
            "a -> a",
        ),
        (
            """
            [tool.poe.tasks.a]
            cmd = "poe_test_echo a"
            uses = { B = "b" }

            [tool.poe.tasks.b]
            cmd = "poe_test_echo b"
            deps = ["c --flag"]

            [tool.poe.tasks.c]
            cmd = "poe_test_echo c"
            deps = ["a"]
            args = [{ name = "flag", type = "boolean" }]
            """,
            "a -> b -> c -> a",
        ),
        (
            # Each repetition has a different invocation, so this recursed without
            # limit when cycles were detected by invocation rather than task name
            """
            [tool.poe.tasks.a]
            cmd = "poe_test_echo a"
            deps = ["a --level ${level}x"]
            args = [{ name = "level", default = "x" }]
            """,
            "a -> a",
        ),
        (
            """
            [tool.poe.tasks.a]
            cmd = "poe_test_echo a"
            uses_env = "b"

            [tool.poe.tasks.b]
            cmd = "poe_test_echo b"
            uses_env = "a"
            """,
            "a -> b -> a",
        ),
    ],
    ids=[
        "two_tasks",
        "self_dependency",
        "via_uses_and_args",
        "changing_args",
        "via_uses_env",
    ],
)
def test_cyclic_deps_are_rejected(
    temp_pyproject, run_poe, tasks_config, expected_cycle
):
    project_path = temp_pyproject(tasks_config)
    result = run_poe("a", cwd=project_path)
    assert result.code == 1
    assert (
        f"Error: Cyclic task dependency detected: {expected_cycle}\n"
    ) in result.capture
    assert result.stdout == ""


def test_cyclic_deps_error_excludes_tasks_leading_into_the_cycle(
    temp_pyproject, run_poe
):
    project_path = temp_pyproject("""
        [tool.poe.tasks.start]
        cmd = "poe_test_echo start"
        deps = ["a"]

        [tool.poe.tasks.a]
        cmd = "poe_test_echo a"
        deps = ["b"]

        [tool.poe.tasks.b]
        cmd = "poe_test_echo b"
        deps = ["c"]

        [tool.poe.tasks.c]
        cmd = "poe_test_echo c"
        deps = ["a"]
        """)
    result = run_poe("start", cwd=project_path)
    assert result.code == 1
    assert "Error: Cyclic task dependency detected: a -> b -> c -> a\n" in (
        result.capture
    )
    assert result.stdout == ""


def test_shared_dep_is_not_a_cycle(temp_pyproject, run_poe):
    project_path = temp_pyproject("""
        [tool.poe.tasks.a]
        cmd = "poe_test_echo a"
        deps = ["b", "c"]

        [tool.poe.tasks.b]
        cmd = "poe_test_echo b"
        deps = ["d"]

        [tool.poe.tasks.c]
        cmd = "poe_test_echo c"
        deps = ["d"]

        [tool.poe.tasks.d]
        cmd = "poe_test_echo d"
        """)
    result = run_poe("a", cwd=project_path)
    assert result.code == 0, result.capture
    assert result.stdout == "d\nb\nc\na\n"


def test_task_reused_with_different_args_is_not_a_cycle(temp_pyproject, run_poe):
    project_path = temp_pyproject("""
        [tool.poe.tasks.say]
        cmd = "poe_test_echo ${word}"
        args = [{ name = "word", positional = true }]

        [tool.poe.tasks.left]
        cmd = "poe_test_echo left"
        deps = ["say one", "say two"]

        [tool.poe.tasks.right]
        cmd = "poe_test_echo right"
        deps = ["say one", "say three"]

        [tool.poe.tasks.top]
        cmd = "poe_test_echo top"
        deps = ["left", "right"]
        """)
    result = run_poe("top", cwd=project_path)
    assert result.code == 0, result.capture
    assert sorted(result.stdout.splitlines()) == sorted(
        ["one", "two", "three", "left", "right", "top"]
    )
    assert result.stdout.endswith("top\n")


def test_uses_does_not_wait_for_output_held_open_by_a_detached_process(
    run_poe, temp_pyproject, output_holder_pid_file
):
    """
    A process that a task started outside its process group can hold the task's
    output open after it exits, which poe stops waiting on once the output goes quiet.
    """
    import time

    pid_file = str(output_holder_pid_file).replace("\\", "/")
    project_path = temp_pyproject(f"""
        [tool.poe.tasks._load]
        cmd = "poe_test_hold_output {pid_file} 30000"

        [tool.poe.tasks.consumer]
        cmd = "poe_test_echo value=${{VALUE}}"
        uses = {{ VALUE = "_load" }}
        """)

    start_time = time.monotonic()
    result = run_poe("consumer", cwd=project_path)

    # Far less than the detached process holds the output open for
    assert time.monotonic() - start_time < 20
    assert result.code == 0, result.capture
    assert result.stdout == "value=started\n"


@pytest.fixture
def env_precedence_project(temp_pyproject):
    """
    A project to pin the layering of a task's env, parent env < envfile <
    uses_env/uses < env < args: which source wins when two set the same variable, and
    which sources uses_env output can reference
    """
    project_path = temp_pyproject("""
        [tool.poe]
        env = { BUCKET = "from_global" }

        [tool.poe.tasks._bucket]
        cmd = "poe_test_echo from_uses"

        [tool.poe.tasks._bucket_env]
        cmd = "poe_test_echo_lines BUCKET=from_uses_env"

        [tool.poe.tasks.global_vs_uses]
        cmd  = "poe_test_echo ${BUCKET}"
        uses = { BUCKET = "_bucket" }

        [tool.poe.tasks.envfile_vs_uses]
        cmd     = "poe_test_echo ${BUCKET}"
        envfile = "task.env"
        uses    = { BUCKET = "_bucket" }

        [tool.poe.tasks.envfile_vs_uses_env]
        cmd      = "poe_test_echo ${BUCKET}"
        envfile  = "task.env"
        uses_env = "_bucket_env"

        [tool.poe.tasks.env_vs_uses]
        cmd  = "poe_test_echo ${BUCKET}"
        env  = { BUCKET = "from_env" }
        uses = { BUCKET = "_bucket" }

        [tool.poe.tasks.env_default_vs_uses]
        cmd  = "poe_test_echo ${BUCKET}"
        env  = { BUCKET.default = "from_env_default" }
        uses = { BUCKET = "_bucket" }

        [tool.poe.tasks.env_templates_uses]
        cmd  = "poe_test_echo ${URL}"
        env  = { URL = "s3://${_bucket}" }
        uses = { _bucket = "_bucket" }

        [tool.poe.tasks.arg_vs_env]
        cmd  = "poe_test_echo ${BUCKET}"
        env  = { BUCKET = "from_env" }
        args = [{ name = "BUCKET", options = ["--bucket"] }]

        [tool.poe.tasks.envfile_vs_uses_in_sequence]
        envfile  = "task.env"
        uses     = { BUCKET = "_bucket" }
        sequence = [{ cmd = "poe_test_echo ${BUCKET}" }]

        [tool.poe.tasks._echo_bucket]
        cmd = "poe_test_echo ${BUCKET}"

        [tool.poe.tasks.envfile_vs_uses_in_ref]
        ref     = "_echo_bucket"
        envfile = "task.env"
        uses    = { BUCKET = "_bucket" }

        [tool.poe.tasks.envfile_vs_uses_in_switch]
        control = "poe_test_echo any"
        switch  = [{ cmd = "poe_test_echo ${BUCKET}" }]
        envfile = "task.env"
        uses    = { BUCKET = "_bucket" }

        [tool.poe.tasks.envfile_cannot_template_uses]
        cmd     = "poe_test_echo ${URL}"
        envfile = "template.env"
        uses    = { _bucket = "_bucket" }

        [tool.poe.tasks._emit_first]
        cmd = "poe_test_echo_lines FIRST=from_first_uses_env"

        # Escaped so the output holds literal ${VAR} refs for uses_env to expand
        [tool.poe.tasks._emit_refs]
        cmd = 'poe_test_echo_lines "REFS=\\${BUCKET}|\\${FIRST}|\\${TASK_ENV}|\\${ARG}"'

        [tool.poe.tasks.uses_env_sees_layers_below]
        cmd      = "poe_test_echo ${REFS}"
        uses_env = ["_emit_first", "_emit_refs"]
        env      = { TASK_ENV = "from_env" }
        args     = [{ name = "ARG", default = "from_arg" }]

        [tool.poe.tasks.uses_env_sees_envfile]
        cmd      = "poe_test_echo ${REFS}"
        envfile  = "task.env"
        uses_env = "_emit_refs"

        [tool.poe.tasks.uses_env_sees_parent_env]
        env      = { BUCKET = "from_parent" }
        sequence = ["_echo_refs"]

        [tool.poe.tasks._echo_refs]
        cmd      = "poe_test_echo ${REFS}"
        uses_env = "_emit_refs"

        [tool.poe.tasks._echo_refs_with_other_envfile]
        cmd      = "poe_test_echo ${REFS}"
        envfile  = "other.env"
        uses_env = "_emit_refs"

        [tool.poe.tasks.uses_env_sees_earlier_entries_over_global]
        cmd      = "poe_test_echo ${REFS}"
        uses_env = ["_bucket_env", "_emit_refs"]

        [tool.poe.tasks.envfile_path_cannot_template_uses]
        cmd     = "poe_test_echo ${BUCKET}"
        envfile = { optional = "${_name}.env" }
        uses    = { _name = "_bucket" }

        [tool.poe.tasks._literal_ref]
        cmd = 'poe_test_echo "\\${BUCKET}"'

        [tool.poe.tasks.uses_value_not_templated]
        cmd  = "poe_test_echo ${VAL}"
        uses = { VAL = "_literal_ref" }

        [tool.poe.tasks.arg_vs_uses]
        cmd  = "poe_test_echo ${BUCKET}"
        uses = { BUCKET = "_bucket" }
        args = [{ name = "BUCKET", options = ["--bucket"] }]

        [tool.poe.tasks.arg_vs_uses_env]
        cmd      = "poe_test_echo ${BUCKET}"
        uses_env = "_bucket_env"
        args     = [{ name = "BUCKET", options = ["--bucket"] }]

        [tool.poe.tasks.uses_env_output_per_consumer]
        cmd  = "poe_test_echo done"
        deps = ["uses_env_sees_envfile", "_echo_refs_with_other_envfile"]
        """)
    (project_path / "task.env").write_text("BUCKET=from_envfile\n")
    (project_path / "template.env").write_text("URL=s3://${_bucket}\n")
    (project_path / "other.env").write_text("BUCKET=from_other_envfile\n")
    (project_path / "from_uses.env").write_text("BUCKET=from_uses_named_envfile\n")
    return project_path


@pytest.mark.parametrize(
    ("task_name", "expected"),
    [
        ("global_vs_uses", "from_uses"),
        ("envfile_vs_uses", "from_uses"),
        ("envfile_vs_uses_env", "from_uses_env"),
        ("env_vs_uses", "from_env"),
        ("env_default_vs_uses", "from_uses"),
        ("env_templates_uses", "s3://from_uses"),
        ("envfile_vs_uses_in_sequence", "from_uses"),
        ("envfile_vs_uses_in_ref", "from_uses"),
        ("envfile_vs_uses_in_switch", "from_uses"),
        # The envfile is loaded before uses values are set, so can't reference them
        ("envfile_cannot_template_uses", "s3://"),
        # uses_env output can reference the layers below it but not those above it
        ("uses_env_sees_layers_below", "from_global|from_first_uses_env||"),
        ("uses_env_sees_envfile", "from_envfile|||"),
        ("uses_env_sees_parent_env", "from_parent|||"),
        ("uses_env_sees_earlier_entries_over_global", "from_uses_env|||"),
        ("envfile_path_cannot_template_uses", "from_global"),
        # uses values are taken as is, not templated
        ("uses_value_not_templated", "${BUCKET}"),
    ],
)
def test_task_env_precedence(run_poe, env_precedence_project, task_name, expected):
    """
    A task's uses and uses_env values override its envfile and the parent env, and
    its env overrides (and can template) them in turn. uses_env output can reference
    only the sources below it.
    """
    result = run_poe(task_name, cwd=env_precedence_project)
    assert result.code == 0, result.capture
    assert result.stdout == f"{expected}\n"
    assert result.stderr == ""


@pytest.mark.parametrize("task_name", ["arg_vs_env", "arg_vs_uses", "arg_vs_uses_env"])
def test_task_args_override_task_env(run_poe, env_precedence_project, task_name):
    """
    A task's args override its env, and its uses and uses_env values
    """
    result = run_poe(task_name, "--bucket", "from_arg", cwd=env_precedence_project)
    assert result.code == 0, result.capture
    assert result.stdout == "from_arg\n"
    assert result.stderr == ""


def test_uses_env_output_is_expanded_for_each_consumer(run_poe, env_precedence_project):
    """
    Within one task graph a uses_env task's output is captured once, but expanded
    against the env of each task that uses it
    """
    result = run_poe("uses_env_output_per_consumer", cwd=env_precedence_project)
    assert result.code == 0, result.capture
    assert sorted(result.stdout.splitlines()) == [
        "done",
        "from_envfile|||",
        "from_other_envfile|||",
    ]
    assert result.capture.count("Poe <= poe_test_echo_lines") == 1
    assert result.stderr == ""


def test_uses_does_not_read_stale_output_from_earlier_run(temp_pyproject, run_poe):
    """
    A consumer that runs again gets empty output when its dependency fails to produce
    output on the second run, rather than reading the output from the first run
    """
    project_path = temp_pyproject("""
        [tool.poe.tasks.all]
        sequence = ["consumer", "cleanup", "consumer"]

        [tool.poe.tasks.cleanup]
        script = "shutil:rmtree('work')"

        [tool.poe.tasks.consumer]
        cmd = "poe_test_echo got:${VALUE}"
        uses = { VALUE = "dep" }

        [tool.poe.tasks.dep]
        ref = "once_wrapper"
        ignore_fail = true

        [tool.poe.tasks.once_wrapper]
        cmd = "poe_test_echo fresh"
        deps = ["once"]

        [tool.poe.tasks.once]
        cmd = "poe_test_echo ok"
        cwd = "work"
        """)
    (project_path / "work").mkdir()
    result = run_poe("all", cwd=project_path)
    assert result.code == 0, result.capture
    assert result.stdout == "ok\ngot:fresh\ngot:\n"


def test_uses_env_does_not_read_stale_output_from_earlier_run(temp_pyproject, run_poe):
    """
    A uses_env consumer that runs again does not inherit env vars parsed from an
    earlier run's output when its dependency fails to produce output on the second run
    """
    project_path = temp_pyproject("""
        [tool.poe.tasks.all]
        sequence = ["consumer", "cleanup", "consumer"]

        [tool.poe.tasks.cleanup]
        script = "shutil:rmtree('work')"

        [tool.poe.tasks.consumer]
        expr = "'got:' + os.environ.get('FRESH_VAL', '')"
        imports = ["os"]
        uses_env = "dep"

        [tool.poe.tasks.dep]
        ref = "once_wrapper"
        ignore_fail = true

        [tool.poe.tasks.once_wrapper]
        cmd = "poe_test_echo FRESH_VAL=yes"
        deps = ["once"]

        [tool.poe.tasks.once]
        cmd = "poe_test_echo ok"
        cwd = "work"
        """)
    (project_path / "work").mkdir()
    result = run_poe("all", cwd=project_path)
    assert result.code == 0, result.capture
    assert result.stdout == "ok\ngot:yes\ngot:\n"


def test_uses_env_handles_empty_output_from_missing_dep(temp_pyproject, run_poe):
    """
    uses_env treats a dependency that saved no output as empty rather than failing
    """
    project_path = temp_pyproject("""
        [tool.poe.tasks.missing]
        cmd = "no_such_executable_for_poe_tests"

        [tool.poe.tasks.dep]
        ref = "missing"
        ignore_fail = true

        [tool.poe.tasks.consumer]
        expr = "'got:' + os.environ.get('MISSING_VAL', '')"
        imports = ["os"]
        uses_env = "dep"
        """)
    result = run_poe("consumer", cwd=project_path)
    assert result.code == 0, result.capture
    assert result.stdout == "got:\n"


def test_uses_of_a_task_that_is_also_a_plain_dep_with_deps(temp_pyproject, run_poe):
    """
    A task that is both a plain dep and a uses source appears twice in the graph,
    once captured and once not. It runs once for each, even when it has deps.
    """
    project_path = temp_pyproject("""
        [tool.poe.tasks.pre]
        cmd = "poe_test_echo pre"

        [tool.poe.tasks.dep]
        cmd = "poe_test_echo value"
        deps = ["pre"]

        [tool.poe.tasks.consumer]
        cmd = "poe_test_echo got ${VALUE}"
        deps = ["dep"]
        uses = { VALUE = "dep" }
        """)
    result = run_poe("consumer", cwd=project_path)
    assert result.code == 0, result.capture
    assert result.stdout == "pre\nvalue\ngot value\n"


@pytest.mark.asyncio
async def test_get_dependency_values_raises_for_missing_dep():
    """
    A uses or uses_env dependency missing from dependency_runs raises ExecutionError
    instead of silently evaluating to an empty string.
    """
    import asyncio

    from poethepoet.config import PoeConfig
    from poethepoet.context import RunContext
    from poethepoet.exceptions import ExecutionError
    from poethepoet.io import PoeIO
    from poethepoet.ui import PoeUi

    context = RunContext(
        config=PoeConfig(),
        ui=PoeUi(io=PoeIO.get_default_io()),
        env={},
        dry=False,
        poe_active=None,
        loop=asyncio.get_running_loop(),
    )
    with pytest.raises(
        ExecutionError,
        match="No captured output from task 'missing' for task 'consumer'",
    ):
        context._get_dependency_values(
            {"VALUE": ("missing",)},
            [],
            {},
            {},
            task_name="consumer",
        )
    with pytest.raises(
        ExecutionError,
        match="No captured output from task 'missing_env' for task 'consumer'",
    ):
        context._get_dependency_values(
            {},
            [("missing_env",)],
            {},
            {},
            task_name="consumer",
        )
