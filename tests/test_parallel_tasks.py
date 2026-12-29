# ruff: noqa: E501
from collections.abc import Sequence

import pytest

BUFFER_LIMIT_OVERRIDE = 64
BUFFER_LIMIT_OVERRIDE_ENV = {"POE_BUFFERED_STDOUT_LIMIT": str(BUFFER_LIMIT_OVERRIDE)}


def format_parallel_prefix(task_name: str, prefix_max: int = 16) -> str:
    if len(task_name) > prefix_max:
        task_name = task_name[: prefix_max - 1] + "…"
    return f"{task_name} | "


# A module for subtasks that synchronise with each other, or with the test, through files
# in the project directory, so that tests don't depend on how long anything takes.
# Waiting gives up eventually, so that a regression fails the test rather than hang it.
STEPS_MODULE = """
import sys, time
from pathlib import Path

def run(*steps):
    for step in steps:
        action, _, value = step.partition(" ")
        if action == "print":
            print(value, flush=True)
        elif action == "write":
            print(value, end="", flush=True)
        elif action == "signal":
            Path(value).touch()
        elif action == "exit":
            sys.exit(int(value))
        elif action == "wait":
            deadline = time.monotonic() + 20
            while not Path(value).exists():
                if time.monotonic() > deadline:
                    sys.exit(f"Gave up waiting for {value}")
                time.sleep(0.01)
        else:
            sys.exit(f"Unknown step: {step}")
"""


@pytest.fixture
def steps_project(temp_pyproject):
    """
    Return a function that creates a project whose tasks can run a series of steps, e.g.
    script = "steps:run('print hello', 'signal ready', 'wait go', 'exit 1')"
    """

    def steps_project(project_tmpl: str):
        project_path = temp_pyproject(project_tmpl)
        (project_path / "steps.py").write_text(STEPS_MODULE)
        return project_path

    return steps_project


def test_parallel_task_parallelism(run_poe_subproc_handle, steps_project):
    """
    Subtasks run at the same time, and each line of their output is forwarded as soon as
    it's printed. Each subtask only prints when told to, which could never happen in this
    order if they were run one after another.
    """
    subtasks = [
        f"""{{ script = "steps:run('wait go-{index}', 'print {index}')" }}"""
        for index in range(5)
    ]
    project_path = steps_project(f"""
        [tool.poe.tasks.para]
        parallel = [{", ".join(subtasks)}]
        """)

    handle = run_poe_subproc_handle("--ansi", "para", cwd=str(project_path))
    lines = []
    for index in (1, 4, 3, 0, 2):
        (project_path / f"go-{index}").touch()
        lines.append(handle.process.stdout.readline().decode().rstrip())

    assert lines == [
        "\x1b[32mpara[1]\x1b[0m | 1",
        "\x1b[35mpara[4]\x1b[0m | 4",
        "\x1b[34mpara[3]\x1b[0m | 3",
        "\x1b[31mpara[0]\x1b[0m | 0",
        "\x1b[33mpara[2]\x1b[0m | 2",
    ]
    assert handle.result().code == 0


def test_parallel_task_with_redirected_outputs(run_poe, tests_temp_dir):
    result = run_poe("parallel_with_stdout_capture", project="parallel")

    assert result.capture_lines == [
        "Poe => poe_test_echo '1 going to stdout 1'",
        "Poe <= poe_test_echo '2 going to file'",
        "Poe <= poe_test_echo '3 going to the void'",
        "Poe => poe_test_echo '4 going to stdout 4'",
    ]
    assert sorted(result.output_lines) == [
        "parallel_with_s… | 1 going to stdout 1",
        "parallel_with_s… | 4 going to stdout 4",
    ]
    with tests_temp_dir.joinpath("captured2.txt").open("r") as f:
        assert f.read() == "2 going to file\n"


def test_parallel_task_buffered_output_mode(run_poe_subproc_handle, steps_project):
    """
    The output of a subtask is held back until it finishes, so the output of a subtask
    that finishes first comes first, even if the other one started printing before it
    """
    project_path = steps_project("""
        [tool.poe.tasks.buffered]
        parallel = [
          { script = "steps:run('print slow-1', 'signal started', 'wait go', 'print slow-2')" },
          { script = "steps:run('wait started', 'print fast-1', 'print fast-2')" },
        ]
        output_mode = "buffer"
        """)

    handle = run_poe_subproc_handle("buffered", cwd=str(project_path))
    stdout = handle.process.stdout
    first_lines = [stdout.readline().decode().rstrip() for _ in range(2)]
    (project_path / "go").touch()

    assert first_lines == ["buffered[1] | fast-1", "buffered[1] | fast-2"]
    assert stdout.read().decode().splitlines() == [
        "buffered[0] | slow-1",
        "buffered[0] | slow-2",
    ]


def test_parallel_task_buffered_output_flushes_on_failure(
    run_poe_subproc, temp_pyproject
):
    # A non-zero exit must not swallow buffered output. Here the flush is reached
    # via the failing subtask's own stdout EOF (the async-for ends, then the
    # finally flushes) — distinct from the cancellation test, where a sibling's
    # buffer is flushed mid-stream as the group is torn down.
    project_path = temp_pyproject("""
            [tool.poe.tasks.buffered_failure]
            parallel = [
              { shell = "import sys; print('before-fail'); sys.exit(3)", interpreter = "python" },
            ]
            output_mode = "buffer"
        """)

    result = run_poe_subproc("buffered_failure", cwd=project_path)

    assert (
        result.stdout == f"{format_parallel_prefix('buffered_failure[0]')}before-fail\n"
    )
    assert result.capture_lines == [
        "Poe => import sys; print('before-fail'); sys.exit(3)",
        "Warning: Parallel subtask 'buffered_failure[0]' failed with non-zero exit status",
        "Error: Parallel task 'buffered_failure' aborted after failed subtask 'buffered_failure[0]'",
    ]
    assert result.code == 3


