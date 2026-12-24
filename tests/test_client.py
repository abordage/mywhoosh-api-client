import logging
import threading
import time
import traceback
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime

import httpx
import pytest

from mywhoosh_api_client import (
    APIError,
    Client,
    RateLimitError,
    TransportError,
    WriteOutcomeUnknownError,
)
from mywhoosh_api_client._client import Response
from mywhoosh_api_client._transport import RetryPolicy, _relative_url

BASE_URL = "https://services.mywhoosh.com"


@contextmanager
def _client(
    handler: Callable[[httpx.Request], httpx.Response],
) -> Iterator[Client]:
    http_client = httpx.Client(transport=httpx.MockTransport(handler), base_url=BASE_URL)
    client = Client(http_client=http_client)
    try:
        yield client
    finally:
        client.close()
        http_client.close()


def _call(
    client: Client,
    method: str,
    url: str,
    retry: RetryPolicy,
    **kwargs: object,
) -> Response:
    return client._request(method, url, retry=retry, **kwargs)  # type: ignore[arg-type]


def _assert_detached(exc: BaseException) -> None:
    assert exc.__cause__ is None
    assert exc.__context__ is None
    text = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
    assert "httpx." not in text


def test_success_sets_user_agent() -> None:
    seen: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["user_agent"] = request.headers["User-Agent"]
        seen["url"] = str(request.url)
        return httpx.Response(200, content=b"ok")

    with _client(handler) as client:
        response = _call(client, "GET", "/ping", RetryPolicy.READ)
    assert response.status_code == 200
    assert response.content == b"ok"
    assert seen["user_agent"].startswith("mywhoosh-api-client/")
    assert "(+https://github.com/abordage/mywhoosh-api-client)" in seen["user_agent"]
    assert seen["url"] == "https://services.mywhoosh.com/ping"


@pytest.mark.parametrize(
    ("prefix", "expected_start"),
    [
        ("my-app/1.0", "my-app/1.0 mywhoosh-api-client/"),
        (
            "my-app/1.0 (+https://example.com/contact)",
            "my-app/1.0 (+https://example.com/contact) mywhoosh-api-client/",
        ),
    ],
)
def test_user_agent_prefix_is_prepended(prefix: str, expected_start: str) -> None:
    seen: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["user_agent"] = request.headers["User-Agent"]
        return httpx.Response(200, content=b"ok")

    http_client = httpx.Client(transport=httpx.MockTransport(handler), base_url=BASE_URL)
    client = Client(
        http_client=http_client,
        user_agent_prefix=prefix,
    )
    _call(client, "GET", "/ping", RetryPolicy.READ)
    assert seen["user_agent"].startswith(expected_start)
    assert "(+https://github.com/abordage/mywhoosh-api-client)" in seen["user_agent"]
    client.close()
    http_client.close()


@pytest.mark.parametrize(
    "prefix",
    [
        "my-app",
        "my-app/",
        "/1.0",
        "My App/1.0",
        "my-app/1.0 extra",
        "my-app/1.0 ()",
        "my-app/1.0 (+https://example.com/contact",
        "my-app/1.0 (foo (bar))",
        " my-app/1.0",
        "my-app/1.0 ",
        "my-app/1.0\r\n",
        "my-app/1.0 (контакт)",
    ],
)
def test_user_agent_prefix_must_match_the_documented_format(prefix: str) -> None:
    with pytest.raises(ValueError, match="user_agent_prefix must look like"):
        Client(user_agent_prefix=prefix)


def test_injected_http_client_user_agent_is_replaced() -> None:
    seen: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["user_agent"] = request.headers["User-Agent"]
        return httpx.Response(200, content=b"ok")

    http_client = httpx.Client(
        transport=httpx.MockTransport(handler),
        base_url=BASE_URL,
        headers={"User-Agent": "injected-client/1.0"},
    )
    client = Client(http_client=http_client)
    _call(client, "GET", "/ping", RetryPolicy.READ)
    assert seen["user_agent"].startswith("mywhoosh-api-client/")
    assert "injected-client/1.0" not in seen["user_agent"]
    client.close()
    http_client.close()


