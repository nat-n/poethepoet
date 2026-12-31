import asyncio
import gc
import weakref
from itertools import pairwise

import pytest

from poethepoet.executor.task_run import PoeTaskRun


@pytest.fixture
def task_run_with_codes(fake_poe_process):
    async def task_run_with_codes(*returncodes: int) -> PoeTaskRun:
        task_run = PoeTaskRun("test")
        for returncode in returncodes:
            await task_run.add_process(fake_poe_process(returncode))
        await task_run.finalize()
        return task_run

    return task_run_with_codes


@pytest.mark.asyncio
async def test_return_code_maps_signal_deaths_to_shell_convention(task_run_with_codes):
    # asyncio reports a process killed by signal N as returncode -N, which would
    # otherwise reach the OS as an exit status of 256 - N
    task_run = await task_run_with_codes(-15)
    assert task_run.return_code == 143


@pytest.mark.asyncio
async def test_return_code_does_not_sum_multiple_failures(task_run_with_codes):
    # Summing 128 + 128 would wrap to an exit status of 0 (mod 256)
    task_run = await task_run_with_codes(0, 128, 128)
    assert task_run.return_code == 128


@pytest.mark.asyncio
async def test_return_code_reports_first_failure_of_children(task_run_with_codes):
    parent = PoeTaskRun("parent")
    for returncodes in ((0,), (3,), (-2,)):
        await parent.add_child(await task_run_with_codes(*returncodes))
    await parent.finalize()
    assert parent.return_code == 3


@pytest.mark.asyncio
async def test_return_code_respects_ignored_codes(fake_poe_process):
    task_run = PoeTaskRun("test")
    task_run.ignore_failure([3])
    await task_run.add_process(fake_poe_process(3))
    await task_run.add_process(fake_poe_process(4))
    await task_run.finalize()
    assert task_run.return_code == 4


@pytest.mark.asyncio
async def test_return_code_does_not_count_processes_killed_with_the_task_run(
    task_run_with_codes, fake_poe_process
):
    # A sibling that is killed because another subtask failed is a consequence of
    # the failure, so it must not be reported in place of the code of the cause
    parent = PoeTaskRun("parent")
    killed_sibling = PoeTaskRun("killed_sibling")
    await killed_sibling.add_process(fake_poe_process())
    await killed_sibling.finalize()
    await parent.add_child(killed_sibling)
    await parent.add_child(await task_run_with_codes(3))
    await parent.finalize()

    await parent.kill()
    assert killed_sibling.has_failure
    assert parent.return_code == 3


@pytest.mark.asyncio
async def test_kill_interrupts_processes_once_when_called_repeatedly(
    fake_poe_process,
):
    # A task run is commonly killed both by its aborting parent and by its own
    # cancellation, which must not send a process two interrupts, because a second
    # ctrl+c often means skipping a graceful shutdown
    parent = PoeTaskRun("parent")
    child = PoeTaskRun("child")
    await child.add_process(process := fake_poe_process())
    await child.finalize()
    await parent.add_child(child)
    await parent.finalize()

    await asyncio.gather(parent.kill(), child.kill(), child.kill())

    assert process.stop_requests == ["interrupt"]
    assert process.returncode == -2


@pytest.mark.asyncio
async def test_wait_includes_stopping_processes_of_a_killed_task_run(
    fake_poe_process,
):
    task_run = PoeTaskRun("test")
    await task_run.add_process(fake_poe_process(stops_on="terminate"))
    await task_run.finalize()

    kill_task = asyncio.create_task(task_run.kill())
    await task_run.wait()

    assert kill_task.done()
    assert task_run.return_code == 0  # The killed process is not counted


@pytest.mark.asyncio
async def test_return_code_reports_the_child_that_failed_first_in_time(
    fake_poe_process,
):
    parent = PoeTaskRun("parent")
    processes = []
    for name in ("declared_first", "declared_second"):
        processes.append(process := fake_poe_process())
        child = PoeTaskRun(name)
        await child.add_process(process, finalize=True)
        await parent.add_child(child)
    await parent.finalize()

    processes[1].exit(3)
    # Let the failure of the second child be observed before the first one fails
    for _ in range(10):
        await asyncio.sleep(0)
    processes[0].exit(2)
    await parent.wait()

    assert parent.return_code == 3