def test_parallel_task_buffered_output_flushes_on_cancellation(run_poe, steps_project):
    # One subtask buffers a line then blocks; a sibling fails, aborting the group,
    # which stops the blocked subtask. Its already-buffered output must still be
    # flushed (the "or is cancelled" promise), rather than being swallowed.
    project_path = steps_project("""
        [tool.poe.tasks.cancelled]
        parallel = [
          { script = "steps:run('print cancelled-output', 'signal printed', 'wait forever')" },
          { script = "steps:run('wait printed', 'exit 7')" },
        ]
        output_mode = "buffer"
        """)

    result = run_poe("cancelled", cwd=project_path)

    assert result.stdout == "cancelled[0] | cancelled-output\n"
    assert result.code == 7
    # The abort is attributed to the failing sibling [1], not the cancelled [0].
    assert result.capture_lines[-2:] == [
        "Warning: Parallel subtask 'cancelled[1]' failed with non-zero exit status",
        "Error: Parallel task 'cancelled' aborted after failed subtask 'cancelled[1]'",
    ]


def test_parallel_task_buffered_output_flushes_large_buffers_by_line(
    run_poe_subproc_handle, steps_project
):
    line_size = 40
    project_path = steps_project(f"""
        [tool.poe.tasks.large]
        parallel = [
          {{ script = "steps:run('print ' + 'A' * {line_size}, 'print ' + 'B' * {line_size}, 'wait go', 'print ' + 'C' * {line_size})" }},
        ]
        output_mode = "buffer"
        """)

    handle = run_poe_subproc_handle(
        "large", cwd=str(project_path), env=BUFFER_LIMIT_OVERRIDE_ENV
    )
    stdout = handle.process.stdout
    # The first lines are flushed once the buffer crosses the limit, before the task
    # finishes, which it can only do once it's told to go on.
    first_lines = [stdout.readline().decode().rstrip() for _ in range(2)]
    (project_path / "go").touch()

    assert first_lines == [
        f"large[0] | {'A' * line_size}",
        f"large[0] | {'B' * line_size}",
    ]
    assert stdout.read().decode().splitlines() == [f"large[0] | {'C' * line_size}"]


def test_parallel_task_buffered_long_complete_line_emitted_whole(
    run_poe_subproc, temp_pyproject
):
    # A complete line is emitted whole with a single prefix even when longer than
    # the buffer limit: it is already fully buffered, so wrapping it would save no
    # memory. Only an incomplete (newline-less) line at the limit is wrapped.
    # line_size is kept well under the read size so the line arrives in a single
    # read and its newline is seen before the limit is reached.
    line_size = 128
    project_path = temp_pyproject(f"""
            [tool.poe.tasks.buffered_huge_line]
            parallel = [
              {{ shell = "import sys; sys.stdout.write('X' * {line_size} + chr(10)); sys.stdout.flush()", interpreter = "python" }},
            ]
            output_mode = "buffer"
        """)

    result = run_poe_subproc(
        "buffered_huge_line",
        cwd=project_path,
        env=BUFFER_LIMIT_OVERRIDE_ENV,
    )

    prefix = format_parallel_prefix("buffered_huge_line[0]")
    assert result.stdout == f"{prefix}{'X' * line_size}\n"


def test_parallel_task_streaming_long_complete_line_emitted_whole(
    run_poe_subproc, temp_pyproject
):
    # Same in streaming mode: a complete line longer than the limit is emitted
    # whole, not chopped into limit-sized segments. line_size is kept well under
    # the read size so the line arrives in a single read and its newline is seen
    # before the limit is reached.
    line_size = 200
    project_path = temp_pyproject(f"""
            [tool.poe.tasks.streamed_huge_line]
            parallel = [
              {{ shell = "import sys; sys.stdout.write('X' * {line_size} + chr(10)); sys.stdout.flush()", interpreter = "python" }},
            ]
        """)
    prefix = format_parallel_prefix("streamed_huge_line[0]")
    expected = f"{prefix}{'X' * line_size}\n"

    result = run_poe_subproc(
        "streamed_huge_line",
        cwd=project_path,
        env=BUFFER_LIMIT_OVERRIDE_ENV,
    )
    assert result.stdout == expected

    # A line emitted whole was not wrapped, so even in verbose mode it must not
    # produce a wrap warning.
    verbose = run_poe_subproc(
        "-v", "streamed_huge_line", cwd=project_path, env=BUFFER_LIMIT_OVERRIDE_ENV
    )
    assert verbose.stdout == expected
    assert "was wrapped" not in verbose.capture


def test_parallel_task_oversized_line_does_not_corrupt_sibling(
    run_poe_subproc_handle, steps_project
):
    """
    A line that exceeds the limit before it's finished is wrapped wherever it's flushed,
    so that a line of output from a sibling can't get welded onto it. It is only warned
    about once, regardless of how many segments it's split into.
    """
    size = BUFFER_LIMIT_OVERRIDE + 10
    project_path = steps_project(f"""
        [tool.poe.tasks.wrapped]
        parallel = [
          {{ script = "steps:run('write ' + 'A' * {size}, 'wait 2', 'write ' + 'A' * {size}, 'wait 4', 'print ')" }},
          {{ script = "steps:run('wait 1', 'print B1', 'wait 3', 'print B2')" }},
        ]
        """)

    handle = run_poe_subproc_handle(
        "-v", "wrapped", cwd=str(project_path), env=BUFFER_LIMIT_OVERRIDE_ENV
    )
    lines = []
    for index in range(1, 5):
        lines.append(handle.process.stdout.readline().decode().rstrip())
        # Let the subtasks take turns to write their output
        (project_path / str(index)).touch()
    result = handle.result()

    assert lines == [
        f"wrapped[0] | {'A' * size}",
        "wrapped[1] | B1",
        f"wrapped[0] | {'A' * size}",
        "wrapped[1] | B2",
    ]
    assert result.code == 0
    assert result.capture.count("it was wrapped") == 1


