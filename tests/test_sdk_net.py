import asyncio
import builtins
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
import importlib.util
import math
import socket
import sys
import traceback

import pytest

from pilon.net import HttpClient, HttpError, MissingHttpDependencies, RetryPolicy


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    original_connect = socket.socket.connect

    def forbidden(*args, **kwargs):
        pytest.fail("HTTP helper tests must not use the network")

    def connect(sock, address):
        # Windows asyncio creates its wake-up socketpair over loopback.
        if isinstance(address, tuple) and address[0] == "127.0.0.1":
            return original_connect(sock, address)
        forbidden()

    monkeypatch.setattr(socket, "getaddrinfo", forbidden)
    monkeypatch.setattr(socket.socket, "connect", connect)


@pytest.fixture
def httpx():
    pytest.importorskip("tenacity")
    return pytest.importorskip("httpx")


@pytest.mark.parametrize("missing", ["httpx", "tenacity"])
def test_optional_imports_are_lazy_and_missing_extra_is_actionable(monkeypatch, missing):
    import pilon.net as net
    original = builtins.__import__
    seen = []

    def guarded(name, *args, **kwargs):
        if name == missing:
            seen.append(name)
            raise ImportError("secret dependency path")
        return original(name, *args, **kwargs)

    with monkeypatch.context() as scoped:
        scoped.setattr(builtins, "__import__", guarded)
        spec = importlib.util.spec_from_file_location("pilon_net_optional_probe", net.__file__)
        probe = importlib.util.module_from_spec(spec)
        scoped.setitem(sys.modules, spec.name, probe)
        spec.loader.exec_module(probe)
        assert seen == []
        with pytest.raises(probe.MissingHttpDependencies, match=r"pilon-discovery\[net\]") as caught:
            probe.HttpClient()
        assert "secret" not in str(caught.value)


@pytest.mark.parametrize("kwargs", [
    {"max_attempts": 0}, {"max_attempts": 11}, {"max_attempts": True},
    {"deadline_seconds": 0}, {"deadline_seconds": math.inf},
    {"timeout_seconds": math.nan}, {"timeout_seconds": None},
    {"backoff_seconds": -1}, {"max_retry_after_seconds": 301},
    {"backoff_seconds": 3, "max_backoff_seconds": 2},
])
def test_policy_is_finite_and_bounded(kwargs):
    with pytest.raises(ValueError):
        RetryPolicy(**kwargs)


def test_get_retries_transient_status_and_returns_response(httpx):
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(503 if len(requests) == 1 else 200, json={"ok": True})

    async def run():
        async with HttpClient(transport=httpx.MockTransport(handler),
                              policy=RetryPolicy(backoff_seconds=0)) as client:
            response = await client.get("https://example.test/items", params={"page": 2})
            assert response.json() == {"ok": True}
    asyncio.run(run())
    assert len(requests) == 2
    assert all(r.url.params["page"] == "2" for r in requests)
    assert all(0 < r.extensions["timeout"]["read"] <= 10 for r in requests)


@pytest.mark.parametrize("status", [408, 429, 500, 502, 503, 504])
def test_safe_methods_retry_only_bounded_attempts(httpx, status):
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(status)

    async def run():
        async with HttpClient(transport=httpx.MockTransport(handler),
                              policy=RetryPolicy(max_attempts=2, backoff_seconds=0)) as client:
            with pytest.raises(HttpError) as caught:
                await client.request("HEAD", "https://example.test/")
            assert caught.value.attempts == 2
            assert caught.value.status_code == status
    asyncio.run(run())
    assert len(calls) == 2


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE", "OPTIONS"])
@pytest.mark.parametrize("transport_failure", [False, True])
def test_other_methods_never_silently_retry(httpx, method, transport_failure):
    calls = []

    def handler(request):
        calls.append(request)
        if transport_failure:
            raise httpx.ReadTimeout("sensitive response payload", request=request)
        return httpx.Response(503, headers={"Retry-After": "0"})

    async def run():
        async with HttpClient(transport=httpx.MockTransport(handler)) as client:
            with pytest.raises(HttpError) as caught:
                await client.request(method, "https://example.test/", json={"mutation": True},
                                     headers={"Idempotency-Key": "does-not-enable-retry"})
            assert caught.value.attempts == 1
    asyncio.run(run())
    assert len(calls) == 1


def test_transient_network_failure_retried_but_unexpected_error_is_sanitized(httpx):
    calls = []

    def handler(request):
        calls.append(request)
        if len(calls) == 1:
            raise httpx.ConnectError("TOKEN-secret", request=request)
        raise RuntimeError("TOKEN-secret")

    async def run():
        url = "https://example.test/TOKEN-secret?token=TOKEN-secret"
        headers = {"Authorization": "Bearer TOKEN-secret"}
        async with HttpClient(transport=httpx.MockTransport(handler),
                              policy=RetryPolicy(backoff_seconds=0)) as client:
            with pytest.raises(HttpError) as caught:
                await client.get(url, headers=headers)
            error = caught.value
            assert error.code == "request_error"
            assert error.attempts == 2
            assert error.__cause__ is None and error.__context__ is None
            assert "TOKEN-secret" not in str(error)
            assert "TOKEN-secret" not in repr(vars(error))
            assert "TOKEN-secret" not in "".join(traceback.format_exception(error))
    asyncio.run(run())
    assert len(calls) == 2


