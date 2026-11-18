import time
import asyncio
from typing import Any, Optional, Dict, Tuple
from fastapi import Response

class MemoryCache:
    def __init__(self):
        # key -> (value, expire_timestamp)
        self._cache: Dict[str, Tuple[Any, float]] = {}
        self._lock = asyncio.Lock()

    async def get(self, key: str) -> Optional[Any]:
        async with self._lock:
            if key not in self._cache:
                return None
            val, expire_at = self._cache[key]
            if time.time() > expire_at:
                del self._cache[key]
                return None
            return val

    async def set(self, key: str, value: Any, ttl_seconds: int = 120):
        async with self._lock:
            self._cache[key] = (value, time.time() + ttl_seconds)

    async def delete(self, key: str):
        async with self._lock:
            self._cache.pop(key, None)

    async def clear_prefix(self, prefix: str):
        async with self._lock:
            keys_to_remove = [k for k in self._cache if k.startswith(prefix)]
            for k in keys_to_remove:
                del self._cache[k]

    async def clear_all(self):
        async with self._lock:
            self._cache.clear()

cache = MemoryCache()