def test_parallel_task_oversized_line_warns_only_when_verbose(
    run_poe_subproc, temp_pyproject
):
    # A wrapped line emits a single warning regardless of how many segments it is
    # split into, and only in verbose mode. The line has no trailing newline so
    # it is forced to wrap (a complete line would be emitted whole).
    line_size = 200
    project_path = temp_pyproject(f"""
            [tool.poe.tasks.warned]
            parallel = [
              {{ shell = "import sys; sys.stdout.write('X' * {line_size}); sys.stdout.flush()", interpreter = "python" }},
            ]
        """)
    warning = (
        "Warning: Parallel subtask 'warned[0]' emitted a line exceeding the "
        f"{BUFFER_LIMIT_OVERRIDE}B output buffer limit; it was wrapped"
    )

    quiet = run_poe_subproc("warned", cwd=project_path, env=BUFFER_LIMIT_OVERRIDE_ENV)
    assert warning not in quiet.capture_lines
    # The over-limit line is flushed whole (all the data accumulated so far), not
    # chopped to a limit-sized slice, with a single synthetic terminating newline.
    assert quiet.stdout == f"{format_parallel_prefix('warned[0]')}{'X' * line_size}\n"

    verbose = run_poe_subproc(
        "-v", "warned", cwd=project_path, env=BUFFER_LIMIT_OVERRIDE_ENV
    )
    assert verbose.capture_lines.count(warning) == 1


def test_parallel_task_buffered_output_without_trailing_newline(
    run_poe_subproc, temp_pyproject
):
    # A final line shorter than the limit is forwarded as-is via the EOF tail,
    # with no trailing newline added (only an over-limit line is force-wrapped).
    line_size = 50
    project_path = temp_pyproject(f"""
            [tool.poe.tasks.buffered_no_newline]
            parallel = [
              {{ shell = "import sys; sys.stdout.write('Y' * {line_size}); sys.stdout.flush()", interpreter = "python" }},
            ]
            output_mode = "buffer"
        """)

    result = run_poe_subproc(
        "buffered_no_newline",
        cwd=project_path,
        env=BUFFER_LIMIT_OVERRIDE_ENV,
    )

    prefix = format_parallel_prefix("buffered_no_newline[0]")
    assert result.stdout == f"{prefix}{'Y' * line_size}"


def test_parallel_task_buffered_output_with_prefix_disabled(
    run_poe_subproc, temp_pyproject
):
    # With prefix = false the buffered lines are emitted verbatim, with no
    # prefix prepended to any line of the flushed block.
    project_path = temp_pyproject("""
            [tool.poe.tasks.buffered_no_prefix]
            parallel = [
              { shell = "print('line-1'); print('line-2')", interpreter = "python" },
            ]
            output_mode = "buffer"
            prefix = false
        """)

    result = run_poe_subproc("buffered_no_prefix", cwd=project_path)

    assert result.stdout == "line-1\nline-2\n"


def test_sequence_in_parallel_task(run_poe, steps_project):
    """
    A list within a parallel task is a sequence, which runs alongside its siblings: the
    first subtask can't finish until the second task in the sequence has run
    """
    project_path = steps_project("""
        [tool.poe.tasks.mixed]
        parallel = [
          { script = "steps:run('wait seq-ran', 'print para')" },
          [
            { script = "steps:run('print seq-1')" },
            { script = "steps:run('print seq-2', 'signal seq-ran')" },
          ],
        ]
        """)

    result = run_poe("mixed", cwd=project_path)

    assert result.code == 0, result.capture
    seq_lines = ["mixed[1][0] | seq-1", "mixed[1][1] | seq-2"]
    assert [line for line in result.output_lines if "seq" in line] == seq_lines
    assert sorted(result.output_lines) == ["mixed[0] | para", *seq_lines]


def test_parallel_in_sequence_task(run_poe, steps_project):
    """
    A list within a sequence task is a parallel, which runs after the tasks before it
    and is finished before the tasks after it: its first subtask can't finish until its
    second one has run
    """
    project_path = steps_project("""
        [tool.poe.tasks.mixed]
        sequence = [
          { cmd = "poe_test_echo first" },
          [
            { script = "steps:run('wait para-ran', 'print para-1')" },
            { script = "steps:run('print para-2', 'signal para-ran')" },
          ],
          { cmd = "poe_test_echo last" },
        ]
        """)

    result = run_poe("mixed", cwd=project_path)

    assert result.code == 0, result.capture
    first, *parallel_lines, last = result.output_lines
    assert (first, last) == ("first", "last")
    assert sorted(parallel_lines) == ["mixed[1][0] | para-1", "mixed[1][1] | para-2"]


@pytest.mark.flaky(reruns=3, reruns_delay=1)
def test_customize_parallel_task_prefix(run_poe_subproc):
    result = run_poe_subproc(
        "--ansi", "custom_prefix_task", project="parallel", timeout=10
    )
    assert set(result.output_lines) == {
        "\x1b[31m[0 : custom_prefix_task[0]]\x1b[0m I'm Mr. Meeseeks! Look at me!",
        "\x1b[32m[1 : custom_prefix_task[1]]\x1b[0m I'm Mr. Meeseeks! Look at me!",
        "\x1b[33m[2 : custom_prefix_task[2]]\x1b[0m I'm Mr. Meeseeks! Look at me!",
        "\x1b[34m[3 : custom_prefix_task[3]]\x1b[0m I'm Mr. Meeseeks! Look at me!",
        "\x1b[35m[4 : custom_prefix_task[4]]\x1b[0m I'm Mr. Meeseeks! Look at me!",
        "\x1b[36m[5 : custom_prefix_task[5]]\x1b[0m I'm Mr. Meeseeks! Look at me!",
        "\x1b[31m[6 : custom_prefix_task[6]]\x1b[0m I'm Mr. Meeseeks! Look at me!",
    }


@pytest.fixture
def generate_pyproject(temp_pyproject):
    def generator(
        delay_factor=1,
        seq1_ignore_fail=False,
        seq2_ignore_fail=False,
        para1_ignore_fail=False,
        para2_ignore_fail=False,
    ):
        def fmt_ignore_fail(value):
            if value is True:
                return "ignore_fail = true"
            if isinstance(value, str):
                return f'ignore_fail = "{value}"'
            return ""

        slow_delay = 5 * 100 * delay_factor
        fail_delay = 2 * 100 * delay_factor

        project_tmpl = f"""
            [tool.poe.tasks]
            fast_success = "echo 'Great success!'"
            slow_success = "poe_test_delayed_echo {slow_delay} 'Eventual success!'"
            slow_fail = "poe_test_fail {fail_delay} 22"
            fast_fail.shell = "echo 'failing fast with error'; exit 1;"

            [tool.poe.tasks.lvl1_seq]
            help = "A sequence including a failing task"
            sequence = ["fast_success", "fast_fail", "fast_success"]
            {fmt_ignore_fail(seq1_ignore_fail)}

            [tool.poe.tasks.lvl1_para]
            help = "A parallel including a failing task"
            parallel = [
                "slow_success", "fast_success", "fast_fail", "fast_success", "lvl1_seq"
            ]
            {fmt_ignore_fail(para1_ignore_fail)}

            [tool.poe.tasks.lvl2_seq]
            help = "A sequence including a failing parallel task"
            sequence = ["fast_success", "lvl1_para", "fast_success"]
            {fmt_ignore_fail(seq2_ignore_fail)}

            [tool.poe.tasks.lvl2_para]
            parallel = ["slow_success", "lvl2_seq", "fast_success"]
            {fmt_ignore_fail(para2_ignore_fail)}
        """

        return temp_pyproject(project_tmpl)

    return generator


