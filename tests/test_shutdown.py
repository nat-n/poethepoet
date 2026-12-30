import asyncio
import gc
import os
import signal
import subprocess
import sys
import time
import weakref
from typing import Any, cast

import pytest

from poethepoet.io import PoeIO
from poethepoet.shutdown import ShutdownManager, signal_shutdown, stop_process


def _wait_for_proc_exit(proc, timeout: float = 5.0) -> bool:
    """Wait for a Popen process to exit, return True if it exited."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            return True
        time.sleep(0.1)
    return False


def _wait_for_pid_exit(pid: int, timeout: float = 5.0) -> bool:
    """Wait for a PID to no longer exist, return True if it exited."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        time.sleep(0.1)
    return False


def _pid_exists(pid: int) -> bool:
    """Check if a PID exists in the process table."""
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False


@pytest.fixture
def shutdown_manager():
    loop = asyncio.new_event_loop()
    yield ShutdownManager(loop, PoeIO(make_default=False))
    loop.close()


def test_sigterm_escalates_straight_to_terminating(shutdown_manager):
    # Signal handlers receive the signal number as a plain int, not the enum member
    shutdown_manager.shutdown(int(signal.SIGTERM))
    assert shutdown_manager._urgency == 3

    shutdown_manager.shutdown(int(signal.SIGTERM))
    assert shutdown_manager._urgency == 4


def test_sigint_escalates_one_step_at_a_time(shutdown_manager):
    shutdown_manager.shutdown(int(signal.SIGINT))
    assert shutdown_manager._urgency == 1

    shutdown_manager.shutdown(int(signal.SIGINT))
    assert shutdown_manager._urgency == 2


def test_interrupted_exit_status_follows_the_first_signal(shutdown_manager):
    assert shutdown_manager.interrupted_exit_status is None

    shutdown_manager.shutdown(int(signal.SIGINT))
    shutdown_manager.shutdown(int(signal.SIGTERM))

    assert shutdown_manager.interrupted_exit_status == 128 + signal.SIGINT


def test_shutdown_escalates_from_interrupting_to_terminating_to_killing(
    shutdown_manager, fake_poe_process
):
    process = fake_poe_process(stops_on="never")
    shutdown_manager.processes.add(process)

    for urgency in range(1, 5):
        shutdown_manager._urgency = urgency
        shutdown_manager._shutdown()

    assert process.stop_requests == ["interrupt", "interrupt", "terminate", "kill"]
    assert not shutdown_manager.processes


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("stops_on", "expected_requests"),
    [
        ("interrupt", ["interrupt"]),
        ("terminate", ["interrupt", "interrupt", "terminate"]),
        ("kill", ["interrupt", "interrupt", "terminate", "kill"]),
    ],
)
async def test_stop_process_escalates_like_ctrl_c_until_it_exits(
    fake_poe_process, stops_on, expected_requests
):
    process = fake_poe_process(stops_on=stops_on)
    await stop_process(process, escalation_interval_s=0.01)
    assert process.stop_requests == expected_requests
    assert process.returncode is not None


@pytest.mark.asyncio
async def test_stop_process_continues_an_escalation_already_in_progress(
    fake_poe_process,
):
    # e.g. a subtask aborted after ctrl+c was pressed is not sent a second interrupt
    # straight away, which a process may take as a request to skip a graceful exit
    process = fake_poe_process(stops_on="terminate")
    signal_shutdown(process, 1)
    await stop_process(process, escalation_interval_s=0.01)
    assert process.stop_requests == ["interrupt", "interrupt", "terminate"]


