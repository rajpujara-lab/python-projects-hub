"""Distributed-style mutual exclusion for inventory critical sections.

Redis (SET NX PX + compare-and-delete) is used when REDIS_URL is set and reachable;
otherwise an in-process asyncio lock table is used (fine for a single worker).
Temporary holds themselves live in the database with an expiry timestamp so they survive
restarts and are enforced by every query; the lock only serialises check-then-write sections.
"""

import asyncio
import contextlib
import logging
import uuid
from collections import defaultdict
from collections.abc import AsyncIterator

logger = logging.getLogger(__name__)

_RELEASE_LUA = "if redis.call('get', KEYS[1]) == ARGV[1] then return redis.call('del', KEYS[1]) else return 0 end"


class LockTimeout(Exception):
    pass


class InMemoryLockManager:
    backend = "memory"

    def __init__(self) -> None:
        self._locks: dict[str, asyncio.Lock] = defaultdict(asyncio.Lock)

    @contextlib.asynccontextmanager
    async def guard(self, *keys: str, timeout: float = 10.0) -> AsyncIterator[None]:
        acquired: list[asyncio.Lock] = []
        try:
            for key in sorted(set(keys)):  # sorted order prevents deadlocks
                lock = self._locks[key]
                try:
                    await asyncio.wait_for(lock.acquire(), timeout)
                except asyncio.TimeoutError as exc:
                    raise LockTimeout(key) from exc
                acquired.append(lock)
            yield
        finally:
            for lock in reversed(acquired):
                lock.release()

    async def close(self) -> None:
        return None


class RedisLockManager:
    backend = "redis"

    def __init__(self, client) -> None:
        self._r = client

    @contextlib.asynccontextmanager
    async def guard(self, *keys: str, timeout: float = 10.0) -> AsyncIterator[None]:
        token = uuid.uuid4().hex
        held: list[str] = []
        try:
            for key in sorted(set(keys)):
                name = f"lock:{key}"
                deadline = asyncio.get_running_loop().time() + timeout
                while not await self._r.set(name, token, nx=True, px=15000):
                    if asyncio.get_running_loop().time() > deadline:
                        raise LockTimeout(key)
                    await asyncio.sleep(0.02)
                held.append(name)
            yield
        finally:
            for name in reversed(held):
                with contextlib.suppress(Exception):
                    await self._r.eval(_RELEASE_LUA, 1, name, token)

    async def close(self) -> None:
        await self._r.aclose()


_manager: InMemoryLockManager | RedisLockManager | None = None


async def init_lock_manager(redis_url: str | None) -> None:
    global _manager
    if redis_url:
        try:
            import redis.asyncio as aioredis

            client = aioredis.from_url(redis_url, socket_connect_timeout=2)
            await client.ping()
            _manager = RedisLockManager(client)
            logger.info("Using Redis lock manager")
            return
        except Exception as exc:  # noqa: BLE001
            logger.warning("Redis unavailable (%s); falling back to in-memory lock manager", exc)
    _manager = InMemoryLockManager()


def get_lock_manager() -> InMemoryLockManager | RedisLockManager:
    global _manager
    if _manager is None:
        _manager = InMemoryLockManager()
    return _manager
