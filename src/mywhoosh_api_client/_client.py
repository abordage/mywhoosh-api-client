"""Synchronous client. One request at a time."""

from __future__ import annotations

import copy
import json
import math
import threading
import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING, Self

import httpx
from pydantic import ValidationError

from mywhoosh_api_client._errors import (
    APIError,
    AuthenticationError,
    DeviceTrustError,
    ResponseError,
    SessionBusyError,
    TransportError,
)
from mywhoosh_api_client._file import download_fit_file
from mywhoosh_api_client._models import Activity, ActivityPage, LoginResult, Profile, _LoginResponse
from mywhoosh_api_client._profile import parse_profile
from mywhoosh_api_client._session import MemorySessionStore, Session, SessionStore
from mywhoosh_api_client._transport import (
    DEFAULT_TIMEOUT,
    send,
    validate_user_agent_prefix,
)

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping
    from types import TracebackType

DEFAULT_BASE_URL = "https://services.mywhoosh.com"
ACTIVITIES_BASE_URL = "https://service14.mywhoosh.com"
LOGIN_PATH = "/http-service/api/login"
PROFILE_PATH = "/http-service/v1/player/player-data"
ACTIVITIES_PATH = "/v2/rider/profile/activities"
DOWNLOAD_PATH = "/v2/rider/profile/download-activity-file"
LOGIN_ACTION = 1001
PROFILE_ACTION = 1052
PROFILE_WRITE_ACTION = 1051
_PROFILE_TOP_LEVEL = frozenset({"PlayerDataStruct", "PlayerGameData"})
_UPDATE_TOLERANCE = 0.001
DEFAULT_PLATFORM = "Android"
DEFAULT_DEVICE_NAME = "mywhoosh-api-client"
_SESSION_BUSY = "already logged in"
_SESSION_BUSY_LOGIN_TYPE = 4
_DEVICE_TRUST = "device trust"
_DEVICE_TRUST_LOGIN_TYPE = 6
_DEVICE_TRUST_MESSAGE = (
    "device approval required; confirm the device from the email and log in again "
    "with this client; later runs need a persistent SessionStore"
)
_MISSING_WHOOSH_ID = (
    "whoosh_id is missing from the session; log in again with a SessionStore that saves whoosh_id"
)