@pytest.mark.parametrize("status", [301, 302, 307, 308, 400, 401, 403, 404, 422, 501])
def test_redirect_and_permanent_errors_do_not_retry_or_leak_auth(httpx, status):
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(status, headers={"Location": "https://attacker.test/TOKEN-secret"},
                              text="TOKEN-secret")

    async def run():
        async with HttpClient(transport=httpx.MockTransport(handler)) as client:
            with pytest.raises(HttpError) as caught:
                await client.get("https://example.test/?key=TOKEN-secret",
                                 headers={"Authorization": "Bearer TOKEN-secret"})
            assert caught.value.status_code == status
            assert "TOKEN-secret" not in str(caught.value)
    asyncio.run(run())
    assert len(calls) == 1 and calls[0].url.host == "example.test"


@pytest.mark.parametrize("url", ["ftp://example.test/", "https://u:secret@example.test/",
                                 "https://example.test:bad/", "https://example.test/#secret",
                                 "https://example.test/\nsecret", "not-a-url", None])
def test_bad_urls_rejected_before_transport(httpx, url):
    def handler(request):
        pytest.fail("Invalid URL reached transport")

    async def run():
        async with HttpClient(transport=httpx.MockTransport(handler)) as client:
            with pytest.raises(HttpError, match="invalid_url") as caught:
                await client.get(url)
            assert caught.value.attempts == 0
            assert "secret" not in str(caught.value)
    asyncio.run(run())


@pytest.mark.parametrize("header", ["1", "date", "nonsense"])
def test_retry_after_seconds_date_and_invalid_header(httpx, monkeypatch, header):
    import tenacity
    waits, calls = [], []
    if header == "date":
        header = format_datetime(datetime.now(timezone.utc) + timedelta(seconds=5), usegmt=True)
    original = tenacity.AsyncRetrying

    async def fake_sleep(delay):
        waits.append(float(delay))

    monkeypatch.setattr(tenacity, "AsyncRetrying", lambda **kw: original(sleep=fake_sleep, **kw))

    def handler(request):
        calls.append(request)
        return httpx.Response(429 if len(calls) == 1 else 200, headers={"Retry-After": header})

    async def run():
        async with HttpClient(transport=httpx.MockTransport(handler)) as client:
            assert (await client.get("https://example.test/")).status_code == 200
    asyncio.run(run())
    assert len(waits) == 1
    if header == "1":
        assert waits == [1]
    elif header == "nonsense":
        assert waits == [0.25]
    else:
        assert 3 <= waits[0] <= 5


@pytest.mark.parametrize("header,deadline,code", [
    ("20", 30, "retry_after_exceeds_budget"),
    ("9" * 5000, 30, "retry_after_exceeds_budget"),
    ("2", 0.1, "deadline_exceeded"),
])
def test_retry_after_never_retries_earlier_than_server_requested(httpx, header, deadline, code):
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(429, headers={"Retry-After": header})

    async def run():
        async with HttpClient(transport=httpx.MockTransport(handler),
                              policy=RetryPolicy(deadline_seconds=deadline)) as client:
            with pytest.raises(HttpError) as caught:
                await client.get("https://example.test/")
            assert caught.value.code == code
    asyncio.run(run())
    assert len(calls) == 1


def test_total_deadline_cancels_active_request(httpx):
    cancelled = []

    async def handler(request):
        try:
            await asyncio.sleep(10)
        finally:
            cancelled.append(True)

    async def run():
        async with HttpClient(transport=httpx.MockTransport(handler),
                              policy=RetryPolicy(deadline_seconds=0.02)) as client:
            with pytest.raises(HttpError) as caught:
                await asyncio.wait_for(client.get("https://example.test/"), timeout=1)
            assert caught.value.code == "deadline_exceeded"
            assert caught.value.attempts == 1
    asyncio.run(run())
    assert cancelled == [True]


def test_deadline_includes_streaming_body_and_closes_response(httpx):
    closed = []

    class SlowBody(httpx.AsyncByteStream):
        async def __aiter__(self):
            while True:
                yield b"."
                await asyncio.sleep(0.005)

        async def aclose(self):
            closed.append(True)

    async def handler(request):
        return httpx.Response(200, stream=SlowBody())

    async def run():
        async with HttpClient(transport=httpx.MockTransport(handler),
                              policy=RetryPolicy(deadline_seconds=0.02)) as client:
            with pytest.raises(HttpError, match="deadline_exceeded"):
                await asyncio.wait_for(client.get("https://example.test/"), timeout=1)
    asyncio.run(run())
    assert closed == [True]


def test_external_cancellation_is_not_retried_or_converted(httpx):
    calls = []

    async def handler(request):
        calls.append(request)
        raise asyncio.CancelledError()

    async def run():
        async with HttpClient(transport=httpx.MockTransport(handler)) as client:
            with pytest.raises(asyncio.CancelledError):
                await client.get("https://example.test/")
    asyncio.run(run())
    assert len(calls) == 1


def test_environment_auth_is_disabled_and_headers_do_not_persist(httpx, monkeypatch):
    monkeypatch.setenv("HTTP_PROXY", "http://secret:secret@proxy.invalid")
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(200)

    async def run():
        async with HttpClient(transport=httpx.MockTransport(handler)) as client:
            assert client._client.trust_env is False
            await client.get("https://first.test/", headers={"Authorization": "Bearer secret"})
            await client.get("https://second.test/")
    asyncio.run(run())
    assert calls[0].headers["Authorization"] == "Bearer secret"
    assert "Authorization" not in calls[1].headers
