import time

import pytest

from safety_layers import ExecutionTimeoutError, with_timeout


def test_timeout_raises_without_waiting_for_the_call():
    @with_timeout(0.3)
    def slow():
        time.sleep(2)

    start = time.monotonic()
    with pytest.raises(ExecutionTimeoutError):
        slow()
    assert time.monotonic() - start < 1.5


def test_timeout_returns_value_when_fast():
    @with_timeout(2)
    def fast():
        return 42

    assert fast() == 42
