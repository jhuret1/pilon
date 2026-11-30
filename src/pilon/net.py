"""Optional async HTTP helper with a total deadline and conservative retries.

Importing this module needs only the standard library. Constructing HttpClient
requires pilon-discovery[net]. Only GET/HEAD retry; other methods are attempted
once, including POST with an Idempotency-Key. Redirects are always rejected.
Custom transports must cooperate with asyncio cancellation and must not add
their own retries. A blocking transport cannot be forcibly interrupted.
"""
from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import math
from typing import Any, Mapping
from urllib.parse import urlsplit

__all__ = ["HttpClient", "HttpError", "MissingHttpDependencies", "RetryPolicy"]


class MissingHttpDependencies(ImportError):
    """Install the optional net extra before constructing a client."""


class HttpError(RuntimeError):
    """Sanitized failure; never stores URLs, headers, bodies, or raw exceptions."""

    def __init__(self, code: str, *, attempts: int = 0, status_code: int | None = None):
        self.code = code
        self.attempts = attempts
        self.status_code = status_code
        suffix = f" (status {status_code})" if status_code is not None else ""
        super().__init__(f"HTTP request failed: {code}{suffix}; attempts={attempts}")


@dataclass(frozen=True)
class RetryPolicy:
    max_attempts: int = 3
    deadline_seconds: float = 30.0
    timeout_seconds: float = 10.0
    backoff_seconds: float = 0.25
    max_backoff_seconds: float = 2.0
    max_retry_after_seconds: float = 10.0

    def __post_init__(self):
        if type(self.max_attempts) is not int or not 1 <= self.max_attempts <= 10:
            raise ValueError("max_attempts must be an integer between 1 and 10")
        for name in ("deadline_seconds", "timeout_seconds", "backoff_seconds",
                     "max_backoff_seconds", "max_retry_after_seconds"):
            value = getattr(self, name)
            lower = 0 if name not in ("deadline_seconds", "timeout_seconds") else 0.001
            if type(value) not in (int, float) or not math.isfinite(value) or not lower <= value <= 300:
                raise ValueError(f"{name} must be finite and between {lower} and 300 seconds")
        if self.backoff_seconds > self.max_backoff_seconds:
            raise ValueError("backoff_seconds cannot exceed max_backoff_seconds")


class _AttemptFailure(HttpError):
    def __init__(self, code, *, attempts, status_code=None, retryable=False, delay=None):
        super().__init__(code, attempts=attempts, status_code=status_code)
        self.retryable = retryable
        self.delay = delay


def _retry_after(value: str | None) -> float | None:
    if not value:
        return None
    try:
        # RFC delta-seconds are nonnegative decimal integers, not floats.
        if value.strip().isascii() and value.strip().isdigit():
            return float(value.strip())
        date = parsedate_to_datetime(value)
        if date.tzinfo is None:
            return None
        return max(0.0, (date - datetime.now(timezone.utc)).total_seconds())
    except (ValueError, TypeError, OverflowError):
        return None