def test_signal_shutdown_skips_processes_that_have_exited(fake_poe_process):
    process = fake_poe_process(0)
    signal_shutdown(process, 4)
    assert process.stop_requests == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("group_stops_on", "expected_requests"),
    [
        ("terminate", ["interrupt", "interrupt", "terminate"]),
        # Anything left once the group is killed can only be a zombie, so isn't awaited
        ("never", ["interrupt", "interrupt", "terminate", "kill"]),
    ],
)
async def test_stop_process_escalates_until_its_process_group_exits(
    fake_poe_process, group_stops_on, expected_requests
):
    # e.g. a shell exits on the interrupt, but a job it ran in the background ignores it
    process = fake_poe_process(stops_on="interrupt", group_stops_on=group_stops_on)
    await asyncio.wait_for(stop_process(process, escalation_interval_s=0.01), 5)
    assert process.stop_requests == expected_requests


@pytest.mark.asyncio
async def test_stop_process_leaves_alone_what_an_exited_process_left_running(
    fake_poe_process,
):
    process = fake_poe_process(0, group_stops_on="kill")
    await stop_process(process, escalation_interval_s=0.01)
    signal_shutdown(process, 1)
    assert process.stop_requests == []


def test_shutdown_escalates_until_process_groups_exit(
    shutdown_manager, fake_poe_process
):
    process = fake_poe_process(stops_on="interrupt", group_stops_on="terminate")
    shutdown_manager.processes.add(process)

    for urgency in range(1, 4):
        shutdown_manager._urgency = urgency
        shutdown_manager._shutdown()
        assert process in shutdown_manager.processes
    shutdown_manager._shutdown()

    assert process.stop_requests == ["interrupt", "interrupt", "terminate"]
    assert not shutdown_manager.processes


def test_shutdown_keeps_track_of_processes_it_has_signalled(
    shutdown_manager, fake_poe_process
):
    # e.g. once the task run that started a process has been garbage collected, which
    # would otherwise drop it from the weakly held processes while its group runs on
    process = fake_poe_process(stops_on="interrupt", group_stops_on="terminate")
    shutdown_manager.processes.add(process)
    shutdown_manager._urgency = 1
    shutdown_manager._shutdown()
    process_ref = weakref.ref(process)
    del process
    gc.collect()

    assert (process := process_ref()) is not None
    for urgency in range(2, 4):
        shutdown_manager._urgency = urgency
        shutdown_manager._shutdown()
    assert process.stop_requests == ["interrupt", "interrupt", "terminate"]
    shutdown_manager._shutdown()
    assert not shutdown_manager._tracked_processes()


@pytest.fixture
def long_running_task(run_poe_subproc_handle, temp_pyproject, tmp_path):
    """Fixture that starts a long-running poe task and returns handles to check."""
    pid_file = tmp_path / "child.pid"
    # Use forward slashes for Windows compatibility in the command string
    pid_file_str = str(pid_file).replace("\\", "/")
    project_path = temp_pyproject(f"""
        [tool.poe.tasks.hang]
        cmd = "poe_test_delayed_echo_with_pidfile 60000 'done' '{pid_file_str}'"
        """)

    poe_handle = run_poe_subproc_handle("hang", cwd=str(project_path))

    # Wait for child to start and write its PID
    deadline = time.monotonic() + 10.0
    while time.monotonic() < deadline:
        # Check if poe exited early (indicates task failure)
        if poe_handle.process.poll() is not None:
            stdout, stderr = poe_handle.process.communicate()
            pytest.fail(
                f"Poe exited early (code {poe_handle.process.returncode})\n"
                f"pid_file_str: {pid_file_str}\n"
                f"stdout: {stdout.decode(errors='replace')}\n"
                f"stderr: {stderr.decode(errors='replace')}"
            )
        if pid_file.exists() and pid_file.stat().st_size > 0:
            break
        time.sleep(0.1)
    else:
        # Timeout - gather debug info
        poll_result = poe_handle.process.poll()
        stdout, stderr = b"", b""
        if poll_result is not None:
            stdout, stderr = poe_handle.process.communicate()
        pytest.fail(
            f"Child process did not write PID file in time\n"
            f"pid_file_str: {pid_file_str}\n"
            f"pid_file exists: {pid_file.exists()}\n"
            f"poe poll(): {poll_result}\n"
            f"stdout: {stdout.decode(errors='replace')}\n"
            f"stderr: {stderr.decode(errors='replace')}"
        )

    child_pid = int(pid_file.read_text())

    yield poe_handle, child_pid

    # Cleanup: ensure processes are dead
    if poe_handle.process.poll() is None:
        poe_handle.process.kill()
        poe_handle.process.wait()