class _UnauthorizedBodyError(Exception):
    """The activities body reported code 401."""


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
        self._username: str | None = None
        self._password: str | None = None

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
            self._password = None
            self._username = None
            if self._owns_http_client:
                self._http.close()

    def login(self, username: str, password: str) -> LoginResult:
        """Log in and store the access token. The password is not written to logs."""
        with self._lock:
            if self._closed:
                raise TransportError("client is closed")
            result = self._login(username, password)
            if self._reauth_on_401:
                self._username = username
                self._password = password
            else:
                self._username = None
                self._password = None
            return result

    def logout(self) -> None:
        """Clear the stored token and Whoosh id. The device id stays.

        A server logout path is not called yet.
        """
        with self._lock:
            if self._closed:
                raise TransportError("client is closed")
            session = self._session_store.load()
            if session is not None and (
                session.access_token is not None or session.whoosh_id is not None
            ):
                self._session_store.save(Session(device_id=session.device_id))
            self._username = None
            self._password = None

    def has_access_token(self) -> bool:
        """Return whether a non-empty access token is stored.

        This does not check expiry or revocation. The application must still
        handle ``AuthenticationError`` on a later request.
        """
        with self._lock:
            if self._closed:
                raise TransportError("client is closed")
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
            if self._closed:
                raise TransportError("client is closed")
            if not self._token_present():
                raise AuthenticationError("token is missing")
            return self._list_activities(page, limit)

    def download_fit(self, activity: Activity) -> bytes:
        """Download the original FIT file of one activity.

        ``activity.activity_file_id`` must be present. The session must contain
        ``whoosh_id``. The file host does not receive the access token. Only the
        FIT header size and the declared length are checked. The CRC is not
        verified. The returned bytes are the original file.
        """
        with self._lock:
            if self._closed:
                raise TransportError("client is closed")
            if not self._token_present():
                raise AuthenticationError("token is missing")
            if activity.activity_file_id is None or activity.activity_file_id == "":
                raise ValueError("activity has no activity_file_id")
            self._whoosh_id()
            return self._download_fit(activity)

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
            if self._closed:
                raise TransportError("client is closed")
            if not self._token_present():
                raise AuthenticationError("token is missing")
            whoosh_id = self._whoosh_id()
            session = self._session_store.load()
            if session is None:
                raise AuthenticationError(_MISSING_WHOOSH_ID)
            return self._get_profile(whoosh_id, session.device_id)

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
        1051 and reads the profile again. The ``PUT`` is not retried.
        """
        ftp_watts = _optional_positive("ftp_watts", ftp_watts)
        weight_kg = _optional_positive("weight_kg", weight_kg)
        height_cm = _optional_positive("height_cm", height_cm)
        if ftp_watts is None and weight_kg is None and height_cm is None:
            raise ValueError("at least one of ftp_watts, weight_kg, height_cm is required")
        with self._lock:
            if self._closed:
                raise TransportError("client is closed")
            if not self._token_present():
                raise AuthenticationError("token is missing")
            whoosh_id = self._whoosh_id()
            session = self._session_store.load()
            if session is None:
                raise AuthenticationError(_MISSING_WHOOSH_ID)
            return self._update_profile(
                whoosh_id,
                session.device_id,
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
            response = self._request("POST", LOGIN_PATH, json=body, authorize=False)
        except APIError as exc:
            if exc.status_code == 401:
                raise AuthenticationError("login failed") from exc
            raise
        payload = _json_object(response.content, "login")
        if payload.get("Success") is False:
            if _session_busy(payload):
                raise SessionBusyError("account already has an open session")
            if _device_trust_required(payload):
                raise DeviceTrustError(_DEVICE_TRUST_MESSAGE)
            raise AuthenticationError("login failed")
        if not _has_access_token(payload) and _device_trust_required(payload):
            raise DeviceTrustError(_DEVICE_TRUST_MESSAGE)
        incomplete = "login response is incomplete"
        try:
            parsed = _LoginResponse.model_validate(payload)
        except ValidationError as exc:
            incomplete = _incomplete_message("login", exc)
        else:
            whoosh_id = parsed.whoosh_id
            if whoosh_id == "":
                whoosh_id = None
            self._session_store.save(
                Session(
                    device_id=device_id,
                    access_token=parsed.access_token,
                    whoosh_id=whoosh_id,
                )
            )
            return LoginResult(whoosh_id=whoosh_id)
        raise ResponseError(incomplete)

    def _list_activities(self, page: int, limit: int) -> ActivityPage:
        body = {"page": page, "limit": limit, "sortDate": "DESC"}
        try:
            return self._read_activities(body)
        except (AuthenticationError, _UnauthorizedBodyError) as exc:
            if not (
                self._reauth_on_401 and self._username is not None and self._password is not None
            ):
                if isinstance(exc, AuthenticationError):
                    raise
                raise AuthenticationError("token was rejected") from None
            self._login(self._username, self._password)
            try:
                return self._read_activities(body)
            except _UnauthorizedBodyError:
                raise AuthenticationError("token was rejected") from None

    def _read_activities(self, body: dict[str, object]) -> ActivityPage:
        response = self._request(
            "POST",
            ACTIVITIES_PATH,
            json=body,
            base_url=ACTIVITIES_BASE_URL,
            retry_read=True,
            reauth=False,
        )
        return _parse_activities(response.content)

    def _get_profile(self, whoosh_id: str, device_id: str) -> Profile:
        payload = self._load_profile_payload(whoosh_id, device_id)
        return parse_profile(payload)

    def _load_profile_payload(self, whoosh_id: str, device_id: str) -> dict[str, object]:
        body = {
            "WhooshId": whoosh_id,
            "Action": PROFILE_ACTION,
            "CorrelationId": str(uuid.uuid4()),
            "DeviceId": device_id,
            "Authorization": "",
        }
        try:
            return self._read_profile_payload(body)
        except AuthenticationError:
            if not self._can_reauth():
                raise
            return self._retry_profile_payload(body)
        except APIError as exc:
            if exc.status_code != 426 or not self._can_reauth():
                raise
            return self._retry_profile_payload(body)

    def _can_reauth(self) -> bool:
        return self._reauth_on_401 and self._username is not None and self._password is not None

    def _retry_profile_payload(self, body: dict[str, object]) -> dict[str, object]:
        username = self._username
        password = self._password
        if username is None or password is None:
            raise AuthenticationError("token was rejected")
        self._login(username, password)
        session = self._session_store.load()
        if session is None or session.whoosh_id is None or session.whoosh_id == "":
            raise AuthenticationError(_MISSING_WHOOSH_ID) from None
        body["WhooshId"] = session.whoosh_id
        body["DeviceId"] = session.device_id
        body["CorrelationId"] = str(uuid.uuid4())
        try:
            return self._read_profile_payload(body)
        except AuthenticationError:
            raise AuthenticationError("token was rejected") from None

    def _read_profile_payload(self, body: dict[str, object]) -> dict[str, object]:
        response = self._request(
            "POST",
            PROFILE_PATH,
            json=body,
            retry_read=True,
            reauth=False,
        )
        return _json_object(response.content, "profile")

    def _update_profile(
        self,
        whoosh_id: str,
        device_id: str,
        *,
        ftp_watts: float | None,
        weight_kg: float | None,
        height_cm: float | None,
    ) -> Profile:
        payload = self._load_profile_payload(whoosh_id, device_id)
        current = parse_profile(payload)
        _require_profile_shape(payload)
        if _profile_already_matches(
            current, ftp_watts=ftp_watts, weight_kg=weight_kg, height_cm=height_cm
        ):
            return current
        changed = _changed_profile_payload(
            payload, ftp_watts=ftp_watts, weight_kg=weight_kg, height_cm=height_cm
        )
        player_data = _player_data_text(changed)
        session = self._session_store.load()
        if session is None or session.whoosh_id is None or session.whoosh_id == "":
            raise AuthenticationError(_MISSING_WHOOSH_ID)
        write_body = {
            "WhooshId": session.whoosh_id,
            "Action": PROFILE_WRITE_ACTION,
            "CorrelationId": str(uuid.uuid4()),
            "DeviceId": session.device_id,
            "Authorization": "",
            "PlayerData": player_data,
        }
        write_failed = False
        try:
            self._request(
                "PUT",
                PROFILE_PATH,
                json=write_body,
                retry_read=False,
                reauth=False,
                retry=False,
            )
        except TransportError:
            write_failed = True
        if write_failed:
            raise TransportError(
                "profile update outcome is unknown; read the profile again"
            ) from None
        confirm_failed = False
        confirmed: Profile | None = None
        try:
            confirmed_payload = self._load_profile_payload(session.whoosh_id, session.device_id)
            confirmed = parse_profile(confirmed_payload)
        except (APIError, AuthenticationError, ResponseError, TransportError):
            confirm_failed = True
        if confirm_failed or confirmed is None:
            raise ResponseError("profile update was sent but not confirmed") from None
        mismatch = _unconfirmed_field(
            confirmed, ftp_watts=ftp_watts, weight_kg=weight_kg, height_cm=height_cm
        )
        if mismatch is not None:
            raise ResponseError(f"profile update was not confirmed: {mismatch}")
        return confirmed

    def _download_fit(self, activity: Activity) -> bytes:
        try:
            return self._read_fit(activity)
        except (AuthenticationError, _UnauthorizedBodyError) as exc:
            if not (
                self._reauth_on_401 and self._username is not None and self._password is not None
            ):
                if isinstance(exc, AuthenticationError):
                    raise
                raise AuthenticationError("token was rejected") from None
            self._login(self._username, self._password)
            try:
                return self._read_fit(activity)
            except _UnauthorizedBodyError:
                raise AuthenticationError("token was rejected") from None

    def _read_fit(self, activity: Activity) -> bytes:
        file_id = activity.activity_file_id
        if file_id is None or file_id == "":
            raise ValueError("activity has no activity_file_id")
        response = self._request(
            "POST",
            DOWNLOAD_PATH,
            json={"key": self._whoosh_id(), "fileId": file_id},
            base_url=ACTIVITIES_BASE_URL,
            retry_read=True,
            reauth=False,
        )
        url = _parse_download_url(response.content)
        return download_fit_file(
            self._http,
            url,
            timeout=self._timeout,
            user_agent_prefix=self._user_agent_prefix,
        )

    def _whoosh_id(self) -> str:
        session = self._session_store.load()
        if session is None or session.whoosh_id is None or session.whoosh_id == "":
            raise AuthenticationError(_MISSING_WHOOSH_ID)
        return session.whoosh_id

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

    def _request(
        self,
        method: str,
        url: str,
        *,
        headers: Mapping[str, str] | None = None,
        content: bytes | str | None = None,
        json: object | None = None,
        authorize: bool = True,
        base_url: str = DEFAULT_BASE_URL,
        retry_read: bool = False,
        reauth: bool = True,
        retry: bool = True,
    ) -> Response:
        """Send one request and return its status and body."""
        with self._lock:
            if self._closed:
                raise TransportError("client is closed")
            request_headers = dict(headers or {})
            if authorize:
                token = self._access_token()
                if token is not None and "Authorization" not in request_headers:
                    request_headers["Authorization"] = f"Bearer {token}"
            try:
                return self._send(
                    method,
                    url,
                    request_headers,
                    content,
                    json,
                    base_url=base_url,
                    retry_read=retry_read,
                    retry=retry,
                )
            except APIError as exc:
                if exc.status_code != 401 or not authorize:
                    raise
                if (
                    reauth
                    and self._reauth_on_401
                    and self._username is not None
                    and self._password is not None
                ):
                    self._login(self._username, self._password)
                    retry_headers = dict(headers or {})
                    token = self._access_token()
                    if token is not None and "Authorization" not in retry_headers:
                        retry_headers["Authorization"] = f"Bearer {token}"
                    try:
                        return self._send(
                            method,
                            url,
                            retry_headers,
                            content,
                            json,
                            base_url=base_url,
                            retry_read=retry_read,
                            retry=retry,
                        )
                    except APIError as retry_exc:
                        if retry_exc.status_code == 401:
                            raise AuthenticationError("token was rejected") from retry_exc
                        raise
                raise AuthenticationError("token was rejected") from exc

    def _send(
        self,
        method: str,
        url: str,
        headers: dict[str, str],
        content: bytes | str | None,
        json_body: object | None,
        *,
        base_url: str,
        retry_read: bool,
        retry: bool = True,
    ) -> Response:
        with self._lock:
            response = send(
                self._http,
                method=method,
                base_url=base_url,
                url=url,
                headers=headers,
                content=content,
                json=json_body,
                timeout=self._timeout,
                user_agent_prefix=self._user_agent_prefix,
                retry_read=retry_read,
                retry=retry,
            )
        return Response(status_code=response.status_code, content=response.content)


def _require_label(name: str, value: str) -> None:
    if value == "" or value.strip() != value:
        raise ValueError(f"{name} must be a non-empty string without surrounding spaces")


def _optional_positive(name: str, value: object) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise ValueError(f"{name} must be a finite number greater than zero")
    number = float(value)
    if not math.isfinite(number) or number <= 0:
        raise ValueError(f"{name} must be a finite number greater than zero")
    return number


def _require_profile_shape(payload: dict[str, object]) -> None:
    if set(payload) != _PROFILE_TOP_LEVEL:
        raise ResponseError("profile response is incomplete: top-level keys")
    if not isinstance(payload.get("PlayerDataStruct"), dict):
        raise ResponseError("profile response is incomplete: PlayerDataStruct")
    if not isinstance(payload.get("PlayerGameData"), dict):
        raise ResponseError("profile response is incomplete: PlayerGameData")


def _profile_already_matches(
    profile: Profile,
    *,
    ftp_watts: float | None,
    weight_kg: float | None,
    height_cm: float | None,
) -> bool:
    return (
        _unconfirmed_field(profile, ftp_watts=ftp_watts, weight_kg=weight_kg, height_cm=height_cm)
        is None
    )


def _unconfirmed_field(
    profile: Profile,
    *,
    ftp_watts: float | None,
    weight_kg: float | None,
    height_cm: float | None,
) -> str | None:
    checks = (
        ("ftp_watts", ftp_watts, profile.ftp_watts),
        ("weight_kg", weight_kg, profile.weight_kg),
        ("height_cm", height_cm, profile.height_cm),
    )
    for name, expected, actual in checks:
        if expected is None:
            continue
        if actual is None or abs(actual - expected) > _UPDATE_TOLERANCE:
            return name
    return None


def _changed_profile_payload(
    payload: dict[str, object],
    *,
    ftp_watts: float | None,
    weight_kg: float | None,
    height_cm: float | None,
) -> dict[str, object]:
    changed = copy.deepcopy(payload)
    data = changed["PlayerDataStruct"]
    if not isinstance(data, dict):
        raise ResponseError("profile response is incomplete: PlayerDataStruct")
    profile = data.get("PlayerProfileStruct")
    personal = data.get("PlayerPersonalStruct")
    if not isinstance(profile, dict) or not isinstance(personal, dict):
        raise ResponseError("profile response is incomplete: PlayerDataStruct")
    if weight_kg is not None:
        profile["Weight"] = weight_kg
    if height_cm is not None:
        profile["HeightCm"] = height_cm
    if ftp_watts is not None:
        personal["FtpPlayer"] = ftp_watts
    return changed


def _player_data_text(payload: dict[str, object]) -> str:
    body = {
        "PlayerDataStruct": payload["PlayerDataStruct"],
        "PlayerGameData": payload["PlayerGameData"],
    }
    encoded: str | None = None
    failed = False
    try:
        encoded = json.dumps(body, allow_nan=False, separators=(",", ":"))
    except (TypeError, ValueError):
        failed = True
    if failed or encoded is None:
        raise ResponseError("profile update body is not valid JSON") from None
    return encoded


def _require_positive_int(name: str, value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError(f"{name} must be an integer greater than or equal to 1")
    return value


def _session_busy(payload: dict[str, object]) -> bool:
    login_type = payload.get("LoginType")
    if (
        isinstance(login_type, int)
        and not isinstance(login_type, bool)
        and login_type == _SESSION_BUSY_LOGIN_TYPE
    ):
        return True
    message = payload.get("Message")
    return isinstance(message, str) and _SESSION_BUSY in message.lower()


def _device_trust_required(payload: dict[str, object]) -> bool:
    if payload.get("LoginType") == _DEVICE_TRUST_LOGIN_TYPE:
        return True
    message = payload.get("Message")
    return isinstance(message, str) and _DEVICE_TRUST in message.lower()


def _has_access_token(payload: dict[str, object]) -> bool:
    token = payload.get("AccessToken")
    return isinstance(token, str) and token != ""


def _json_object(content: bytes, kind: str) -> dict[str, object]:
    payload: object | None = None
    invalid = False
    try:
        payload = json.loads(content)
    except (ValueError, RecursionError):
        invalid = True
    if invalid:
        raise ResponseError(f"{kind} response is not JSON") from None
    if not isinstance(payload, dict):
        raise ResponseError(f"{kind} response is not an object")
    return payload


def _incomplete_message(kind: str, exc: ValidationError) -> str:
    details: list[str] = []
    for error in exc.errors():
        loc = ".".join(str(part) for part in error.get("loc", ()))
        error_kind = str(error.get("type", "invalid"))
        details.append(f"{loc}:{error_kind}" if loc else error_kind)
    if not details:
        return f"{kind} response is incomplete"
    return f"{kind} response is incomplete: " + ", ".join(details)


def _int_code(payload: dict[str, object]) -> int | None:
    code = payload.get("code")
    if isinstance(code, int) and not isinstance(code, bool):
        return code
    return None


def _optional_page_int(data: dict[str, object], key: str) -> int | None:
    if key not in data or data[key] is None:
        return None
    value = data[key]
    if isinstance(value, bool) or not isinstance(value, int):
        raise ResponseError(f"activities response is incomplete: data.{key}:int_type")
    return value


def _parse_activities(content: bytes) -> ActivityPage:
    payload = _json_object(content, "activities")
    code = _int_code(payload)
    if code == 401:
        raise _UnauthorizedBodyError
    if payload.get("error") is True:
        if code is None:
            raise ResponseError("activities response failed")
        raise ResponseError(f"activities response failed with code {code}")
    if code is not None and code != 200:
        raise ResponseError(f"activities response failed with code {code}")
    data = payload.get("data")
    if not isinstance(data, dict):
        raise ResponseError("activities response is incomplete: data:dict_type")
    results = data.get("results")
    if not isinstance(results, list):
        raise ResponseError("activities response is incomplete: data.results:list_type")
    activities: list[Activity] = []
    for index, item in enumerate(results):
        if not isinstance(item, dict):
            raise ResponseError(
                f"activities response is incomplete: data.results.{index}:dict_type"
            )
        incomplete = "activities response is incomplete"
        try:
            activity = Activity.model_validate(item)
        except ValidationError as exc:
            incomplete = _incomplete_record_message(index, exc)
        else:
            activities.append(activity)
            continue
        raise ResponseError(incomplete)
    return ActivityPage(
        activities=tuple(activities),
        current_page=_optional_page_int(data, "currentPage"),
        total_pages=_optional_page_int(data, "totalPages"),
        total_count=_optional_page_int(data, "totalCount"),
    )


def _parse_download_url(content: bytes) -> str:
    payload = _json_object(content, "download")
    code = _int_code(payload)
    if code == 401:
        raise _UnauthorizedBodyError
    if payload.get("error") is True:
        if code is None:
            raise ResponseError("download response failed")
        raise ResponseError(f"download response failed with code {code}")
    if code is not None and code != 200:
        raise ResponseError(f"download response failed with code {code}")
    data = payload.get("data")
    if not isinstance(data, str) or data == "":
        raise ResponseError("download response is incomplete: data:str_type")
    return data


def _incomplete_record_message(index: int, exc: ValidationError) -> str:
    details: list[str] = []
    for error in exc.errors():
        loc = ".".join(str(part) for part in error.get("loc", ()))
        kind = str(error.get("type", "invalid"))
        suffix = f"{loc}:{kind}" if loc else kind
        details.append(f"data.results.{index}.{suffix}")
    if not details:
        return "activities response is incomplete"
    return "activities response is incomplete: " + ", ".join(details)