@pytest.mark.asyncio
async def test_set_parent_counts_recursions_of_named_task_runs():
    root = PoeTaskRun("a")
    inline = PoeTaskRun("a[0]", named=False)
    middle = PoeTaskRun("b")
    leaf = PoeTaskRun("a")
    await root.add_child(inline)
    await inline.add_child(middle)
    await middle.add_child(leaf)
    assert root.recursions == {}
    assert inline.recursions == {"a": 1}
    assert middle.recursions == {"a": 1}
    assert leaf.recursions == {"a": 1, "b": 1}


@pytest.mark.asyncio
async def test_recursions_are_set_before_child_task_starts():
    """
    A task run's task checks its recursions as it starts, which relies on its parent
    being set as soon as it is created, before yielding to the event loop
    """
    seen_at_start = []

    async def record_recursions(task_run: PoeTaskRun):
        seen_at_start.append(dict(task_run.recursions))

    parent = PoeTaskRun("parent")
    await parent.add_child(PoeTaskRun("child", record_recursions))
    await parent.finalize()
    await parent.wait()
    assert seen_at_start == [{"parent": 1}]


@pytest.mark.asyncio
async def test_waiting_on_nested_task_runs_waits_on_each_once(monkeypatch):
    """
    Every caller shares one wait per task run, so waiting on deeply nested task runs
    takes time linear in their depth, rather than each level waiting on its whole
    subtree again
    """
    wait_count = 0
    wait_until_done = PoeTaskRun._wait_until_done

    async def counting_wait_until_done(self):
        nonlocal wait_count
        wait_count += 1
        await wait_until_done(self)

    monkeypatch.setattr(PoeTaskRun, "_wait_until_done", counting_wait_until_done)

    depth = 300
    task_runs = [PoeTaskRun(f"run{index}") for index in range(depth)]
    for parent, child in pairwise(task_runs):
        await parent.add_child(child)
    for task_run in reversed(task_runs):
        await task_run.finalize()

    await task_runs[0].wait()
    await task_runs[0].wait()
    assert wait_count == depth


@pytest.mark.asyncio
async def test_cancelling_one_wait_does_not_cancel_others():
    task_run = PoeTaskRun("test")
    first_wait = asyncio.create_task(task_run.wait())
    second_wait = asyncio.create_task(task_run.wait())
    await asyncio.sleep(0)

    first_wait.cancel()
    await task_run.finalize()
    await asyncio.wait_for(second_wait, timeout=5)
    assert first_wait.cancelled()
    assert second_wait.done()
    assert not second_wait.cancelled()


@pytest.mark.asyncio
async def test_suppress_errors_applies_to_each_wait():
    async def fail(task_run: PoeTaskRun):
        raise RuntimeError("boom")

    task_run = PoeTaskRun("test", fail)
    await task_run.wait()
    with pytest.raises(RuntimeError, match="boom"):
        await task_run.wait(suppress_errors=False)
    await task_run.wait()


async def nested_task_runs(depth: int) -> list[PoeTaskRun]:
    """
    Return a chain of `depth` task runs, each the child of the one before, with every
    task run but the innermost already finalized
    """
    task_runs = [PoeTaskRun(f"run{index}") for index in range(depth)]
    for parent, child in pairwise(task_runs):
        await parent.add_child(child)
    for task_run in task_runs[:-1]:
        await task_run.finalize()
    return task_runs


@pytest.mark.asyncio
async def test_outcome_of_deeply_nested_task_runs_does_not_recurse(fake_poe_process):
    """
    Reading the outcome of task runs nested deeper than Python's recursion limit
    doesn't recurse through them, so it doesn't raise a RecursionError
    """
    task_runs = await nested_task_runs(3000)
    await task_runs[-1].add_process(fake_poe_process(3), finalize=True)

    async with asyncio.timeout(30):
        await task_runs[0].wait()

    assert task_runs[0].has_failure
    assert task_runs[0].return_code == 3
    assert task_runs[0].done()
    assert task_runs[0].finalized()