@pytest.mark.skipif(
    sys.platform == "win32", reason="Windows does not have usable signals for this test"
)
def test_interrupt_terminates_task_and_children(long_running_task):
    """Interrupt signal to poe should terminate both poe and its child processes."""
    poe_handle, child_pid = long_running_task

    # Verify both processes are running
    assert poe_handle.process.poll() is None, "poe should be running"
    assert _pid_exists(child_pid), "child should be running"

    poe_handle.process.send_signal(signal.SIGINT)

    # Both should exit
    assert _wait_for_proc_exit(poe_handle.process), "poe should exit after interrupt"
    poe_handle.process.wait()  # Reap zombie
    assert _wait_for_pid_exit(child_pid), "child should exit after interrupt"


@pytest.mark.skipif(not hasattr(signal, "SIGHUP"), reason="SIGHUP not available")
def test_sighup_terminates_task_and_children(long_running_task):
    """SIGHUP to poe should propagate to children and trigger shutdown."""
    poe_handle, child_pid = long_running_task

    # Verify both processes are running
    assert poe_handle.process.poll() is None, "poe should be running"
    assert _pid_exists(child_pid), "child should be running"

    # Send SIGHUP
    poe_handle.process.send_signal(cast("Any", signal).SIGHUP)

    # Both should exit (SIGHUP propagates to children and triggers shutdown)
    assert _wait_for_proc_exit(poe_handle.process), "poe should exit after SIGHUP"
    poe_handle.process.wait()  # Reap zombie
    assert _wait_for_pid_exit(child_pid), "child should exit after SIGHUP"


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX signals")
def test_task_killed_by_signal_exits_with_128_plus_signum(run_poe, temp_pyproject):
    project_path = temp_pyproject("""
        [tool.poe.tasks.selfkill]
        shell = "import os, signal; os.kill(os.getpid(), signal.SIGTERM)"
        interpreter = "python"
        """)
    result = run_poe("selfkill", cwd=project_path)
    assert result.code == 128 + signal.SIGTERM


@pytest.mark.flaky(reruns=3, reruns_delay=1)
def test_parallel_abort_stops_processes_started_by_subtasks(
    run_poe_subproc, temp_pyproject, tmp_path, delay_factor
):
    """
    Aborting a parallel task also stops processes started by its subtasks, which
    would otherwise keep running, holding the subtask's output open so that poe waits
    for them to exit.
    """
    pid_file = tmp_path / "grandchild.pid"
    # Use forward slashes for Windows compatibility in the command string
    pid_file_str = str(pid_file).replace("\\", "/")
    project_path = temp_pyproject(f"""
        [tool.poe.tasks.spawner]
        interpreter = "python"
        shell = '''
        import subprocess, sys, time
        grandchild = subprocess.Popen(
            [sys.executable, "-c", "import time; time.sleep(60)"]
        )
        with open("{pid_file_str}", "w") as pid_file:
            pid_file.write(str(grandchild.pid))
        print("started", flush=True)
        time.sleep(60)
        '''

        [tool.poe.tasks.aborted]
        parallel = ["spawner", {{ cmd = "poe_test_fail {1000 * delay_factor} 3" }}]
        """)

    start_time = time.monotonic()
    result = run_poe_subproc("aborted", cwd=project_path, timeout=60)

    assert result.code == 3
    assert result.stdout == "spawner | started\n"
    # Far less than the grandchild would take to exit by itself
    assert time.monotonic() - start_time < 30
    if sys.platform != "win32":
        assert _wait_for_pid_exit(int(pid_file.read_text())), "grandchild should exit"


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX signal handlers")
@pytest.mark.flaky(reruns=3, reruns_delay=1)
def test_parallel_abort_interrupts_subtasks_like_ctrl_c(
    run_poe_subproc, temp_pyproject, tmp_path, delay_factor
):
    """
    Subtasks stopped by an abort are interrupted as by ctrl+c, giving them a chance
    to exit gracefully, and are interrupted only once.
    """
    log_file = tmp_path / "interrupts.log"
    project_path = temp_pyproject(f"""
        [tool.poe.tasks.graceful]
        interpreter = "python"
        shell = '''
        import signal, sys, time
        def on_interrupt(signum, frame):
            with open("{log_file}", "a") as log:
                log.write("interrupted\\n")
            sys.exit(130)
        signal.signal(signal.SIGINT, on_interrupt)
        print("ready", flush=True)
        time.sleep(60)
        '''

        [tool.poe.tasks.aborted]
        parallel = ["graceful", {{ cmd = "poe_test_fail {1000 * delay_factor} 3" }}]
        """)

    result = run_poe_subproc("aborted", cwd=project_path, timeout=30)

    assert result.code == 3
    assert log_file.read_text() == "interrupted\n"