class HttpClient:
    """Use ``async with HttpClient(...)`` and ``await client.get(url)``.

    Returns an httpx.Response on 2xx. Environment proxies/netrc are disabled;
    authorization is supplied explicitly per request. No shared auth defaults or
    redirect overrides are accepted. Transport injection supports offline tests.
    Reuse a client only inside the event loop in which it was first used.
    """

    def __init__(self, *, policy: RetryPolicy | None = None, transport: Any = None):
        try:
            import httpx
            import tenacity
        except ImportError:
            raise MissingHttpDependencies(
                'Optional HTTP support requires: python -m pip install "pilon-discovery[net]"'
            ) from None
        self.policy = policy if policy is not None else RetryPolicy()
        if not isinstance(self.policy, RetryPolicy):
            raise TypeError("policy must be a RetryPolicy")
        self._httpx = httpx
        self._tenacity = tenacity
        self._client = httpx.AsyncClient(transport=transport, follow_redirects=False, trust_env=False,
                                       timeout=self.policy.timeout_seconds)

    async def __aenter__(self):
        await self._client.__aenter__()
        return self

    async def __aexit__(self, *exc):
        await self._client.__aexit__(*exc)

    async def aclose(self) -> None:
        await self._client.aclose()

    async def get(self, url: str, **kwargs):
        return await self.request("GET", url, **kwargs)

    async def post(self, url: str, **kwargs):
        return await self.request("POST", url, **kwargs)

    async def request(self, method: str, url: str, *, headers: Mapping[str, str] | None = None,
                      params: Any = None, json: Any = None, content: str | bytes | None = None):
        """Bound the entire operation, including response reading and retry waits.

        Retry-After (seconds or HTTP-date) is respected if it fits both the wait
        cap and remaining deadline. Otherwise fail without retrying early.
        Timeout/network failures and 408/429/500/502/503/504 are retried only for
        GET/HEAD. Caller cancellation propagates unchanged.
        """
        valid = False
        try:
            parts = urlsplit(url)
            valid = (type(url) is str and parts.scheme in ("http", "https") and bool(parts.hostname)
                     and parts.username is None and parts.password is None and not parts.fragment
                     and not any(ord(c) < 33 or ord(c) == 127 for c in url))
            _ = parts.port
        except (ValueError, TypeError):
            valid = False
        if not valid:
            raise HttpError("invalid_url")
        if not isinstance(method, str) or method.upper() not in {
                "GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"}:
            raise HttpError("invalid_method")
        method = method.upper()
        policy = self.policy
        attempts = 0
        retry_allowed = method in {"GET", "HEAD"}
        loop = asyncio.get_running_loop()
        deadline = loop.time() + policy.deadline_seconds
        tenacity = self._tenacity
        httpx = self._httpx

        def wait(state):
            error = state.outcome.exception()
            delay = error.delay
            if delay is None:
                delay = min(policy.max_backoff_seconds, policy.backoff_seconds * 2 ** (state.attempt_number - 1))
            if delay >= deadline - loop.time():
                raise HttpError("deadline_exceeded", attempts=attempts) from None
            return delay

        retrying = tenacity.AsyncRetrying(
            stop=tenacity.stop_after_attempt(policy.max_attempts if retry_allowed else 1),
            retry=tenacity.retry_if_exception(lambda e: isinstance(e, _AttemptFailure) and e.retryable),
            wait=wait, reraise=True,
        )
        failure = None
        try:
            async with asyncio.timeout(policy.deadline_seconds):
                async for attempt in retrying:
                    with attempt:
                        remaining = deadline - loop.time()
                        if remaining <= 0:
                            raise HttpError("deadline_exceeded", attempts=attempts)
                        attempts += 1
                        error = None
                        try:
                            response = await self._client.request(
                                method, url, headers=headers, params=params, json=json, content=content,
                                timeout=min(policy.timeout_seconds, remaining), follow_redirects=False,
                            )
                        except (httpx.TimeoutException, httpx.NetworkError, httpx.RemoteProtocolError):
                            error = _AttemptFailure("transport_error", attempts=attempts,
                                                    retryable=retry_allowed)
                        except Exception:
                            error = _AttemptFailure("request_error", attempts=attempts)
                        # Raise outside the handler so a secret-bearing original
                        # exception is not retained as __context__.
                        if error is not None:
                            raise error
                        status = response.status_code
                        if 200 <= status < 300:
                            return response
                        delay = _retry_after(response.headers.get("Retry-After"))
                        await response.aclose()
                        retryable = retry_allowed and status in {408, 429, 500, 502, 503, 504}
                        code = "redirect_rejected" if 300 <= status < 400 else "http_status"
                        if retryable and delay is not None and delay > policy.max_retry_after_seconds:
                            code, retryable = "retry_after_exceeds_budget", False
                        raise _AttemptFailure(code, attempts=attempts, status_code=status,
                                              retryable=retryable, delay=delay)
        except TimeoutError:
            failure = HttpError("deadline_exceeded", attempts=attempts)
        except HttpError as exc:
            failure = HttpError(exc.code, attempts=attempts, status_code=exc.status_code)
        if failure is not None:
            raise failure
        raise HttpError("request_error", attempts=attempts)