def test_client_does_not_accept_base_url() -> None:
    with pytest.raises(TypeError):
        Client(base_url=BASE_URL)  # type: ignore[call-arg]


def test_repr_omits_session_details() -> None:
    http_client = httpx.Client(transport=httpx.MockTransport(lambda _request: httpx.Response(200)))
    client = Client(http_client=http_client)
    assert repr(client) == "Client()"
    client.close()
    http_client.close()


def test_close_is_idempotent_and_blocks_later_requests() -> None:
    with _client(lambda _request: httpx.Response(200)) as client:
        client.close()
        client.close()
        with pytest.raises(TransportError, match="closed"):
            _call(client, "GET", "/ping", RetryPolicy.READ)


def test_owned_http_client_closes_with_context_manager() -> None:
    with Client() as client:
        pass
    with pytest.raises(TransportError, match="closed"):
        _call(client, "GET", "/ping", RetryPolicy.READ)


def test_injected_http_client_stays_open() -> None:
    http_client = httpx.Client(transport=httpx.MockTransport(lambda _request: httpx.Response(200)))
    with Client(http_client=http_client) as client:
        _call(client, "GET", "/ping", RetryPolicy.READ)
    assert not http_client.is_closed
    http_client.close()


def test_float_timeout_is_accepted() -> None:
    http_client = httpx.Client(transport=httpx.MockTransport(lambda _request: httpx.Response(200)))
    client = Client(http_client=http_client, timeout=5.0)
    assert _call(client, "GET", "/ping", RetryPolicy.READ).status_code == 200
    client.close()
    http_client.close()


@pytest.mark.parametrize(
    "url",
    ["https://evil.example.net/x", "http://evil.example.net/x", "//evil.example.net/x"],
)
def test_absolute_url_is_rejected(url: str) -> None:
    with (
        _client(lambda _request: httpx.Response(200)) as client,
        pytest.raises(ValueError, match="relative"),
    ):
        _call(client, "GET", url, RetryPolicy.READ)


def test_foreign_host_is_rejected() -> None:
    with pytest.raises(ValueError, match="client host"):
        _relative_url("https://evil.example.net", "/ping")
    with pytest.raises(ValueError, match="client host"):
        _relative_url("http://services.mywhoosh.com", "/ping")