@pytest.mark.asyncio
async def test_done_and_finalized_of_deeply_nested_running_task_runs():
    """
    Checking whether task runs nested deeper than Python's recursion limit are done
    or finalized doesn't recurse, also while they are still running
    """
    task_runs = await nested_task_runs(3000)
    assert not task_runs[0].done()
    assert not task_runs[0].finalized()

    await task_runs[-1].finalize()
    assert task_runs[0].finalized()
    async with asyncio.timeout(30):
        await task_runs[0].wait()
    assert task_runs[0].done()


@pytest.mark.asyncio
async def test_killing_deeply_nested_task_runs_does_not_recurse(fake_poe_process):
    """
    Killing task runs nested deeper than Python's recursion limit, e.g. on ctrl+c,
    stops the innermost process without recursing through them
    """
    task_runs = await nested_task_runs(3000)
    await task_runs[-1].add_process(process := fake_poe_process(), finalize=True)

    async with asyncio.timeout(30):
        await task_runs[0].kill()
        assert process.stop_requests == ["interrupt"]
        await task_runs[0].wait()

    assert task_runs[0].has_failure
    assert task_runs[-1].has_failure


@pytest.mark.asyncio
async def test_finished_task_run_releases_its_subtree(fake_poe_process):
    """
    A task run that is done keeps its outcome, but not its child task runs and
    processes, so that a long running task doesn't hold every finished subtree
    """
    parent = PoeTaskRun("parent")
    child = PoeTaskRun("child")
    grandchild = PoeTaskRun("grandchild")
    await parent.add_child(child)
    await child.add_child(grandchild)
    await child.finalize()
    await grandchild.add_process(process := fake_poe_process(3), finalize=True)
    released_with_child = [weakref.ref(grandchild), weakref.ref(process)]
    del grandchild, process

    await child.wait()
    gc.collect()

    assert [ref() for ref in released_with_child] == [None, None]
    assert child.has_failure
    assert child.return_code == 3

    released_with_parent = weakref.ref(child)
    del child
    await parent.finalize()
    await parent.wait()
    gc.collect()

    assert released_with_parent() is None
    assert parent.return_code == 3


@pytest.mark.asyncio
async def test_task_run_streaming_processes_keeps_finished_descendants_until_done(
    fake_poe_process,
):
    """
    A parallel task streams the output of its descendants' processes, which it may
    only get to once they are done, so they keep their processes until the parallel
    task run is done
    """
    parent = PoeTaskRun("parent")
    parent.stream_processes()
    child = PoeTaskRun("child")
    grandchild = PoeTaskRun("grandchild")
    await parent.add_child(child)
    await child.add_child(grandchild)
    await child.finalize()
    await grandchild.add_process(process := fake_poe_process(0), finalize=True)
    await child.wait()
    await parent.finalize()

    async with asyncio.timeout(5):
        streamed = [item async for item in parent.processes()]
    assert streamed == [(grandchild, process)]
    assert parent.get_child_index(grandchild) == 0

    released_with_parent = [weakref.ref(grandchild), weakref.ref(process)]
    del child, grandchild, process, streamed
    gc.collect()
    assert all(ref() is not None for ref in released_with_parent)

    await parent.wait()
    gc.collect()
    assert [ref() for ref in released_with_parent] == [None, None]


@pytest.mark.asyncio
async def test_streaming_processes_must_start_before_children_are_added():
    """
    A child added before streaming starts might already have released its processes
    """
    parent = PoeTaskRun("parent")
    await parent.add_child(PoeTaskRun("child"))
    with pytest.raises(RuntimeError, match="already has children"):
        parent.stream_processes()