def test_parallel_fail_all(run_poe_subproc, generate_pyproject, delay_factor):
    slow_delay = 5 * 100 * delay_factor
    project_path = generate_pyproject(delay_factor=delay_factor)

    result = run_poe_subproc("lvl1_seq", cwd=project_path)
    assert result.capture == (
        "Poe => echo 'Great success!'\n"
        "Poe => echo 'failing fast with error'; exit 1;\n"
        "Error: Sequence aborted after failed subtask 'fast_fail'\n"
    )
    assert result.stdout == "Great success!\nfailing fast with error\n"
    assert result.code == 1

    result = run_poe_subproc("lvl1_para", cwd=project_path)
    assert (
        sequences_are_similar(
            result.capture_lines,
            [
                f"Poe => poe_test_delayed_echo {slow_delay} 'Eventual success!'",
                "Poe => echo 'Great success!'",
                "Poe => echo 'failing fast with error'; exit 1;",
                "Poe => echo 'Great success!'",
                "Poe => echo 'Great success!'",
                "Poe => echo 'failing fast with error'; exit 1;",
                "Warning: Parallel subtask 'fast_fail' failed with non-zero exit status",
                "Error: Parallel task 'lvl1_para' aborted after failed subtask 'fast_fail'",
            ],
        )
        or sequences_are_similar(
            result.capture_lines,
            [
                f"Poe => poe_test_delayed_echo {slow_delay} 'Eventual success!'",
                "Poe => echo 'Great success!'",
                "Poe => echo 'failing fast with error'; exit 1;",
                "Poe => echo 'Great success!'",
                "Poe => echo 'Great success!'",
                "Warning: Parallel subtask 'fast_fail' failed with non-zero exit status",
                "Error: Parallel task 'lvl1_para' aborted after failed subtask 'fast_fail'",
            ],
        )
        or sequences_are_similar(
            result.capture_lines,
            [
                f"Poe => poe_test_delayed_echo {slow_delay} 'Eventual success!'",
                "Poe => echo 'Great success!'",
                "Poe => echo 'failing fast with error'; exit 1;",
                "Poe => echo 'Great success!'",
                "Poe => echo 'Great success!'",
                "Warning: Parallel subtask 'fast_fail' failed with non-zero exit status",
                "Error: Parallel task 'lvl1_para' aborted after failed subtask 'fast_fail'",
                "Poe => echo 'failing fast with error'; exit 1;",
            ],
        )
    )
    assert set(result.output_lines) in (
        {
            "fast_success | Great success!",
            "fast_fail | failing fast with error",
        },
        {  # Sometimes the task takes longer to quit and we get more output
            "fast_success | Great success!",
            "fast_fail | failing fast with error",
            "slow_success | Eventual success!",
        },
    )
    assert result.code == 1

    result = run_poe_subproc("lvl2_seq", cwd=project_path)

    # Sporadically there are warnings like:
    #    Warning: Exception while closing stdin for 25569: [Errno 32] Broken pipe
    # These need to be filtered out, as it is timing dependent if they occur or not.
    lvl2_seq_capture_lines = filter_capture_lines(
        result.capture_lines, "Warning: Exception while closing stdin"
    )
    assert sequences_are_similar(
        lvl2_seq_capture_lines,
        (
            "Poe => echo 'Great success!'",
            f"Poe => poe_test_delayed_echo {slow_delay} 'Eventual success!'",
            "Poe => echo 'Great success!'",
            "Poe => echo 'failing fast with error'; exit 1;",
            "Poe => echo 'Great success!'",
            "Poe => echo 'Great success!'",
            "Poe => echo 'failing fast with error'; exit 1;",  # not always reached
            "Warning: Parallel subtask 'fast_fail' failed with non-zero exit status",
            "Error: Sequence aborted after failed subtask 'lvl1_para'",
            "     | From: ExecutionError(\"Parallel task 'lvl1_para' aborted after failed subtask 'fast_fail'\")",
        ),
    ) or sequences_are_similar(
        lvl2_seq_capture_lines,
        (
            "Poe => echo 'Great success!'",
            f"Poe => poe_test_delayed_echo {slow_delay} 'Eventual success!'",
            "Poe => echo 'Great success!'",
            "Poe => echo 'failing fast with error'; exit 1;",
            "Poe => echo 'Great success!'",
            "Poe => echo 'Great success!'",
            "Warning: Parallel subtask 'fast_fail' failed with non-zero exit status",
            "Error: Sequence aborted after failed subtask 'lvl1_para'",
            "     | From: ExecutionError(\"Parallel task 'lvl1_para' aborted after failed subtask 'fast_fail'\")",
        ),
    )

    # fast_success from lvl1_seq (running as a parallel subtask) may arrive before
    # or after fast_fail depending on timing, so accept 2 or 3 fast_success lines.
    # slow_success may also complete before fast_fail on slower systems.
    assert (
        result.stdout.startswith(
            "Great success!\n"
            "fast_success | Great success!\n"
            "fast_success | Great success!\n"
            "fast_fail | failing fast with error\n"
        )
        or result.stdout.startswith(
            "Great success!\n"
            "fast_success | Great success!\n"
            "fast_success | Great success!\n"
            "fast_success | Great success!\n"
            "fast_fail | failing fast with error\n"
        )
        or result.stdout.startswith(
            "Great success!\n"
            "fast_success | Great success!\n"
            "fast_success | Great success!\n"
            "fast_success | Great success!\n"
            "slow_success | Eventual success!\n"
            "fast_fail | failing fast with error\n"
        )
    )
    assert result.code == 1

    result = run_poe_subproc("lvl2_para", cwd=project_path)
    lvl2_para_capture_lines = filter_capture_lines(
        result.capture_lines, "Warning: Exception while closing stdin"
    )
    assert sequences_are_similar(
        lvl2_para_capture_lines,
        (
            f"Poe => poe_test_delayed_echo {slow_delay} 'Eventual success!'",
            "Poe => echo 'Great success!'",
            "Poe => echo 'Great success!'",
            f"Poe => poe_test_delayed_echo {slow_delay} 'Eventual success!'",
            "Poe => echo 'Great success!'",
            "Poe => echo 'failing fast with error'; exit 1;",
            "Poe => echo 'Great success!'",
            "Poe => echo 'Great success!'",
            "Poe => echo 'failing fast with error'; exit 1;",  # sometimes too late
            "Warning: Parallel subtask 'fast_fail' failed with non-zero exit status",
            "Warning: Parallel subtask 'lvl2_seq' failed with exception: Sequence aborted after failed subtask 'lvl1_para'",
            "Error: Parallel task 'lvl2_para' aborted after failed subtask 'lvl2_seq'",
        ),
    ) or sequences_are_similar(
        lvl2_para_capture_lines,
        (
            f"Poe => poe_test_delayed_echo {slow_delay} 'Eventual success!'",
            "Poe => echo 'Great success!'",
            "Poe => echo 'Great success!'",
            f"Poe => poe_test_delayed_echo {slow_delay} 'Eventual success!'",
            "Poe => echo 'Great success!'",
            "Poe => echo 'failing fast with error'; exit 1;",
            "Poe => echo 'Great success!'",
            "Poe => echo 'Great success!'",
            "Warning: Parallel subtask 'fast_fail' failed with non-zero exit status",
            "Warning: Parallel subtask 'lvl2_seq' failed with exception: Sequence aborted after failed subtask 'lvl1_para'",
            "Error: Parallel task 'lvl2_para' aborted after failed subtask 'lvl2_seq'",
        ),
    )

    assert set(result.output_lines) in (
        {
            "fast_success | Great success!",
            "fast_fail | failing fast with error",
        },
        {  # Sometimes the task takes longer to quit and we get more output
            "fast_success | Great success!",
            "fast_fail | failing fast with error",
            "slow_success | Eventual success!",
        },
    )
    assert result.code == 1


