import time
import asyncio
from typing import Dict, List
from fastapi import Request, HTTPException, status

class InMemoryRateLimiter:
    """
    Thread-safe sliding-window in-memory rate limiter.
    Tracks client request timestamps per IP/key and evicts expired windows.
    """
    def __init__(self):
        self._store: Dict[str, List[float]] = {}
        self._lock = asyncio.Lock()

    async def check(
        self,
        key: str,
        max_requests: int = 5,
        window_seconds: int = 60
    ) -> None:
        now = time.time()
        window_start = now - window_seconds

        async with self._lock:
            # Clean expired timestamps
            timestamps = self._store.get(key, [])
            valid_timestamps = [t for t in timestamps if t > window_start]

            if len(valid_timestamps) >= max_requests:
                oldest_in_window = valid_timestamps[0]
                retry_after = max(1, int(window_seconds - (now - oldest_in_window)))
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail=f"Too many attempts. Rate limit exceeded. Please wait {retry_after} seconds before trying again.",
                    headers={"Retry-After": str(retry_after)}
                )

            valid_timestamps.append(now)
            self._store[key] = valid_timestamps

    async def reset(self, key: str) -> None:
        async with self._lock:
            if key in self._store:
                del self._store[key]

# Singleton instance
rate_limiter = InMemoryRateLimiter()

def get_client_ip(request: Request) -> str:
    """Extract real client IP considering forward headers if present."""
    forwarded = request.headers.get("X-Forwarded-For")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "127.0.0.1"
