"""Synchronous client. One request at a time."""

from __future__ import annotations

import math
import threading
import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING, Self, TypeVar

import httpx

from mywhoosh_api_client._activities import (
    ACTIVITIES_BASE_URL,
    ACTIVITIES_PATH,
    DOWNLOAD_PATH,
    parse_activities,
    parse_download_url,
)
from mywhoosh_api_client._errors import (
    APIError,
    AuthenticationError,
    ResponseError,
    TokenRejectedError,
    TransportError,
)
from mywhoosh_api_client._file import download_fit_file
from mywhoosh_api_client._login import LOGIN_ACTION, LOGIN_PATH, parse_login
from mywhoosh_api_client._models import Activity, ActivityPage, LoginResult, Profile
from mywhoosh_api_client._payload import json_object
from mywhoosh_api_client._profile import (
    PROFILE_ACTION,
    PROFILE_PATH,
    PROFILE_WRITE_ACTION,
    changed_profile_payload,
    parse_profile,
    player_data_text,
    profile_already_matches,
    require_writable_profile,
    unconfirmed_field,
)
from mywhoosh_api_client._session import MemorySessionStore, Session, SessionStore
from mywhoosh_api_client._transport import (
    DEFAULT_TIMEOUT,
    RetryPolicy,
    send,
    validate_user_agent_prefix,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator
    from types import TracebackType

DEFAULT_BASE_URL = "https://services.mywhoosh.com"
DEFAULT_PLATFORM = "Android"
DEFAULT_DEVICE_NAME = "mywhoosh-api-client"
_MISSING_WHOOSH_ID = (
    "whoosh_id is missing from the session; log in again with a SessionStore that saves whoosh_id"
)
_T = TypeVar("_T")


@dataclass(frozen=True, slots=True)
class Response:
    """A completed HTTP response. Headers and the raw client are not exposed."""

    status_code: int
    content: bytes


class Client:
    """Log in to one MyWhoosh account and send requests for that session.

    Paths must be relative. An absolute URL is rejected so the token cannot be
    sent to another host. Redirects are not followed, even when an injected
    ``http_client`` would follow them. ``platform`` defaults to ``Android``. ``device_name``
    defaults to ``mywhoosh-api-client``. ``user_agent_prefix`` is an optional
    ``name/version`` prefix, with an optional contact comment, prepended to the
    library User-Agent. A User-Agent on an injected ``http_client`` is replaced.
    """

    def __init__(
        self,
        *,
        http_client: httpx.Client | None = None,
        timeout: httpx.Timeout | float | None = None,
        session_store: SessionStore | None = None,
        platform: str = DEFAULT_PLATFORM,
        device_name: str = DEFAULT_DEVICE_NAME,
        user_agent_prefix: str | None = None,
        reauth_on_401: bool = False,
    ) -> None:
        _require_label("platform", platform)
        _require_label("device_name", device_name)
        if user_agent_prefix is not None:
            validate_user_agent_prefix(user_agent_prefix)
        self._timeout = DEFAULT_TIMEOUT if timeout is None else timeout
        self._lock = threading.RLock()
        self._closed = False
        self._owns_http_client = http_client is None
        self._http = http_client if http_client is not None else httpx.Client()
        self._session_store = session_store if session_store is not None else MemorySessionStore()
        self._platform = platform
        self._device_name = device_name
        self._user_agent_prefix = user_agent_prefix
        self._reauth_on_401 = reauth_on_401
        self._credentials: tuple[str, str] | None = None

    def __repr__(self) -> str:
        return "Client()"

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        _exc_type: type[BaseException] | None,
        _exc: BaseException | None,
        _traceback: TracebackType | None,
    ) -> None:
        self.close()

    def close(self) -> None:
        """Close the HTTP client this object created. An injected client stays open."""
        with self._lock:
            if self._closed:
                return
            self._closed = True
            self._credentials = None
            if self._owns_http_client:
                self._http.close()

    def login(self, username: str, password: str) -> LoginResult:
        """Log in and store the access token. The password is not written to logs."""
        with self._lock:
            self._require_ready()
            result = self._login(username, password)
            self._credentials = (username, password) if self._reauth_on_401 else None
            return result

    def logout(self) -> None:
        """Clear the stored token and Whoosh id. The device id stays.

        A server logout path is not called yet.
        """
        with self._lock:
            self._require_ready()
            session = self._session_store.load()
            if session is not None and (
                session.access_token is not None or session.whoosh_id is not None
            ):
                self._session_store.save(Session(device_id=session.device_id))
            self._credentials = None

    def has_access_token(self) -> bool:
        """Return whether a non-empty access token is stored.

        This does not check expiry or revocation. The application must still
        handle ``AuthenticationError`` on a later request.
        """
        with self._lock:
            self._require_ready()
            token = self._access_token()
            return token is not None and token != ""

    def list_activities(self, *, page: int = 1, limit: int = 20) -> ActivityPage:
        """Return one page of activities, newest first.

        On 2026-12-22 the server returned the same records for ``limit`` 3, 10,
        20 and 100, so the server chooses the page size. A page after the last
        page raises ``ResponseError``. Use ``iter_activities`` to read the full
        list. ``distance_km`` is kilometres. ``duration`` is the server value
        and may differ from the duration shown in the official app.
        """
        page = _require_positive_int("page", page)
        limit = _require_positive_int("limit", limit)
        with self._lock:
            self._require_ready(token=True)
            return self._with_reauth(lambda: self._read_activities(page, limit))

    def download_fit(self, activity: Activity) -> bytes:
        """Download the original FIT file of one activity.

        ``activity.activity_file_id`` must be present. The session must contain
        ``whoosh_id``. The file host does not receive the access token. Only the
        FIT header size and the declared length are checked. The CRC is not
        verified. The returned bytes are the original file.
        """
        with self._lock:
            self._require_ready(token=True)
            file_id = activity.activity_file_id
            if file_id is None or file_id == "":
                raise ValueError("activity has no activity_file_id")
            return self._with_reauth(lambda: self._read_fit(file_id))

    def get_profile(self) -> Profile:
        """Return the account profile.

        The session must contain ``whoosh_id``. A custom ``SessionStore`` must
        save that field. If it is missing, log in again with a store that keeps
        ``whoosh_id``. The request is ``POST`` with read action 1052. Weight is
        kilograms, height is centimetres, FTP and power are watts, heart rate
        is beats per minute. For those measures zero is ``None``. Totals and
        progress keep zero. ``gender`` uses codes confirmed as male on one live
        account on 2026-12-22; female comes from published registration notes.
        On 2026-12-22 an invalid token returned HTTP 426 for this read.
        """
        with self._lock:
            self._require_ready(token=True)
            return self._with_reauth(self._read_profile)

    def update_profile(
        self,
        *,
        ftp_watts: float | None = None,
        weight_kg: float | None = None,
        height_cm: float | None = None,
    ) -> Profile:
        """Write FTP, weight or height and return the confirmed profile.

        ``None`` leaves a field unchanged. Values must be real: FTP and weight
        affect the race category, and MyWhoosh rules forbid changing weight or
        height during a competition. The server accepts the profile only as a
        whole. Do not call this during a ride or while the official app is
        open: changes made between the read and the write are lost. Confirmed
        weight and height (``VerifiedWeight``, ``VerifiedHeight``) are not
        changed. A live write on 2026-12-22 applied FTP, height and weight and
        restored the original values.

        The session must contain ``whoosh_id``. The method reads the raw
        profile, changes only the given fields, sends one ``PUT`` with action
        1051 and reads the profile again. The ``PUT`` is not retried after a
        timeout, a dropped connection, HTTP 429 or a 5xx response. An explicit
        HTTP 401 or 426 on the ``PUT`` can trigger one new login and one retry
        when ``reauth_on_401`` is on.
        """
        ftp_watts = _optional_positive("ftp_watts", ftp_watts)
        weight_kg = _optional_positive("weight_kg", weight_kg)
        height_cm = _optional_positive("height_cm", height_cm)
        if ftp_watts is None and weight_kg is None and height_cm is None:
            raise ValueError("at least one of ftp_watts, weight_kg, height_cm is required")
        with self._lock:
            self._require_ready(token=True)
            return self._update_profile(
                ftp_watts=ftp_watts,
                weight_kg=weight_kg,
                height_cm=height_cm,
            )

    def iter_activities(self) -> Iterator[Activity]:
        """Yield every activity, newest first, requesting pages as they are read.

        The first request is sent on the first ``next()``. A repeated ``id`` is
        skipped. Reading stops when the requested page is greater than or equal
        to ``total_pages``, or when a page is empty. The page after the last
        page is not requested. ``total_pages`` is taken from the latest
        response. A non-empty page without ``total_pages``, or with a
        ``current_page`` that does not match the requested page, raises
        ``ResponseError``. An error on a later page is raised as is; records
        already yielded stay with the caller. If an activity is deleted while
        reading, a record can be skipped or the next request can raise
        ``ResponseError``. The client cannot avoid that skip. Start the read
        again in that case.
        """
        seen: set[str] = set()
        page_number = 1
        while True:
            page = self.list_activities(page=page_number)
            if not page.activities:
                return
            if page.total_pages is None:
                raise ResponseError("activities response is incomplete: data.totalPages")
            if page.current_page is None:
                raise ResponseError("activities response is incomplete: data.currentPage")
            if page.current_page != page_number:
                raise ResponseError("activities current_page does not match the requested page")
            for activity in page.activities:
                if activity.id in seen:
                    continue
                seen.add(activity.id)
                yield activity
            if page_number >= page.total_pages:
                return
            page_number += 1

    def _login(self, username: str, password: str) -> LoginResult:
        device_id = self._device_id_for_login()
        body: dict[str, object] = {
            "Username": username,
            "Password": password,
            "Action": LOGIN_ACTION,
            "CorrelationId": str(uuid.uuid4()),
            "DeviceId": device_id,
            "Authorization": "",
            "Platform": self._platform,
            "DeviceName": self._device_name,
        }
        try:
            response = self._request(
                "POST",
                LOGIN_PATH,
                json=body,
                authorize=False,
                retry=RetryPolicy.RATE_LIMIT_ONLY,
            )
        except APIError as exc:
            if exc.status_code == 401:
                raise AuthenticationError("login failed") from exc
            raise
        access_token, whoosh_id = parse_login(response.content)
        self._session_store.save(
            Session(
                device_id=device_id,
                access_token=access_token,
                whoosh_id=whoosh_id,
            )
        )
        return LoginResult(whoosh_id=whoosh_id)

    def _read_activities(self, page: int, limit: int) -> ActivityPage:
        response = self._authorized_request(
            "POST",
            ACTIVITIES_PATH,
            json={"page": page, "limit": limit, "sortDate": "DESC"},
            base_url=ACTIVITIES_BASE_URL,
            retry=RetryPolicy.READ,
        )
        return parse_activities(response.content)

    def _read_profile(self) -> Profile:
        return parse_profile(self._load_profile_payload())

    def _load_profile_payload(self) -> dict[str, object]:
        session, whoosh_id = self._session_with_whoosh_id()
        body = {
            "WhooshId": whoosh_id,
            "Action": PROFILE_ACTION,
            "CorrelationId": str(uuid.uuid4()),
            "DeviceId": session.device_id,
            "Authorization": "",
        }
        response = self._authorized_request(
            "POST",
            PROFILE_PATH,
            json=body,
            retry=RetryPolicy.READ,
            rejected=frozenset({426}),
        )
        return json_object(response.content, "profile")

    def _update_profile(
        self,
        *,
        ftp_watts: float | None,
        weight_kg: float | None,
        height_cm: float | None,
    ) -> Profile:
        payload = self._with_reauth(self._load_profile_payload)
        current = parse_profile(payload)
        require_writable_profile(payload)
        if profile_already_matches(
            current, ftp_watts=ftp_watts, weight_kg=weight_kg, height_cm=height_cm
        ):
            return current
        changed = changed_profile_payload(
            payload, ftp_watts=ftp_watts, weight_kg=weight_kg, height_cm=height_cm
        )
        player_data = player_data_text(changed)
        write_failed = False
        try:
            self._with_reauth(lambda: self._write_profile(player_data))
        except TransportError:
            write_failed = True
        if write_failed:
            raise TransportError("profile update outcome is unknown; read the profile again")
        confirm_failed = False
        confirmed: Profile | None = None
        try:
            confirmed = parse_profile(self._with_reauth(self._load_profile_payload))
        except (APIError, AuthenticationError, ResponseError, TransportError):
            confirm_failed = True
        if confirm_failed or confirmed is None:
            raise ResponseError("profile update was sent but not confirmed")
        mismatch = unconfirmed_field(
            confirmed, ftp_watts=ftp_watts, weight_kg=weight_kg, height_cm=height_cm
        )
        if mismatch is not None:
            raise ResponseError(f"profile update was not confirmed: {mismatch}")
        return confirmed

    def _write_profile(self, player_data: str) -> None:
        session, whoosh_id = self._session_with_whoosh_id()
        body = {
            "WhooshId": whoosh_id,
            "Action": PROFILE_WRITE_ACTION,
            "CorrelationId": str(uuid.uuid4()),
            "DeviceId": session.device_id,
            "Authorization": "",
            "PlayerData": player_data,
        }
        self._authorized_request(
            "PUT",
            PROFILE_PATH,
            json=body,
            retry=RetryPolicy.NEVER,
            rejected=frozenset({426}),
        )

    def _read_fit(self, file_id: str) -> bytes:
        _session, whoosh_id = self._session_with_whoosh_id()
        response = self._authorized_request(
            "POST",
            DOWNLOAD_PATH,
            json={"key": whoosh_id, "fileId": file_id},
            base_url=ACTIVITIES_BASE_URL,
            retry=RetryPolicy.READ,
        )
        url = parse_download_url(response.content)
        return download_fit_file(
            self._http,
            url,
            timeout=self._timeout,
            user_agent_prefix=self._user_agent_prefix,
        )

    def _with_reauth(self, operation: Callable[[], _T]) -> _T:
        try:
            return operation()
        except TokenRejectedError as exc:
            rejected = exc
        if self._credentials is not None:
            self._login(*self._credentials)
            try:
                return operation()
            except TokenRejectedError as exc:
                rejected = exc
        raise rejected.error from rejected.__cause__

    def _session_with_whoosh_id(self) -> tuple[Session, str]:
        session = self._session_store.load()
        whoosh_id = None if session is None else session.whoosh_id
        if session is None or whoosh_id is None or whoosh_id == "":
            raise AuthenticationError(_MISSING_WHOOSH_ID)
        return session, whoosh_id

    def _device_id_for_login(self) -> str:
        session = self._session_store.load()
        if session is not None:
            return session.device_id
        device_id = str(uuid.uuid4())
        self._session_store.save(Session(device_id=device_id))
        return device_id

    def _access_token(self) -> str | None:
        session = self._session_store.load()
        if session is None:
            return None
        return session.access_token

    def _token_present(self) -> bool:
        token = self._access_token()
        return token is not None and token != ""

    def _require_ready(self, *, token: bool = False) -> None:
        if self._closed:
            raise TransportError("client is closed")
        if token and not self._token_present():
            raise AuthenticationError("token is missing")

    def _authorized_request(
        self,
        method: str,
        url: str,
        *,
        json: object | None,
        retry: RetryPolicy,
        base_url: str = DEFAULT_BASE_URL,
        rejected: frozenset[int] = frozenset(),
    ) -> Response:
        try:
            return self._request(method, url, json=json, base_url=base_url, retry=retry)
        except APIError as exc:
            if exc.status_code == 401:
                raise TokenRejectedError(AuthenticationError("token was rejected")) from exc
            if exc.status_code in rejected:
                raise TokenRejectedError(exc) from None
            raise

    def _request(
        self,
        method: str,
        url: str,
        *,
        json: object | None = None,
        authorize: bool = True,
        base_url: str = DEFAULT_BASE_URL,
        retry: RetryPolicy,
    ) -> Response:
        """Send one request and return its status and body."""
        with self._lock:
            if self._closed:
                raise TransportError("client is closed")
            request_headers: dict[str, str] = {}
            if authorize:
                token = self._access_token()
                if token is not None:
                    request_headers["Authorization"] = f"Bearer {token}"
            response = send(
                self._http,
                method=method,
                base_url=base_url,
                url=url,
                headers=request_headers,
                json=json,
                timeout=self._timeout,
                user_agent_prefix=self._user_agent_prefix,
                retry=retry,
            )
        return Response(status_code=response.status_code, content=response.content)


def _require_label(name: str, value: str) -> None:
    if value == "" or value.strip() != value:
        raise ValueError(f"{name} must be a non-empty string without surrounding spaces")


def _require_positive_int(name: str, value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError(f"{name} must be an integer greater than or equal to 1")
    return value


def _optional_positive(name: str, value: object) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise ValueError(f"{name} must be a finite number greater than zero")
    number = float(value)
    if not math.isfinite(number) or number <= 0:
        raise ValueError(f"{name} must be a finite number greater than zero")
    return number