@pytest.mark.flaky(reruns=3, reruns_delay=1)
def test_parallel_ignore_failures(run_poe_subproc, generate_pyproject, delay_factor):
    slow_delay = 5 * 100 * delay_factor
    project_path = generate_pyproject(
        delay_factor=delay_factor,
        seq1_ignore_fail=True,
        seq2_ignore_fail=True,
        para1_ignore_fail=True,
        para2_ignore_fail=True,
    )

    result = run_poe_subproc("lvl1_seq", cwd=project_path)
    assert result.capture == (
        "Poe => echo 'Great success!'\n"
        "Poe => echo 'failing fast with error'; exit 1;\n"
        "Poe => echo 'Great success!'\n"
    )
    assert result.stdout == (
        "Great success!\nfailing fast with error\nGreat success!\n"
    )
    assert result.code == 0

    result = run_poe_subproc("lvl1_para", cwd=project_path)
    assert sequences_are_similar(
        result.capture_lines,
        (
            f"Poe => poe_test_delayed_echo {slow_delay} 'Eventual success!'",
            "Poe => echo 'Great success!'",
            "Poe => echo 'failing fast with error'; exit 1;",
            "Poe => echo 'Great success!'",
            "Poe => echo 'Great success!'",
            "Poe => echo 'failing fast with error'; exit 1;",
            "Warning: Parallel subtask 'fast_fail' failed with non-zero exit status",
            "Poe => echo 'Great success!'",
        ),
    )

    assert sequences_are_similar(
        result.output_lines,
        (
            "fast_success | Great success!",
            "fast_success | Great success!",
            "fast_fail | failing fast with error",
            "fast_success | Great success!",
            "fast_fail | failing fast with error",
            "fast_success | Great success!",
            "slow_success | Eventual success!",
        ),
    )
    assert result.code == 0

    result = run_poe_subproc("lvl2_seq", cwd=project_path)
    assert sequences_are_similar(
        result.capture_lines,
        (
            "Poe => echo 'Great success!'",
            f"Poe => poe_test_delayed_echo {slow_delay} 'Eventual success!'",
            "Poe => echo 'Great success!'",
            "Poe => echo 'failing fast with error'; exit 1;",
            "Poe => echo 'Great success!'",
            "Poe => echo 'Great success!'",
            "Poe => echo 'failing fast with error'; exit 1;",
            "Warning: Parallel subtask 'fast_fail' failed with non-zero exit status",
            "Poe => echo 'Great success!'",
            "Poe => echo 'Great success!'",
        ),
    )
    assert sequences_are_similar(
        result.output_lines,
        (
            "Great success!",
            "fast_success | Great success!",
            "fast_success | Great success!",
            "fast_fail | failing fast with error",
            "fast_success | Great success!",
            "fast_fail | failing fast with error",
            "fast_success | Great success!",
            "slow_success | Eventual success!",
            "Great success!",
        ),
    )
    assert result.code == 0

    result = run_poe_subproc("lvl2_para", cwd=project_path)
    assert sequences_are_similar(
        result.capture_lines,
        (
            f"Poe => poe_test_delayed_echo {slow_delay} 'Eventual success!'",
            "Poe => echo 'Great success!'",
            "Poe => echo 'Great success!'",
            f"Poe => poe_test_delayed_echo {slow_delay} 'Eventual success!'",
            "Poe => echo 'Great success!'",
            "Poe => echo 'failing fast with error'; exit 1;",
            "Poe => echo 'Great success!'",
            "Poe => echo 'Great success!'",
            "Poe => echo 'failing fast with error'; exit 1;",
            "Warning: Parallel subtask 'fast_fail' failed with non-zero exit status",
            "Poe => echo 'Great success!'",
            "Poe => echo 'Great success!'",
        ),
    )

    assert sequences_are_similar(
        result.output_lines,
        (
            "fast_success | Great success!",
            "fast_success | Great success!",
            "fast_success | Great success!",
            "fast_success | Great success!",
            "fast_fail | failing fast with error",
            "fast_success | Great success!",
            "fast_fail | failing fast with error",
            "fast_success | Great success!",
            "slow_success | Eventual success!",
            "slow_success | Eventual success!",
            "fast_success | Great success!",
        ),
    )
    assert result.code == 0


