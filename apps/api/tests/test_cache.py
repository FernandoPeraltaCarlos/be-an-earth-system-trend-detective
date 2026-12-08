from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest

from app.providers.base import ProviderBusy
from app.services.cache import QueryCache


def test_ttl_lru_and_result_isolation():
    now = [0]
    cache = QueryCache(max_entries=1, ttl=10, clock=lambda: now[0])
    value, hit = cache.get("a", lambda: {"x": [1]})
    value["x"].append(2)
    assert hit is False
    assert cache.get("a", lambda: None) == ({"x": [1]}, True)
    now[0] = 11
    assert cache.get("a", lambda: {"x": [3]})[1] is False
    cache.get("b", lambda: 4)
    assert cache.get("a", lambda: 5) == (5, False)


def test_identical_requests_share_work_and_different_requests_are_limited():
    started, release = Event(), Event()
    cache = QueryCache(concurrency=1)
    calls = []
    def load():
        calls.append(1)
        started.set()
        assert release.wait(5)
        return 7
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(cache.get, "same", load)
        assert started.wait(5)
        second = pool.submit(cache.get, "same", load)
        with pytest.raises(ProviderBusy):
            cache.get("other", lambda: 9)
        release.set()
        assert first.result()[0] == second.result()[0] == 7
    assert len(calls) == 1


def test_failure_is_not_cached():
    cache = QueryCache()
    def fail():
        raise RuntimeError("simulated failure")
    with pytest.raises(RuntimeError):
        cache.get("a", fail)
    assert cache.get("a", lambda: 1) == (1, False)
