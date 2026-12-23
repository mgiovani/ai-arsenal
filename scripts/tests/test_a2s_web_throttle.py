# ruff: noqa: PLR2004
import asyncio
import itertools
import random
import time
from email.utils import formatdate
from typing import Any

import pytest
from anything_to_skill.sources.web.throttle import (
    HostBlockedError,
    HostThrottle,
    parse_retry_after,
)

from scripts.tests import a2s_web_support
from scripts.tests.a2s_web_support import FIVE

no_real_browser = a2s_web_support.no_real_browser


SIXTY = 60.0


class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.now += seconds


def fake_throttle(events: list, clock: FakeClock, **kw: Any) -> HostThrottle:
    return HostThrottle(
        lambda *a: events.append(a),
        clock=clock,
        sleep=clock.sleep,
        rng=random.Random(7),  # noqa: S311 - deterministic jitter, not security
        **kw,
    )


def test_delay_is_floor_times_jitter_and_crawl_delay_wins() -> None:
    clock, events = FakeClock(), []
    throttle = fake_throttle(events, clock)

    async def gaps(n: int) -> list[float]:
        stamps = []
        for _ in range(n):
            await throttle.acquire('h')
            stamps.append(clock.now)
            throttle.release('h', 200)
        return [b - a for a, b in itertools.pairwise(stamps)]

    assert all(1.0 <= g <= 2.0 for g in asyncio.run(gaps(6)))
    throttle.set_crawl_delay('h', 3.0)
    assert all(3.0 <= g <= 6.0 for g in asyncio.run(gaps(6)))


def test_aimd_grows_after_successes_and_halves_on_429() -> None:
    clock, events = FakeClock(), []
    throttle = fake_throttle(events, clock, floor=0.0, start=2, ceiling=4, grow_after=3)

    async def go() -> None:
        for _ in range(3):
            await throttle.acquire('h')
            throttle.release('h', 200)
        assert throttle.host('h').limit == 3
        await throttle.acquire('h')
        throttle.release('h', 429)

    asyncio.run(go())
    assert throttle.host('h').limit == 1
    assert [e[1] for e in events] == ['backoff']
    assert events[0][2] == 429


def test_retry_after_beats_jitter_and_is_logged() -> None:
    clock, events = FakeClock(), []
    throttle = fake_throttle(events, clock, floor=0.0, backoff_base=0.0)

    async def go() -> float:
        await throttle.acquire('h')
        throttle.release('h', 503, retry_after=30.0)
        before = clock.now
        await throttle.acquire('h')
        return clock.now - before

    assert asyncio.run(go()) >= 30.0
    assert 'retry-after=30s' in events[0][4]


def test_full_jitter_backoff_is_bounded_by_the_exponential_cap() -> None:
    clock, events = FakeClock(), []
    throttle = fake_throttle(events, clock, floor=0.0, backoff_base=10.0)

    async def go() -> None:
        for _ in range(3):
            await throttle.acquire('h')
            throttle.release('h', 429)

    asyncio.run(go())
    waits = [e[3] for e in events]
    assert all(0 <= w <= 10.0 * 2**n for n, w in enumerate(waits, start=1))


def test_parse_retry_after_seconds_date_and_garbage() -> None:
    assert parse_retry_after('7') == 7.0
    assert parse_retry_after(' 12 ') == 12.0
    assert parse_retry_after(formatdate(time.time() + 90, usegmt=True)) == pytest.approx(
        90, abs=3
    )
    assert parse_retry_after(formatdate(time.time() - 500, usegmt=True)) == 0.0
    assert parse_retry_after('soon') is None
    assert parse_retry_after(None) is None


def _trip(throttle: HostThrottle, status: int = 403) -> None:
    async def go() -> None:
        for _ in range(FIVE):
            await throttle.acquire('h')
            throttle.release('h', status)

    asyncio.run(go())


def test_breaker_opens_after_five_blocks_then_probe_closes_it() -> None:
    clock, events = FakeClock(), []
    throttle = fake_throttle(events, clock, floor=0.0, cooldown=SIXTY, backoff_base=0.0)
    _trip(throttle)
    assert events[-1][1] == 'breaker_open'
    tripped_at = clock.now

    async def probe() -> None:
        await throttle.acquire('h')
        throttle.release('h', 200)

    asyncio.run(probe())
    assert clock.now - tripped_at >= SIXTY
    assert [e[1] for e in events][-2:] == ['breaker_open', 'breaker_closed']
    assert not throttle.host('h').tripped


def test_breaker_gives_up_when_the_probe_is_refused() -> None:
    clock, events = FakeClock(), []
    throttle = fake_throttle(events, clock, floor=0.0, cooldown=SIXTY, backoff_base=0.0)
    _trip(throttle, 429)

    async def probe() -> None:
        await throttle.acquire('h')
        throttle.release('h', 429)
        await throttle.acquire('h')

    with pytest.raises(HostBlockedError):
        asyncio.run(probe())
    assert 'host_skipped' in [e[1] for e in events]


def test_a_healthy_response_resets_the_block_count() -> None:
    clock, events = FakeClock(), []
    throttle = fake_throttle(events, clock, floor=0.0, backoff_base=0.0)

    async def go() -> None:
        for status in (403, 403, 200, 403, 403, 403, 403):
            await throttle.acquire('h')
            throttle.release('h', status)

    asyncio.run(go())
    assert not throttle.host('h').tripped