@pytest.mark.flaky(reruns=3, reruns_delay=1)
def test_parallel_ignore_but_propagate_failures(
    run_poe_subproc, generate_pyproject, delay_factor
):
    slow_delay = 5 * 100 * delay_factor
    project_path = generate_pyproject(
        delay_factor=delay_factor,
        seq1_ignore_fail=True,
        seq2_ignore_fail=True,
        para1_ignore_fail="return_non_zero",
        para2_ignore_fail=True,
    )

    result = run_poe_subproc("lvl1_para", cwd=project_path)
    assert sequences_are_similar(
        result.capture_lines,
        (
            f"Poe => poe_test_delayed_echo {slow_delay} 'Eventual success!'",
            "Poe => echo 'Great success!'",
            "Poe => echo 'failing fast with error'; exit 1;",
            "Poe => echo 'Great success!'",
            "Poe => echo 'Great success!'",
            "Poe => echo 'failing fast with error'; exit 1;",
            "Warning: Parallel subtask 'fast_fail' failed with non-zero exit status",
            "Poe => echo 'Great success!'",
            "Error: Subtask 'fast_fail' returned non-zero exit status",
        ),
    )

    assert sequences_are_similar(
        result.output_lines,
        (
            "fast_success | Great success!",
            "fast_success | Great success!",
            "fast_fail | failing fast with error",
            "fast_success | Great success!",
            "fast_fail | failing fast with error",
            "fast_success | Great success!",
            "slow_success | Eventual success!",
        ),
    )
    assert result.code == 1

    result = run_poe_subproc("lvl2_seq", cwd=project_path)
    assert sequences_are_similar(
        result.capture_lines,
        (
            "Poe => echo 'Great success!'",
            f"Poe => poe_test_delayed_echo {slow_delay} 'Eventual success!'",
            "Poe => echo 'Great success!'",
            "Poe => echo 'failing fast with error'; exit 1;",
            "Poe => echo 'Great success!'",
            "Poe => echo 'Great success!'",
            "Poe => echo 'failing fast with error'; exit 1;",
            "Warning: Parallel subtask 'fast_fail' failed with non-zero exit status",
            "Poe => echo 'Great success!'",
            "Warning: Subtask 'fast_fail' returned non-zero exit status",
            "Poe => echo 'Great success!'",
        ),
    )
    assert sequences_are_similar(
        result.output_lines,
        (
            "Great success!",
            "fast_success | Great success!",
            "fast_success | Great success!",
            "fast_fail | failing fast with error",
            "fast_success | Great success!",
            "fast_fail | failing fast with error",
            "fast_success | Great success!",
            "slow_success | Eventual success!",
            "Great success!",
        ),
    )
    assert result.code == 0

    result = run_poe_subproc("lvl2_para", cwd=project_path)
    assert sequences_are_similar(
        result.capture_lines,
        (
            f"Poe => poe_test_delayed_echo {slow_delay} 'Eventual success!'",
            "Poe => echo 'Great success!'",
            "Poe => echo 'Great success!'",
            f"Poe => poe_test_delayed_echo {slow_delay} 'Eventual success!'",
            "Poe => echo 'Great success!'",
            "Poe => echo 'failing fast with error'; exit 1;",
            "Poe => echo 'Great success!'",
            "Poe => echo 'Great success!'",
            "Poe => echo 'failing fast with error'; exit 1;",
            "Warning: Parallel subtask 'fast_fail' failed with non-zero exit status",
            "Poe => echo 'Great success!'",
            "Warning: Subtask 'fast_fail' returned non-zero exit status",
            "Poe => echo 'Great success!'",
        ),
    )

    assert sequences_are_similar(
        result.output_lines,
        (
            "fast_success | Great success!",
            "fast_success | Great success!",
            "fast_success | Great success!",
            "fast_success | Great success!",
            "fast_fail | failing fast with error",
            "fast_success | Great success!",
            "fast_fail | failing fast with error",
            "fast_success | Great success!",
            "slow_success | Eventual success!",
            "slow_success | Eventual success!",
            "fast_success | Great success!",
        ),
    )
    assert result.code == 0


def test_parallel_bool_flag(run_poe):
    """Parallel task: both cmd and expr subtasks see boolean args from parent"""
    result = run_poe("bool_parallel", "--flag", project="parallel")
    assert "cmd:True:True" in result.stdout
    assert "{'flag': True, 'val': True}" in result.stdout


def test_parallel_bool_defaults(run_poe):
    """Parallel task: False boolean arg is unset in cmd, typed False in expr"""
    result = run_poe("bool_parallel", project="parallel")
    assert "cmd:unset:True" in result.stdout
    assert "{'flag': False, 'val': True}" in result.stdout


def test_parallel_bool_negate(run_poe):
    """Parallel task: negating true-default boolean produces unset/False"""
    result = run_poe("bool_parallel", "--val", project="parallel")
    assert "cmd:unset:unset" in result.stdout
    assert "{'flag': False, 'val': False}" in result.stdout


def test_parallel_task_forwards_extra_args_via_poe_extra_args(run_poe):
    """Extra args passed to a parallel task are forwarded to subtasks via POE_EXTRA_ARGS"""
    result = run_poe("extra-args-parallel", "hello", "world", project="parallel")
    assert "extra: hello world" in result.stdout
    assert "Let it be" in result.stdout
    assert result.stderr == ""


def test_parallel_task_forwards_extra_args_with_trailing_args(run_poe):
    """$POE_EXTRA_ARGS in a parallel subtask can have args both before and after"""
    result = run_poe(
        "extra-args-parallel-trailing", "hello", "world", project="parallel"
    )
    assert "extra: before hello world after" in result.stdout
    assert result.stderr == ""


def filter_capture_lines(capture_lines: list[str], *prefixes: str) -> list[str]:
    return [
        line for line in capture_lines if not any(line.startswith(p) for p in prefixes)
    ]


