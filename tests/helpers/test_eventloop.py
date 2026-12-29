"""
AI Generated tests, better than nothing for now.
"""

import asyncio

import pytest

from poethepoet.helpers.eventloop import async_iter_merge


def _make_async_gen(items, delay: float = 0.001, on_close: asyncio.Event | None = None):
    async def _gen():
        try:
            for item in items:
                await asyncio.sleep(delay)
                yield item
        finally:
            if on_close:
                on_close.set()

    return _gen


def _make_raising_gen(exc: Exception, delay=0.01):
    async def _gen():
        await asyncio.sleep(delay)
        raise exc
        yield  # pragma: no cover

    return _gen


@pytest.mark.asyncio
async def test_aclose_called_on_normal_completion():
    closed = asyncio.Event()
    async_gen = _make_async_gen([1, 2, 3], on_close=closed)()

    assert [item async for item in async_iter_merge(async_gen)] == [
        1,
        2,
        3,
    ]
    await asyncio.wait_for(closed.wait(), timeout=1.0)


@pytest.mark.asyncio
async def test_consumer_break_triggers_producer_close():
    closed = asyncio.Event()
    async_gen = _make_async_gen(range(100), on_close=closed)()

    # consume only one item then break out of loop
    async for item in async_iter_merge(async_gen, buffer_length=3):
        assert item == 0
        break

    # ensure producer was aclosed/closed after consumer stops
    await asyncio.wait_for(closed.wait(), timeout=1.0)


@pytest.mark.asyncio
async def test_many_sources_preserve_per_source_order():
    # create 5 sources, each yields 3 incremental numbers
    sources = [
        _make_async_gen(list(range(idx * 100, idx * 100 + 3)))() for idx in range(5)
    ]
    collected = [item async for item in async_iter_merge(*sources, buffer_length=10)]

    # check each source's subsequence appears in order
    for idx in range(5):
        expected = list(range(idx * 100, idx * 100 + 3))
        found = [x for x in collected if x in expected]
        assert found == expected


@pytest.mark.asyncio
async def test_sources_from_generator_are_merged():
    """
    More sources may be added by the generator while a source that was given directly
    is still running.
    """
    all_sources_added = asyncio.Event()

    async def initial_source():
        yield "initial"
        await all_sources_added.wait()

    async def generate_sources():
        yield _make_async_gen(["a1", "a2"])()
        yield _make_async_gen(["b1", "b2"])()
        all_sources_added.set()

    merged = async_iter_merge(initial_source(), generator=generate_sources())
    async with asyncio.timeout(5):
        items = [item async for item in merged]
    assert sorted(items) == ["a1", "a2", "b1", "b2", "initial"]


@pytest.mark.asyncio
async def test_exception_from_generated_source_propagates_and_closes_others():
    closed = asyncio.Event()

    async def generate_sources():
        yield _make_raising_gen(RuntimeError("boom"))()

    initial_source = _make_async_gen(range(1000), on_close=closed)()
    with pytest.raises(RuntimeError, match="boom"):
        async for _ in async_iter_merge(initial_source, generator=generate_sources()):
            pass

    await asyncio.wait_for(closed.wait(), timeout=1.0)
