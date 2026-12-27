import threading
import time
from collections import deque
from fastapi import HTTPException

_windows = {}
_lock = threading.Lock()


def enforce_rpm(key_hash: str, rpm: int):
    now = time.monotonic()
    cutoff = now - 60.0
    with _lock:
        bucket = _windows.setdefault(key_hash, deque())
        while bucket and bucket[0] <= cutoff:
            bucket.popleft()
        if len(bucket) >= rpm:
            retry_after = max(1, int(60 - (now - bucket[0])))
            raise HTTPException(status_code=429,
                detail={"error": "rate_limit_exceeded", "message": f"Limit is {rpm} requests per minute"},
                headers={"Retry-After": str(retry_after)})
        bucket.append(now)


def reset_limits():
    with _lock:
        _windows.clear()