def sequences_are_similar(seq1: Sequence, seq2: Sequence, distance: int = 1):
    """
    Check if two sequences have the same items in almost the same order.
    The distance param determines how far removed equal items can be to be considered
    similar.
    """
    if len(seq1) != len(seq2):
        return False

    null = object()
    index = 0
    compare = list(seq2)
    while index < len(seq1):
        for comp_index in range(
            max(0, index - distance), min(len(seq1), index + distance + 1)
        ):
            if seq1[index] == compare[comp_index]:
                compare[comp_index] = null
                index += 1
                break
        else:
            return False
    return True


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
def test_parallel_rejects_unsupported_inline_subtask_option(
    temp_pyproject, run_poe, option, option_toml
):
    """
    Options that only work for a task run via the task graph are rejected when
    declared on a task defined inline within a parallel
    """
    project_path = temp_pyproject(f"""
        [tool.poe.tasks._load]
        cmd = "poe_test_echo loaded"

        [tool.poe.tasks.composite]
        parallel = [{{ cmd = "poe_test_echo hi", {option_toml} }}]
        """)
    result = run_poe("composite", cwd=project_path)
    assert "Error: Invalid task 'composite'" in result.capture
    assert (
        f"Unsupported option {option!r} for task declared inside parallel"
    ) in result.capture
    assert result.stdout == ""


@pytest.mark.parametrize(
    "executor",
    ['"simple"', '{ type = "simple" }', "{}"],
    ids=["string", "table", "empty_table"],
)
def test_parallel_rejects_executor(temp_pyproject, run_poe, executor):
    """
    A parallel task doesn't run in an executor, so it may not set one
    """
    project_path = temp_pyproject(f"""
        [tool.poe.tasks.par]
        parallel = [{{ cmd = "poe_test_echo hi" }}]
        executor = {executor}
        """)
    result = run_poe("par", cwd=project_path)
    assert result.code == 1
    assert (
        "Error: Invalid task 'par'\n"
        "     | Option 'executor' is not supported by this task type\n"
    ) in result.capture
    assert result.stdout == ""


def test_parallel_rejects_executor_on_inline_composite_subtask(temp_pyproject, run_poe):
    """
    A composite task defined inline within a parallel may not set an executor
    """
    project_path = temp_pyproject("""
        [tool.poe.tasks.par]
        parallel = [{ sequence = [{ cmd = "poe_test_echo hi" }], executor = "simple" }]
        """)
    result = run_poe("par", cwd=project_path)
    assert result.code == 1
    assert (
        "Error: Invalid task 'par'\n"
        "     | Failed to interpret subtask #0 in parallel\n"
        "     | From: ConfigValidationError(\"Option 'executor' is not supported by "
        'this task type")\n'
    ) in result.capture
    assert result.stdout == ""


def test_parallel_subtask_ref_to_task_with_deps_and_uses(temp_pyproject, run_poe):
    """
    A named task with deps and uses still has them honoured when it is referenced
    from a parallel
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
        parallel = ["consumer"]
        """)
    result = run_poe("composite", cwd=project_path)
    assert result.code == 0, result.capture
    assert "dep-ran" in result.stdout
    assert "cfg=loaded" in result.stdout


@pytest.mark.parametrize("ignore_fail", [False, True])
def test_parallel_subtask_that_fails_to_start(run_poe, temp_pyproject, ignore_fail):
    """
    A subtask that fails before it starts (here due to a malformed envfile) aborts the
    parallel task, unless ignore_fail is set, in which case its siblings carry on.
    Either way the failure is reported once, and not again as a failure of the parallel
    task itself after it has already finished.
    """
    project_path = temp_pyproject(f"""
        [tool.poe.tasks.spawn_fail]
        parallel = [
          {{ cmd = "poe_test_delayed_echo 300 sibling-output" }},
          {{ cmd = "poe_test_echo never", envfile = "bad.env" }},
        ]
        ignore_fail = {str(ignore_fail).lower()}
        """)
    (project_path / "bad.env").write_text('BROKEN="unterminated\n')

    result = run_poe("spawn_fail", cwd=project_path)

    envfile_error = (
        f"Syntax error in referenced envfile: {str(project_path / 'bad.env')!r}; "
        "Unexpected end of input with unmatched double quote (near line 1, position 21)"
    )
    warnings = [line for line in result.capture_lines if line.startswith("Warning:")]
    if ignore_fail:
        assert result.code == 0, result.capture
        assert warnings == [f"Warning: {envfile_error}"]
        assert result.stdout == (
            f"{format_parallel_prefix('spawn_fail[0]')}sibling-output\n"
        )
    else:
        assert result.code == 1
        assert warnings == []
        assert result.capture_lines[-2:] == [
            "Error: Parallel task aborted after failed subtask 'spawn_fail[1]'",
            f"     | From: ExecutionError({envfile_error!r})",
        ]
        assert "sibling-output" not in result.stdout


def test_cancelled_nested_parallel_reports_no_collateral_failures(
    run_poe, steps_project
):
    """
    When a parallel task is cancelled because its parent aborted, its subtasks are
    killed as a consequence, so they must not be reported as failures in their own
    right, which would happen if the cancelled task's failure handler outlived it.
    """
    project_path = steps_project("""
        [tool.poe.tasks.inner]
        parallel = [
          { script = "steps:run('signal inner-0', 'wait forever')" },
          { script = "steps:run('signal inner-1', 'wait forever')" },
        ]

        [tool.poe.tasks.outer]
        parallel = [
          { script = "steps:run('wait inner-0', 'wait inner-1', 'exit 4')" },
          "inner",
        ]
        """)

    result = run_poe("outer", cwd=project_path)

    assert result.code == 4
    assert result.stdout == ""
    assert [line for line in result.capture_lines if "Poe =>" not in line] == [
        "Warning: Parallel subtask 'outer[0]' failed with non-zero exit status",
        "Error: Parallel task 'outer' aborted after failed subtask 'outer[0]'",
    ]