@pytest.mark.asyncio
async def test_ignore_failure_applies_through_finished_subtrees(fake_poe_process):
    """
    The ignore_fail and force_failure settings of a task run apply to the outcomes
    that its finished children recorded. They are set here from outside the task
    run's task, which only works because it is not done yet, whereas tasks set them
    from within their own task.
    """

    async def nested_failure(*returncodes: int) -> tuple[PoeTaskRun, PoeTaskRun]:
        parent = PoeTaskRun("parent")
        child = PoeTaskRun("child")
        await parent.add_child(child)
        await parent.finalize()
        for returncode in returncodes:
            grandchild = PoeTaskRun("grandchild")
            await child.add_child(grandchild)
            await grandchild.add_process(fake_poe_process(returncode), finalize=True)
        await child.finalize()
        return parent, child

    parent, child = await nested_failure(3)
    child.ignore_failure()
    await parent.wait()
    assert not parent.has_failure
    assert parent.return_code == 0

    parent, child = await nested_failure(3, 4)
    child.ignore_failure([3])
    await parent.wait()
    assert parent.has_failure
    assert parent.return_code == 4

    parent, child = await nested_failure(0)
    child.force_failure()
    await parent.wait()
    assert parent.has_failure
    assert parent.return_code == 1


@pytest.mark.asyncio
async def test_killing_a_task_run_leaves_finished_children_alone(fake_poe_process):
    """
    Killing a task run stops the processes of its running children, and leaves the
    outcome of children that are done as it was
    """
    parent = PoeTaskRun("parent")
    finished = PoeTaskRun("finished")
    running = PoeTaskRun("running")
    for child in (finished, running):
        await parent.add_child(child)
    await parent.finalize()
    await finished.add_process(fake_poe_process(0), finalize=True)
    await running.add_process(process := fake_poe_process(), finalize=True)
    await finished.wait()

    await parent.kill()
    await parent.wait()

    assert process.stop_requests == ["interrupt"]
    assert not finished.has_failure
    assert finished.return_code == 0
    assert running.has_failure


@pytest.mark.asyncio
async def test_killing_a_finished_task_run_keeps_its_outcome(fake_poe_process):
    task_run = PoeTaskRun("test")
    await task_run.add_process(fake_poe_process(3), finalize=True)
    await task_run.wait()

    await task_run.kill()
    await task_run.wait()

    assert task_run.has_failure
    assert task_run.return_code == 3


@pytest.mark.asyncio
async def test_events_report_children_that_are_already_done(fake_poe_process):
    parent = PoeTaskRun("parent")
    finished = PoeTaskRun("finished")
    failing = PoeTaskRun("failing")
    for child in (finished, failing):
        await parent.add_child(child)
    await parent.finalize()
    await finished.add_process(fake_poe_process(0), finalize=True)
    await failing.add_process(process := fake_poe_process(), finalize=True)
    await finished.wait()

    events = []
    async with asyncio.timeout(5):
        async for event in parent.events():
            events.append(event)
            if len(events) == 1:
                process.exit(2)

    assert sorted((type(event).__name__, event.name) for event in events) == [
        ("PoeTaskRunCompletion", "finished"),
        ("PoeTaskRunError", "failing"),
    ]


@pytest.mark.asyncio
async def test_captured_output_survives_freeze(fake_poe_process):
    """
    Freezing a finished task run drops its subtree but keeps its own captured output
    so a downstream consumer can still read it
    """
    task_run = PoeTaskRun("producer")
    assert task_run.get_captured_output() == ""
    process = fake_poe_process(0)
    process.captured_stdout = "hello\nworld\n"
    await task_run.add_process(process, finalize=True)
    await task_run.wait()

    assert task_run.get_captured_output() == "hello world"
    assert task_run.get_captured_output(collapse_whitespace=False) == "hello\nworld\n"


def test_decode_task_output(monkeypatch):
    from poethepoet.exceptions import ExecutionError
    from poethepoet.executor.base import decode_task_output

    assert decode_task_output(b"hello", "task") == "hello"

    monkeypatch.delenv("PYTHONIOENCODING", raising=False)
    with pytest.raises(ExecutionError, match="could not be decoded as UTF-8 text"):
        decode_task_output(b"\xff", "bad_task")

    monkeypatch.setenv("PYTHONIOENCODING", "latin-1")
    assert decode_task_output(b"\xe9", "latin_task") == "\xe9"

    monkeypatch.setenv("PYTHONIOENCODING", "no-such-encoding")
    with pytest.raises(ExecutionError, match="could not be decoded as UTF-8 text"):
        decode_task_output(b"\xff", "bad_encoding_task")
