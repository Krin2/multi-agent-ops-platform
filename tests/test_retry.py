import pytest

from ops_platform.retry import retry_async


class Transient(Exception): ...


class Fatal(Transient): ...  # encaja en retry_on, pero no debe reintentarse


def flaky(failures: list[Exception], result: str = "ok"):
    pending = list(failures)
    calls = {"n": 0}

    async def operation():
        calls["n"] += 1
        if pending:
            raise pending.pop(0)
        return result

    operation.calls = calls
    return operation


async def no_sleep(_: float) -> None:
    return None


async def test_returns_result_without_retrying():
    op = flaky([])
    assert await retry_async(op, attempts=3, retry_on=(Transient,), sleep=no_sleep) == "ok"
    assert op.calls["n"] == 1


async def test_retries_until_success_with_doubling_delay():
    waits: list[float] = []

    async def record(seconds: float) -> None:
        waits.append(seconds)

    op = flaky([Transient(), Transient()])
    result = await retry_async(op, attempts=3, retry_on=(Transient,), base_delay=0.5, sleep=record)
    assert result == "ok" and op.calls["n"] == 3
    assert waits == [0.5, 1.0]


async def test_raises_last_error_after_exhausting_attempts():
    op = flaky([Transient("a"), Transient("b"), Transient("c")])
    with pytest.raises(Transient, match="c"):
        await retry_async(op, attempts=3, retry_on=(Transient,), sleep=no_sleep)
    assert op.calls["n"] == 3


async def test_other_errors_are_not_retried():
    op = flaky([KeyError("bug")])
    with pytest.raises(KeyError):
        await retry_async(op, attempts=3, retry_on=(Transient,), sleep=no_sleep)
    assert op.calls["n"] == 1


async def test_fatal_errors_are_not_retried_even_if_they_match():
    op = flaky([Fatal()])
    with pytest.raises(Fatal):
        await retry_async(op, attempts=3, retry_on=(Transient,), fatal=(Fatal,), sleep=no_sleep)
    assert op.calls["n"] == 1


async def test_attempts_must_be_positive():
    with pytest.raises(ValueError):
        await retry_async(flaky([]), attempts=0, retry_on=(Transient,))
