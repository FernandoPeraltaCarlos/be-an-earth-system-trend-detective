from collections import OrderedDict
from concurrent.futures import Future
from copy import deepcopy
from threading import BoundedSemaphore, Lock
from time import monotonic

from app.providers.base import ProviderBusy, ProviderTimeout


class QueryCache:
    """TTL/LRU and per-key single-flight; failures never enter the cache."""

    def __init__(self, max_entries=128, ttl=3600, concurrency=2, timeout=65, clock=monotonic):
        self.max_entries, self.ttl, self.timeout, self.clock = max_entries, ttl, timeout, clock
        self.lock = Lock()
        self.slots = BoundedSemaphore(concurrency)
        self.entries = OrderedDict()
        self.inflight: dict[str, Future] = {}

    def get(self, key, loader):
        with self.lock:
            now = self.clock()
            for old in [k for k, (expires, _) in self.entries.items() if expires <= now]:
                del self.entries[old]
            if key in self.entries:
                self.entries.move_to_end(key)
                return deepcopy(self.entries[key][1]), True
            follower = key in self.inflight
            future = self.inflight.setdefault(key, Future())
        if follower:
            try:
                return deepcopy(future.result(timeout=self.timeout)), True
            except TimeoutError as error:
                raise ProviderTimeout("Timed out waiting for an identical running query.") from error
        acquired = self.slots.acquire(blocking=False)
        try:
            if not acquired:
                raise ProviderBusy("Earth Engine concurrency limit reached. Retry later or explicitly select the local backup.")
            result = loader()
            with self.lock:
                self.entries[key] = (self.clock() + self.ttl, deepcopy(result))
                while len(self.entries) > self.max_entries:
                    self.entries.popitem(last=False)
            future.set_result(result)
            return deepcopy(result), False
        except Exception as error:
            future.set_exception(error)
            raise
        finally:
            if acquired:
                self.slots.release()
            with self.lock:
                self.inflight.pop(key, None)