def test_parallel_requests_do_not_overlap() -> None:
    current = 0
    peak = 0
    guard = threading.Lock()

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal current, peak
        with guard:
            current += 1
            peak = max(peak, current)
        time.sleep(0.05)
        with guard:
            current -= 1
        return httpx.Response(200)

    with _client(handler) as client:
        threads = [
            threading.Thread(
                target=client._request,
                args=("GET", "/ping"),
                kwargs={"retry": RetryPolicy.READ},
            ),
            threading.Thread(
                target=client._request,
                args=("GET", "/ping"),
                kwargs={"retry": RetryPolicy.READ},
            ),
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
    assert peak == 1


def test_retry_after_digits_are_waited(monkeypatch: pytest.MonkeyPatch) -> None:
    sleeps: list[float] = []
    calls = {"count": 0}
    monkeypatch.setattr("mywhoosh_api_client._transport._sleep", sleeps.append)

    def handler(_request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        if calls["count"] == 1:
            return httpx.Response(429, headers={"Retry-After": "2"})
        return httpx.Response(200)

    with _client(handler) as client:
        response = _call(client, "POST", "/write", RetryPolicy.RATE_LIMIT_ONLY)
    assert response.status_code == 200
    assert sleeps == [2.0]


@pytest.mark.parametrize("header", ["1.5", "nan", "inf", "1e9", "-3", "soon", "   "])
def test_non_digit_retry_after_uses_backoff(monkeypatch: pytest.MonkeyPatch, header: str) -> None:
    sleeps: list[float] = []
    calls = {"count": 0}
    monkeypatch.setattr("mywhoosh_api_client._transport._sleep", sleeps.append)

    def handler(_request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        if calls["count"] == 1:
            return httpx.Response(429, headers={"Retry-After": header})
        return httpx.Response(200)

    with _client(handler) as client:
        _call(client, "GET", "/ping", RetryPolicy.READ)
    assert sleeps == [0.5]


def test_future_http_date_is_waited(monkeypatch: pytest.MonkeyPatch) -> None:
    sleeps: list[float] = []
    calls = {"count": 0}
    now = datetime(2026, 12, 21, 12, 0, tzinfo=UTC)
    monkeypatch.setattr("mywhoosh_api_client._transport._sleep", sleeps.append)
    monkeypatch.setattr("mywhoosh_api_client._transport._now", lambda: now)

    def handler(_request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        if calls["count"] == 1:
            return httpx.Response(
                429,
                headers={"Retry-After": "Mon, 21 Dec 2026 12:00:05 GMT"},
            )
        return httpx.Response(200)

    with _client(handler) as client:
        _call(client, "GET", "/ping", RetryPolicy.READ)
    assert sleeps == [5.0]


def test_naive_http_date_is_treated_as_utc(monkeypatch: pytest.MonkeyPatch) -> None:
    sleeps: list[float] = []
    calls = {"count": 0}
    now = datetime(2026, 12, 21, 12, 0, tzinfo=UTC)
    monkeypatch.setattr("mywhoosh_api_client._transport._sleep", sleeps.append)
    monkeypatch.setattr("mywhoosh_api_client._transport._now", lambda: now)

    def handler(_request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        if calls["count"] == 1:
            return httpx.Response(
                429,
                headers={"Retry-After": "Mon, 21 Dec 2026 12:00:03 -0000"},
            )
        return httpx.Response(200)

    with _client(handler) as client:
        _call(client, "GET", "/ping", RetryPolicy.READ)
    assert sleeps == [3.0]


def test_past_http_date_does_not_sleep(monkeypatch: pytest.MonkeyPatch) -> None:
    sleeps: list[float] = []
    calls = {"count": 0}
    monkeypatch.setattr("mywhoosh_api_client._transport._sleep", sleeps.append)

    def handler(_request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        if calls["count"] == 1:
            return httpx.Response(
                429,
                headers={"Retry-After": "Wed, 21 Oct 2015 07:28:00 GMT"},
            )
        return httpx.Response(200)

    with _client(handler) as client:
        _call(client, "GET", "/ping", RetryPolicy.READ)
    assert sleeps == []


def test_retry_after_over_limit_raises_without_sleep(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sleeps: list[float] = []
    monkeypatch.setattr("mywhoosh_api_client._transport._sleep", sleeps.append)

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, headers={"Retry-After": "3600"})

    with _client(handler) as client, pytest.raises(RateLimitError) as caught:
        _call(client, "GET", "/ping", RetryPolicy.READ)
    assert caught.value.status_code == 429
    assert caught.value.retry_after == 3600.0
    assert sleeps == []


def test_cumulative_wait_over_limit_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    sleeps: list[float] = []
    monkeypatch.setattr("mywhoosh_api_client._transport._sleep", sleeps.append)

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, headers={"Retry-After": "40"})

    with _client(handler) as client, pytest.raises(RateLimitError) as caught:
        _call(client, "GET", "/ping", RetryPolicy.READ)
    assert sleeps == [40.0]
    assert caught.value.retry_after == 40.0


@pytest.mark.parametrize(
    ("policy", "attempts"),
    [
        (RetryPolicy.READ, 2),
        (RetryPolicy.RATE_LIMIT_ONLY, 1),
        (RetryPolicy.WRITE, 1),
    ],
)
def test_503_retry_depends_on_policy(
    policy: RetryPolicy,
    attempts: int,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sleeps: list[float] = []
    calls = {"count": 0}
    monkeypatch.setattr("mywhoosh_api_client._transport._sleep", sleeps.append)

    def handler(_request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        if calls["count"] == 1:
            return httpx.Response(503)
        return httpx.Response(200)

    with _client(handler) as client:
        if attempts == 2:
            response = _call(client, "POST", "/read", policy)
            assert response.status_code == 200
            assert calls["count"] == 2
            assert sleeps == [0.5]
        elif policy is RetryPolicy.WRITE:
            with pytest.raises(WriteOutcomeUnknownError) as unknown:
                _call(client, "POST", "/read", policy)
            assert isinstance(unknown.value.__cause__, APIError)
            assert unknown.value.__cause__.status_code == 503
            assert calls["count"] == attempts
            assert sleeps == []
        else:
            with pytest.raises(APIError) as caught:
                _call(client, "POST", "/read", policy)
            assert caught.value.status_code == 503
            assert calls["count"] == attempts
            assert sleeps == []


def test_read_policy_retries_connection_error(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = {"count": 0}
    monkeypatch.setattr("mywhoosh_api_client._transport._sleep", lambda _seconds: None)

    def handler(_request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        if calls["count"] == 1:
            raise httpx.ConnectError("down")
        return httpx.Response(204)

    with _client(handler) as client:
        response = _call(client, "DELETE", "/item", RetryPolicy.READ)
    assert response.status_code == 204
    assert calls["count"] == 2


@pytest.mark.parametrize("failure", ["429", "timeout", "drop"])
def test_write_policy_sends_once(failure: str, monkeypatch: pytest.MonkeyPatch) -> None:
    sleeps: list[float] = []
    calls = {"count": 0}
    monkeypatch.setattr("mywhoosh_api_client._transport._sleep", sleeps.append)

    def handler(_request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        if failure == "429":
            return httpx.Response(429, headers={"Retry-After": "0"})
        if failure == "timeout":
            raise httpx.ReadTimeout("slow")
        raise httpx.ConnectError("down")

    if failure == "429":
        error: type[BaseException] = RateLimitError
    elif failure == "timeout":
        error = WriteOutcomeUnknownError
    else:
        error = TransportError
    with _client(handler) as client, pytest.raises(error):
        client._request("PUT", "/item", retry=RetryPolicy.WRITE)
    assert calls["count"] == 1
    assert sleeps == []


def test_400_is_not_retried() -> None:
    calls = {"count": 0}

    def handler(_request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        return httpx.Response(400)

    with _client(handler) as client, pytest.raises(APIError) as caught:
        _call(client, "GET", "/ping", RetryPolicy.READ)
    assert caught.value.status_code == 400
    assert calls["count"] == 1


def test_exhausted_429_raises_rate_limit_error() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, headers={"Retry-After": "0"})

    with _client(handler) as client, pytest.raises(RateLimitError) as caught:
        _call(client, "GET", "/ping", RetryPolicy.READ)
    assert caught.value.retry_after == 0.0


def test_timeout_is_wrapped() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow")

    with (
        _client(handler) as client,
        pytest.raises(TransportError, match="timed out") as caught,
    ):
        _call(client, "POST", "/write", RetryPolicy.RATE_LIMIT_ONLY)
    _assert_detached(caught.value)


def test_get_retries_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    sleeps: list[float] = []
    calls = {"count": 0}
    monkeypatch.setattr("mywhoosh_api_client._transport._sleep", sleeps.append)

    def handler(_request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        if calls["count"] == 1:
            raise httpx.ReadTimeout("slow")
        return httpx.Response(200)

    with _client(handler) as client:
        response = _call(client, "GET", "/ping", RetryPolicy.READ)
    assert response.status_code == 200
    assert sleeps == [0.5]


def test_timeout_retry_over_limit_stays_transport_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("mywhoosh_api_client._transport.MAX_RETRY_WAIT_SECONDS", 0.1)

    def handler(_request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow")

    with (
        _client(handler) as client,
        pytest.raises(TransportError, match="retry wait exceeds limit") as caught,
    ):
        _call(client, "GET", "/ping", RetryPolicy.READ)
    _assert_detached(caught.value)
    assert not isinstance(caught.value, RateLimitError)


def test_503_retry_over_limit_raises_rate_limit_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sleeps: list[float] = []
    monkeypatch.setattr("mywhoosh_api_client._transport._sleep", sleeps.append)

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, headers={"Retry-After": "3600"})

    with _client(handler) as client, pytest.raises(RateLimitError) as caught:
        _call(client, "GET", "/ping", RetryPolicy.READ)
    assert caught.value.status_code == 503
    assert caught.value.retry_after == 3600.0
    assert sleeps == []
    _assert_detached(caught.value)


def test_query_only_path_is_logged_without_query(caplog: pytest.LogCaptureFixture) -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200)

    with (
        _client(handler) as client,
        caplog.at_level(logging.DEBUG, logger="mywhoosh_api_client"),
    ):
        _call(client, "GET", "?token=secret-token", RetryPolicy.READ)
    assert "secret-token" not in caplog.text
    assert "request GET / attempt 1" in caplog.text


def test_connection_retry_over_limit_stays_transport_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("mywhoosh_api_client._transport.MAX_RETRY_WAIT_SECONDS", 0.1)

    def handler(_request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down")

    with (
        _client(handler) as client,
        pytest.raises(TransportError, match="retry wait exceeds limit") as caught,
    ):
        _call(client, "GET", "/ping", RetryPolicy.READ)
    _assert_detached(caught.value)
    assert not isinstance(caught.value, RateLimitError)


def test_post_does_not_retry_connection_error() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down")

    with (
        _client(handler) as client,
        pytest.raises(TransportError, match="connection failed") as caught,
    ):
        _call(client, "POST", "/write", RetryPolicy.RATE_LIMIT_ONLY)
    _assert_detached(caught.value)


def test_other_http_error_is_wrapped() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        raise httpx.DecodingError("broken")

    with (
        _client(handler) as client,
        pytest.raises(TransportError, match="request failed") as caught,
    ):
        _call(client, "GET", "/ping", RetryPolicy.READ)
    _assert_detached(caught.value)


def test_transport_failure_logs_class_name_without_exception_text(
    caplog: pytest.LogCaptureFixture,
) -> None:
    detail = "signed-url-detail"

    def handler(_request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(detail)

    with (
        _client(handler) as client,
        caplog.at_level(logging.DEBUG, logger="mywhoosh_api_client"),
        pytest.raises(TransportError, match="connection failed"),
    ):
        _call(client, "POST", "/write", RetryPolicy.RATE_LIMIT_ONLY)
    assert "ConnectError" in caplog.text
    assert detail not in caplog.text


def test_logs_omit_secrets(caplog: pytest.LogCaptureFixture) -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200)

    with (
        _client(handler) as client,
        caplog.at_level(logging.DEBUG, logger="mywhoosh_api_client"),
    ):
        _call(
            client,
            "POST",
            "/login?token=secret-token",
            RetryPolicy.RATE_LIMIT_ONLY,
            json={"password": "secret-password"},
        )
    text = caplog.text
    assert "secret-token" not in text
    assert "secret-password" not in text
    assert "Authorization" not in text
    assert "/login" in text


@pytest.mark.parametrize("status_code", [307, 308])
def test_injected_client_does_not_follow_redirects(status_code: int) -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        if request.url.host == "services.mywhoosh.com":
            return httpx.Response(
                status_code,
                headers={"Location": "https://other.example.com/steal"},
            )
        return httpx.Response(200, content=b"followed")

    http_client = httpx.Client(
        transport=httpx.MockTransport(handler),
        base_url=BASE_URL,
        follow_redirects=True,
    )
    client = Client(http_client=http_client)
    try:
        with pytest.raises(APIError) as caught:
            _call(
                client,
                "POST",
                "/login",
                RetryPolicy.RATE_LIMIT_ONLY,
                json={"password": "secret-password"},
            )
        assert caught.value.status_code == status_code
        assert seen == ["https://services.mywhoosh.com/login"]
    finally:
        client.close()
        http_client.close()