@pytest.mark.parametrize("fail", [False, True])
def test_parallel_failure_handler_sees_subtasks_that_yield_while_starting(
    run_poe, temp_pyproject, monkeypatch, fail
):
    """
    The parallel task's failure handler only receives events from subtasks that exist
    when it starts listening, so it must not start until all subtasks have been added,
    even if starting a subtask yields to the event loop.
    """
    import asyncio

    from poethepoet.task.base import PoeTask
    from poethepoet.task.parallel import ParallelTask

    original_run = PoeTask.run
    original_handle_task_failures = ParallelTask._handle_task_failures

    async def yielding_run(self, *args, **kwargs):
        await asyncio.sleep(0.01)
        return await original_run(self, *args, **kwargs)

    async def checked_handle_task_failures(self, context, task_state):
        # Fail fast, rather than wait forever on events that will never arrive. The
        # parallel task finalizes its own run once every subtask has been added.
        assert task_state._finalized, "failure handler started before all subtasks"
        return await original_handle_task_failures(self, context, task_state)

    monkeypatch.setattr(PoeTask, "run", yielding_run)
    monkeypatch.setattr(
        ParallelTask, "_handle_task_failures", checked_handle_task_failures
    )
    project_path = temp_pyproject(f"""
        [tool.poe.tasks.para]
        parallel = [
          {{ cmd = "poe_test_echo first" }},
          {{ cmd = "{"poe_test_fail 0 5" if fail else "poe_test_echo second"}" }},
        ]
        """)

    result = run_poe("para", cwd=project_path)

    if fail:
        assert result.code == 5
        assert result.capture_lines[-2:] == [
            "Warning: Parallel subtask 'para[1]' failed with non-zero exit status",
            "Error: Parallel task 'para' aborted after failed subtask 'para[1]'",
        ]
    else:
        assert result.code == 0, result.capture
        assert set(result.stdout.splitlines()) == {
            f"{format_parallel_prefix('para[0]')}first",
            f"{format_parallel_prefix('para[1]')}second",
        }


@pytest.mark.parametrize(
    ("ignore_fail", "subtasks", "expected_code", "expected_output"),
    [
        (
            "false",
            '"fail_with_output", { cmd = "poe_test_delayed_echo 5000 slow" }',
            3,
            [
                "fail_with_output | one",
                "fail_with_output | two",
                "fail_with_output | three",
            ],
        ),
        (
            '"return_non_zero"',
            '{ cmd = "poe_test_fail 0 3" }, { cmd = "poe_test_echo_lines one two three" }',
            3,
            ["failing[1] | one", "failing[1] | two", "failing[1] | three"],
        ),
    ],
)
def test_parallel_failure_waits_for_subtask_output(
    run_poe,
    temp_pyproject,
    monkeypatch,
    ignore_fail,
    subtasks,
    expected_code,
    expected_output,
):
    """
    A subtask failure doesn't cut short output that subtasks have already produced,
    even when writing it out lags behind.
    """
    import asyncio

    from poethepoet.task.parallel import ParallelTask

    original_iter_output_lines = ParallelTask._iter_output_lines

    async def lagging_iter_output_lines(self, *args, **kwargs):
        async for line in original_iter_output_lines(self, *args, **kwargs):
            await asyncio.sleep(0.05)
            yield line

    monkeypatch.setattr(ParallelTask, "_iter_output_lines", lagging_iter_output_lines)
    project_path = temp_pyproject(
        f"""
        [tool.poe.tasks.fail_with_output]
        interpreter = "python"
        shell = "import sys; print('one\\\\ntwo\\\\nthree'); sys.exit(3)"

        [tool.poe.tasks.failing]
        parallel = [{subtasks}]
        ignore_fail = {ignore_fail}
        """
    )

    result = run_poe("failing", cwd=project_path)

    assert result.code == expected_code, result.capture
    assert result.output_lines == expected_output


@pytest.mark.parametrize("fail", [False, True])
def test_parallel_does_not_wait_for_output_held_open_by_a_detached_process(
    run_poe, steps_project, output_holder_pid_file, fail
):
    """
    A process that a subtask started outside its process group can hold the subtask's
    output open after it exits, which poe stops waiting on once the output goes quiet.
    """
    import time

    pid_file = str(output_holder_pid_file).replace("\\", "/")
    project_path = steps_project(f"""
        [tool.poe.tasks.hold]
        cmd = "poe_test_hold_output {pid_file} 30000"

        [tool.poe.tasks.held]
        parallel = [
          ["hold", {{ script = "steps:run('signal held')" }}],
          {{ script = "steps:run('wait held', 'exit {3 if fail else 0}')" }},
        ]
        """)

    start_time = time.monotonic()
    result = run_poe("held", cwd=project_path)

    # Far less than the detached process holds the output open for
    assert time.monotonic() - start_time < 20
    assert result.code == (3 if fail else 0)
    assert result.output_lines == ["hold | started"]


def test_parallel_task_exits_quietly_when_its_output_is_closed(
    run_poe_subproc_handle, temp_pyproject
):
    """
    When whatever is reading poe's output stops, e.g. head, poe stops the subtasks
    and exits as if killed by SIGPIPE, rather than crashing or hanging.
    """
    project_path = temp_pyproject("""
        [tool.poe.tasks.chatty]
        parallel = [
          { interpreter = "python", shell = '''
        import os
        try:
            while True:
                print("chat", flush=True)
        except BaseException:
            os._exit(1)
        ''' },
        ]
        """)

    handle = run_poe_subproc_handle("chatty", cwd=str(project_path))
    try:
        assert handle.process.stdout.readline().rstrip() == b"chatty[0] | chat"
        handle.process.stdout.close()
        exit_code = handle.process.wait(timeout=30)
    finally:
        if handle.process.poll() is None:
            handle.process.kill()
    stderr = handle.process.stderr.read().decode()

    assert exit_code == 141
    assert "Error" not in stderr
    assert "Exception ignored" not in stderr


@pytest.mark.parametrize(
    ("task_def", "expected_error"),
    [
        ('parallel = "poe_test_echo a"', "Content for ParallelTask must be a list"),
        ('parallel = [{ help = "x" }]', "Failed to interpret subtask #0 in parallel"),
    ],
)
def test_parallel_with_invalid_content(
    temp_pyproject, run_poe, task_def, expected_error
):
    """
    Invalid parallel content is reported as a config error rather than crashing
    """
    project_path = temp_pyproject(f"""
        [tool.poe.tasks.par]
        {task_def}
        """)
    result = run_poe("par", cwd=project_path)
    assert result.code == 1
    assert f"Error: Invalid task 'par'\n     | {expected_error}\n" in result.capture
    assert result.stdout == ""
