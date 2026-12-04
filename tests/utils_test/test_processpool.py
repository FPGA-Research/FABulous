"""Tests for DillProcessPoolExecutor worker-count resolution.

A worker count of 0 from the argument or the context setting means "use the
system default", which ProcessPoolExecutor only accepts as None.
"""

from concurrent.futures import ProcessPoolExecutor

import pytest
from pytest_mock import MockerFixture

from fabulous import processpool


@pytest.mark.parametrize(
    ("max_workers", "context_max_worker", "expected"),
    [
        pytest.param(0, 7, None, id="zero-arg-maps-to-default"),
        pytest.param(None, 0, None, id="zero-context-maps-to-default"),
        pytest.param(3, 7, 3, id="positive-arg-preserved"),
        pytest.param(None, 5, 5, id="positive-context-preserved"),
    ],
)
def test_worker_count_passed_to_process_pool(
    mocker: MockerFixture,
    max_workers: int | None,
    context_max_worker: int,
    expected: int | None,
) -> None:
    context = mocker.patch.object(processpool, "get_context").return_value
    context.max_worker = context_max_worker
    pool_init = mocker.spy(ProcessPoolExecutor, "__init__")
    executor = processpool.DillProcessPoolExecutor(max_workers=max_workers)
    try:
        assert pool_init.call_args.kwargs["max_workers"] == expected
    finally:
        executor.shutdown()
