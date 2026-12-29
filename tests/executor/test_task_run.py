import asyncio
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
