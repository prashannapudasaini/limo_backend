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
    """
    Client IP for rate limiting and logs.

    Forwarding headers are only trusted when the direct peer is a configured proxy
    (Nginx on the same host). Otherwise anyone could send a fresh X-Forwarded-For on
    every request and never hit a rate limit.
    """
    from backend.config import settings  # local import: avoid import cycles at startup

    peer = request.client.host if request.client else "127.0.0.1"
    if peer not in settings.trusted_proxies:
        return peer
    real_ip = (request.headers.get("X-Real-IP") or "").strip()
    if real_ip:
        return real_ip
    forwarded = request.headers.get("X-Forwarded-For")
    if forwarded:
        # The right-most entry was appended by our proxy and cannot be forged by the client.
        return forwarded.split(",")[-1].strip()
    return peer
