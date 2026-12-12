import hashlib
import ipaddress
import math
import os
import threading
import time
from collections import defaultdict, deque

from fastapi import HTTPException, Request, status

# Strict loopback-only default outside Docker (IPv4-aligned with FORWARDED_ALLOW_IPS).
# In Docker Compose, TRUSTED_PROXY_CIDRS is narrowed to the environment's internal Nginx bridge subnet.
DEFAULT_TRUSTED_PROXY_CIDRS = "127.0.0.1/32"


def _parse_trusted_networks() -> list[ipaddress._BaseNetwork]:
    raw = os.getenv("TRUSTED_PROXY_CIDRS", DEFAULT_TRUSTED_PROXY_CIDRS)
    networks: list[ipaddress._BaseNetwork] = []
    for item in raw.split(","):
        token = item.strip()
        if not token:
            continue
        try:
            networks.append(ipaddress.ip_network(token, strict=False))
        except ValueError:
            continue
    return networks


def _is_trusted_proxy(ip_str: str | None, networks: list[ipaddress._BaseNetwork]) -> bool:
    if not ip_str:
        return False
    try:
        addr = ipaddress.ip_address(ip_str.strip())
    except ValueError:
        return False
    return any(addr in net for net in networks)


def get_client_ip(request: Request) -> str:
    """Resolve client IP safely, trusting forwarding headers only from trusted proxies.

    Walks X-Forwarded-For from right to left and returns the first untrusted hop so
    a client cannot spoof its IP by prepending fake X-Forwarded-For values.
    """
    peer_ip = request.client.host if request.client else None
    networks = _parse_trusted_networks()

    if not _is_trusted_proxy(peer_ip, networks):
        return peer_ip or "unknown"

    xff = request.headers.get("x-forwarded-for", "")
    if xff:
        hops = [part.strip() for part in xff.split(",") if part.strip()]
        for hop in reversed(hops):
            try:
                ipaddress.ip_address(hop)
            except ValueError:
                continue
            if not _is_trusted_proxy(hop, networks):
                return hop
        if hops:
            return hops[0]

    x_real_ip = request.headers.get("x-real-ip", "").strip()
    if x_real_ip:
        try:
            ipaddress.ip_address(x_real_ip)
            return x_real_ip
        except ValueError:
            pass

    return peer_ip or "unknown"


class SlidingWindowRateLimiter:
    """Thread-safe in-process sliding-window rate limiter for single-worker deployments.

    Note: Multi-worker or multi-replica deployments must replace this store with Redis.
    """

    def __init__(self, time_fn=time.monotonic, prune_interval: int = 256):
        self._time_fn = time_fn
        self._prune_interval = max(1, prune_interval)
        self._lock = threading.Lock()
        self._buckets: dict[str, deque[float]] = defaultdict(deque)
        self._bucket_expires_at: dict[str, float] = {}
        self._ops = 0

    def reset(self) -> None:
        with self._lock:
            self._buckets.clear()
            self._bucket_expires_at.clear()
            self._ops = 0

    def bucket_count(self) -> int:
        with self._lock:
            return len(self._buckets)

    def _prune_expired_locked(self, now: float) -> None:
        expired = [k for k, exp in self._bucket_expires_at.items() if exp <= now]
        for k in expired:
            self._buckets.pop(k, None)
            self._bucket_expires_at.pop(k, None)

    def check(self, key: str, max_requests: int, window_seconds: int) -> tuple[bool, int]:
        now = self._time_fn()
        cutoff = now - window_seconds
        with self._lock:
            self._ops += 1
            if self._ops % self._prune_interval == 0:
                self._prune_expired_locked(now)

            q = self._buckets.get(key)
            if q is not None:
                while q and q[0] <= cutoff:
                    q.popleft()
                if not q:
                    self._buckets.pop(key, None)
                    self._bucket_expires_at.pop(key, None)
                    q = None

            if q is not None and len(q) >= max_requests:
                retry_after = max(1, math.ceil(q[0] + window_seconds - now))
                return False, retry_after

            if q is None:
                q = deque()
                self._buckets[key] = q
            q.append(now)
            self._bucket_expires_at[key] = now + window_seconds
            return True, 0


rate_limiter = SlidingWindowRateLimiter()


def _positive_int_env(name: str, default: int) -> int:
    raw = os.getenv(name, "").strip()
    if raw:
        try:
            value = int(raw)
            if value > 0:
                return value
        except ValueError:
            pass
    return default


def rate_limit_dependency(
    scope: str,
    default_max: int,
    default_window_seconds: int,
    *,
    account_field: str | None = None,
    default_account_max: int | None = None,
):
    max_env = f"RATE_LIMIT_{scope.upper()}_MAX"
    win_env = f"RATE_LIMIT_{scope.upper()}_WINDOW_SECONDS"
    acct_max_env = f"RATE_LIMIT_{scope.upper()}_ACCOUNT_MAX"

    async def _dependency(request: Request) -> None:
        if os.getenv("RATE_LIMIT_ENABLED", "true").strip().lower() == "false":
            return
        max_requests = _positive_int_env(max_env, default_max)
        window_seconds = _positive_int_env(win_env, default_window_seconds)
        client_ip = get_client_ip(request)

        # Combined IP + account-based protection when account_field is configured:
        # prevents one user's typos from locking out colleagues sharing a site NAT IP,
        # while enforcing strict per-account brute-force protection.
        if account_field and default_account_max is not None:
            account_value = None
            try:
                body = await request.json()
                if isinstance(body, dict):
                    raw_val = body.get(account_field)
                    if isinstance(raw_val, str) and raw_val.strip():
                        account_value = raw_val.strip().lower()
            except Exception:
                account_value = None

            if account_value:
                acct_max = _positive_int_env(acct_max_env, default_account_max)
                account_digest = hashlib.sha256(account_value.encode("utf-8")).hexdigest()[:32]
                allowed_acct, retry_acct = rate_limiter.check(
                    key=f"{scope}:acct:{client_ip}:{account_digest}",
                    max_requests=acct_max,
                    window_seconds=window_seconds,
                )
                if not allowed_acct:
                    raise HTTPException(
                        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                        detail="Too many requests. Please try again later.",
                        headers={"Retry-After": str(retry_acct)},
                    )

        allowed, retry_after = rate_limiter.check(
            key=f"{scope}:{client_ip}",
            max_requests=max_requests,
            window_seconds=window_seconds,
        )
        if not allowed:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many requests. Please try again later.",
                headers={"Retry-After": str(retry_after)},
            )

    return _dependency