def _is_alive(pid: int) -> bool:
    """
    Check whether a process is running, not counting a zombie that hasn't been reaped
    yet, as can happen to an orphan when its new parent is slow to reap it.
    """
    state = subprocess.run(
        ["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True
    ).stdout.strip()
    return bool(state) and not state.startswith("Z")


def _background_job_ignoring_interrupts(pid_file):
    """
    Shell syntax for a job run in the background that ignores SIGINT, as sh does for
    background jobs, and writes its pid to pid_file. It exits by itself after 30s.
    """
    python = sys.executable.replace("\\", "/")
    code = (
        "import os, signal, time; signal.signal(signal.SIGINT, signal.SIG_IGN); "
        f"open('{pid_file}', 'w').write(str(os.getpid())); time.sleep(30)"
    )
    return f'"{python}" -c "{code}" > /dev/null 2>&1 &'


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX process groups")
@pytest.mark.flaky(reruns=3, reruns_delay=1)
def test_parallel_abort_stops_background_jobs_that_ignore_interrupts(
    run_poe_subproc, temp_pyproject, tmp_path, delay_factor
):
    pid_file = tmp_path / "background.pid"
    project_path = temp_pyproject(f"""
        [tool.poe.tasks.background]
        shell = '''
        {_background_job_ignoring_interrupts(pid_file)}
        wait
        '''

        [tool.poe.tasks.aborted]
        parallel = ["background", {{ cmd = "poe_test_fail {1000 * delay_factor} 3" }}]
        """)

    result = run_poe_subproc("aborted", cwd=project_path, timeout=30)

    assert result.code == 3
    # It would otherwise keep running for 30s
    assert not _is_alive(int(pid_file.read_text()))


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX process groups")
@pytest.mark.parametrize("deps", ["", 'deps = ["noop"]'])
def test_interrupt_stops_background_jobs_that_ignore_interrupts(
    run_poe_subproc_handle, temp_pyproject, tmp_path, deps
):
    # With deps, the task runs as the last stage of a task graph, whose own run ends
    # before poe waits for what is left in its process group
    pid_file = tmp_path / "background.pid"
    project_path = temp_pyproject(f"""
        [tool.poe.tasks.noop]
        cmd = "poe_test_echo noop"

        [tool.poe.tasks.task]
        shell = '''
        {_background_job_ignoring_interrupts(pid_file)}
        wait
        '''
        {deps}
        """)
    poe_handle = _start_task_and_wait_for_pid_file(
        run_poe_subproc_handle, project_path, pid_file
    )

    poe_handle.process.send_signal(signal.SIGINT)
    result = poe_handle.result(timeout=10)

    assert result.code == 128 + signal.SIGINT
    # It would otherwise keep running for 30s
    assert not _is_alive(int(pid_file.read_text()))


def _start_task_and_wait_for_pid_file(
    run_poe_subproc_handle, project_path, pid_file, timeout: float = 10.0
):
    poe_handle = run_poe_subproc_handle("task", cwd=str(project_path))
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if poe_handle.process.poll() is not None:
            pytest.fail(f"Poe exited early: {poe_handle.result()}")
        if pid_file.exists() and pid_file.stat().st_size > 0:
            return poe_handle
        time.sleep(0.1)
    poe_handle.process.kill()
    pytest.fail("Child process did not write PID file in time")


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX signals")
@pytest.mark.parametrize(
    ("task_def", "sig"),
    [
        (
            'sequence = ["hang", { cmd = "poe_test_echo after" }]\nignore_fail = true',
            signal.SIGINT,
        ),
        (
            'sequence = ["hang", { cmd = "poe_test_echo after" }]\nignore_fail = true',
            signal.SIGTERM,
        ),
        (
            'sequence = [{ parallel = ["hang"] }, { cmd = "poe_test_echo after" }]\n'
            "ignore_fail = true",
            signal.SIGINT,
        ),
        ('parallel = ["hang", "hang"]', signal.SIGINT),
        ('parallel = ["hang"]\nignore_fail = true', signal.SIGINT),
        ('ref = "hang"\nignore_fail = true', signal.SIGINT),
        ('cmd = "poe_test_echo after"\ndeps = ["hang"]', signal.SIGINT),
    ],
)
def test_interrupt_stops_the_task_and_exits_with_the_signal_status(
    run_poe_subproc_handle, temp_pyproject, tmp_path, task_def, sig
):
    """
    Once interrupted no further tasks are started, even with ignore_fail, the
    failures that the interrupt causes are not reported, and poe exits with the shell
    convention status for the signal.
    """
    pid_file = tmp_path / "child.pid"
    project_path = temp_pyproject(f"""
        [tool.poe.tasks.hang]
        cmd = "poe_test_delayed_echo_with_pidfile 60000 'done' '{pid_file}'"

        [tool.poe.tasks.task]
        {task_def}
        """)
    poe_handle = _start_task_and_wait_for_pid_file(
        run_poe_subproc_handle, project_path, pid_file
    )

    poe_handle.process.send_signal(sig)
    result = poe_handle.result(timeout=10)

    assert result.code == 128 + sig
    assert "after" not in result.stdout
    assert "poe_test_echo after" not in result.capture
    assert not [
        line for line in result.capture_lines if line.startswith(("Warning:", "Error:"))
    ]
    assert _wait_for_pid_exit(int(pid_file.read_text()))


@pytest.mark.slow
@pytest.mark.skipif(sys.platform == "win32", reason="POSIX signals")
@pytest.mark.parametrize("sig", [signal.SIGINT, signal.SIGTERM])
def test_interrupt_stops_deeply_nested_tasks(
    run_poe_subproc_handle, temp_pyproject, deeply_nested_tasks, tmp_path, sig
):
    """
    Tasks nested deeper than Python's recursion limit are stopped on ctrl+c or
    SIGTERM without recursing through every level
    """
    pid_file = tmp_path / "child.pid"
    project_path = temp_pyproject(
        deeply_nested_tasks(
            1500,
            f"cmd = \"poe_test_delayed_echo_with_pidfile 60000 'done' '{pid_file}'\"",
        )
        + '\n[tool.poe.tasks.task]\nref = "level0"\n'
    )
    # Starting 1500 levels of tasks takes a few seconds, more on a slow runner
    poe_handle = _start_task_and_wait_for_pid_file(
        run_poe_subproc_handle, project_path, pid_file, timeout=30.0
    )

    poe_handle.process.send_signal(sig)
    result = poe_handle.result(timeout=30)

    assert result.code == 128 + sig, result.capture
    # Not a check for any traceback, because the interrupted helper prints its own
    assert "RecursionError" not in result.capture + result.stderr
    assert _wait_for_pid_exit(int(pid_file.read_text()))
