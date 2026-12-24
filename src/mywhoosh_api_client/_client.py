"""Synchronous client. One request at a time."""

from __future__ import annotations

import logging
import math
import threading
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Self, TypeVar
from urllib.parse import quote

import httpx

from mywhoosh_api_client._achievements import (
    CHALLENGES_PATH,
    PROGRESS_PATH,
    SPORT_TYPE,
    parse_achievement_catalog,
    parse_achievements,
)
from mywhoosh_api_client._activities import (
    ACTIVITIES_PATH,
    DOWNLOAD_PATH,
    SUMMARY_PATH,
    parse_activities,
    parse_activity_summary,
    parse_download_url,
)
from mywhoosh_api_client._cache import (
    ACHIEVEMENTS_CACHE_KEY,
    ROUTES_CACHE_KEY,
    WORKOUTS_CACHE_KEY,
    Cache,
    fit_cache_key,
    summary_cache_key,
)
from mywhoosh_api_client._calendar import (
    CALENDAR_CREATE_PATH,
    CALENDAR_PATH,
    calendar_entry_path,
    missing_calendar_entry,
    parse_calendar,
    parse_created_entry,
    parse_deleted_entry,
    schedule_workout_body,
)
from mywhoosh_api_client._credits import CREDITS_PATH, parse_free_workout_slots
from mywhoosh_api_client._custom import (
    CUSTOM_PATH,
    CustomWorkoutRecord,
    parse_custom_records,
)
from mywhoosh_api_client._custom_write import (
    CUSTOM_WRITE_PATH,
    apply_custom_update,
    build_custom_workout,
    custom_delete_path,
    custom_write_body,
    existing_custom_ids,
    find_custom_record,
    next_custom_workout_id,
    parse_custom_delete,
    parse_custom_write,
    require_custom_description,
    require_custom_steps,
    require_custom_title,
    sent_custom_workout,
)
from mywhoosh_api_client._errors import (
    APIError,
    AuthenticationError,
    DeviceTrustError,
    MyWhooshError,
    RequestRefusedError,
    ResponseError,
    SessionBusyError,
    TokenRejectedError,
    TransportError,
    WorkoutNotFoundError,
    WriteOutcomeUnknownError,
)
from mywhoosh_api_client._favorites import (
    FAVORITE_FILE_NAME,
    FAVORITE_PATH,
    FAVORITE_TYPE,
    FAVORITE_UPLOAD_PATH,
    favorite_item_id,
    favorite_upload_bytes,
    favorites_from_items,
    new_favorite_item,
    parse_favorite_items,
    parse_favorite_write,
)
from mywhoosh_api_client._file import download_file, download_fit_file
from mywhoosh_api_client._fit import check_fit
from mywhoosh_api_client._login import LOGIN_ACTION, LOGIN_PATH, parse_login
from mywhoosh_api_client._models import (
    Achievement,
    Activity,
    ActivityPage,
    ActivitySummary,
    CalendarEntry,
    CustomWorkout,
    FavoriteWorkout,
    LoginResult,
    Profile,
    Route,
    Workout,
    WorkoutStep,
)
from mywhoosh_api_client._payload import json_object
from mywhoosh_api_client._profile import (
    PROFILE_ACTION,
    PROFILE_PATH,
    PROFILE_WRITE_ACTION,
    ProfileChanges,
    parse_profile,
    player_data_text,
)
from mywhoosh_api_client._routes import ROUTES_PATH, parse_routes
from mywhoosh_api_client._session import MemorySessionStore, Session, SessionStore
from mywhoosh_api_client._transport import (
    DEFAULT_TIMEOUT,
    RetryPolicy,
    send,
    validate_user_agent_prefix,
)
from mywhoosh_api_client._workouts import LIBRARY_PATH, parse_library_zip_url, parse_workout_catalog

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator, Sequence
    from types import TracebackType

DEFAULT_BASE_URL = "https://services.mywhoosh.com"
SERVICE_BASE_URL = "https://service14.mywhoosh.com"
FAVORITE_BASE_URL = "https://service20.mywhoosh.com"
COACHING_BASE_URL = "https://coaching.mywhoosh.com"
DEFAULT_PLATFORM = "Android"
DEFAULT_DEVICE_NAME = "mywhoosh-api-client"
DEFAULT_CATALOG_MAX_AGE = timedelta(days=1)
_LOGGER = logging.getLogger("mywhoosh_api_client")
_SUMMARY_METRICS = (
    "normalized_power_watts",
    "work_kj",
    "tss",
    "intensity_factor",
    "average_watts_per_kg",
)
_MISSING_WHOOSH_ID = (
    "whoosh_id is missing from the session; log in again with a SessionStore that saves whoosh_id"
)
_DELETE_CONFIRM_WAITS = (0.5, 1.0, 2.0, 4.0)
_T = TypeVar("_T")


def _sleep(seconds: float) -> None:
    time.sleep(seconds)


@dataclass(frozen=True, slots=True)
class Response:
    """A completed HTTP response. Headers and the raw client are not exposed."""

    status_code: int
    content: bytes


class Client:
    """Log in to one MyWhoosh account and call the account API.

    The client is synchronous. One request runs at a time.

    Args:
        http_client: HTTP client to use. ``None`` creates a client that
            ``close()`` shuts down. An injected client stays open.
        timeout: Timeout for each request. ``None`` uses 30 seconds, with
            10 seconds to connect.
        session_store: Store for the device id, token and ``whoosh_id``.
            ``None`` keeps the session in memory.
        platform: Platform name sent at login. Defaults to ``Android``.
        device_name: Device name shown in the confirmation email and the
            device list. Defaults to ``mywhoosh-api-client``.
        user_agent_prefix: Optional ``name/version`` prefix, with an optional
            contact comment, prepended to the library User-Agent.
        username: Account email for automatic login. Pass both ``username``
            and ``password``, or neither.
        password: Account password for automatic login. Kept in memory until
            ``logout()`` or ``close()``. The client does not read credentials
            from anywhere else.
        cache: Optional cache for FIT files, activity summaries and catalogs.
            ``None`` disables the cache.
        catalog_max_age: How long catalog entries stay valid. Defaults to one
            day. Used only when ``cache`` is set.

    Raises:
        ValueError: ``platform``, ``device_name``, ``user_agent_prefix``,
            ``username``, ``password`` or ``catalog_max_age`` is invalid.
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
        username: str | None = None,
        password: str | None = None,
        cache: Cache | None = None,
        catalog_max_age: timedelta = DEFAULT_CATALOG_MAX_AGE,
    ) -> None:
        _require_label("platform", platform)
        _require_label("device_name", device_name)
        if user_agent_prefix is not None:
            validate_user_agent_prefix(user_agent_prefix)
        credentials = _require_credentials(username, password)
        self._timeout = DEFAULT_TIMEOUT if timeout is None else timeout
        self._lock = threading.RLock()
        self._closed = False
        self._owns_http_client = http_client is None
        self._http = http_client if http_client is not None else httpx.Client()
        self._session_store = session_store if session_store is not None else MemorySessionStore()
        self._platform = platform
        self._device_name = device_name
        self._user_agent_prefix = user_agent_prefix
        self._credentials = credentials
        self._created_with_credentials = credentials is not None
        self._remembered_login: tuple[type[AuthenticationError], str] | None = None
        self._auto_login_budget = 0
        self._issued_custom_ids: set[int] = set()
        self._cache = cache
        self._catalog_max_age = _require_catalog_max_age(catalog_max_age)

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
            self._remembered_login = None
            self._auto_login_budget = 0
            self._issued_custom_ids.clear()
            if self._owns_http_client:
                self._http.close()

    def login(self, username: str, password: str) -> LoginResult:
        """Log in and store the access token. The password is not written to logs.

        Args:
            username: Account email.
            password: Account password. The caller passes it.

        Returns:
            Login result with ``whoosh_id``. The token stays in the session store.

        Raises:
            DeviceTrustError: The device must be approved by email.
            SessionBusyError: The account already has an open session.
            AuthenticationError: Login failed.
            RateLimitError: HTTP 429 after all attempts, or a retry wait over
                60 seconds.
            APIError: The server returned another unsuccessful HTTP status.
            TransportError: The request timed out, the connection dropped, or
                the client is closed.
            ResponseError: The login body could not be parsed.
            SessionStoreError: The session could not be read or written.
        """
        with self._lock:
            self._require_ready()
            result = self._login(username, password)
            self._remembered_login = None
            if self._created_with_credentials:
                self._credentials = (username, password)
            return result

    def logout(self) -> None:
        """Clear the local session token and Whoosh id. The device id stays.

        This does not revoke access on the server. To revoke access, remove
        the device in the MyWhoosh app.

        Raises:
            TransportError: The client is closed.
            SessionStoreError: The session could not be read or written.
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

        This does not check expiry or revocation. Handle
        ``AuthenticationError`` on a later request.

        Raises:
            TransportError: The client is closed.
            SessionStoreError: The session could not be read.
        """
        with self._lock:
            self._require_ready()
            token = self._access_token()
            return token is not None and token != ""

    def list_activities(self, *, page: int = 1, limit: int = 20) -> ActivityPage:
        """Return one page of activities, newest first.

        ``limit`` is a hint: the server may return a different number of
        activities. A page after the last page raises ``RequestRefusedError``.
        Use ``iter_activities`` to read the full list. ``distance_km`` is
        kilometres. ``duration`` is the server value and may differ from the
        duration shown in the official app. An invalid optional field becomes
        ``None``; a missing or invalid ``id`` still raises ``ResponseError``.

        Args:
            page: Page number, starting at 1.
            limit: Requested page size. The server may ignore it.

        Returns:
            One page of activities.

        Raises:
            ValueError: ``page`` or ``limit`` is not an integer of at least 1.
            AuthenticationError: The token is missing or was rejected, or
                automatic login failed.
            RateLimitError: HTTP 429 after all attempts, or a retry wait over
                60 seconds.
            APIError: The server returned another unsuccessful HTTP status.
            TransportError: The request timed out, the connection dropped, or
                the client is closed.
            RequestRefusedError: The server refused the activities request.
            ResponseError: The activities body could not be parsed.
            SessionStoreError: The session could not be read or written.
        """
        page = _require_positive_int("page", page)
        limit = _require_positive_int("limit", limit)
        with self._lock:
            self._prepare()
            return self._with_reauth(lambda: self._read_activities(page, limit))

    def list_calendar(self, start: datetime, end: datetime) -> tuple[CalendarEntry, ...]:
        """Return calendar entries whose start is in ``[start, end)``.

        ``start`` is included and ``end`` is excluded. Both values must be
        datetimes with a timezone. Fractional seconds are rounded up. The
        server selects entries by start time, so an entry that began before
        ``start`` is omitted even if it is still in progress. Results are
        sorted by ``starts_at``, then by ``id``. Times are UTC.

        Args:
            start: Inclusive start of the period.
            end: Exclusive end of the period.

        Returns:
            Calendar entries in the period.

        Raises:
            ValueError: ``start`` or ``end`` is naive, or ``end`` is not after
                ``start``.
            AuthenticationError: The token is missing or was rejected, or
                automatic login failed.
            RateLimitError: HTTP 429 after all attempts, or a retry wait over
                60 seconds.
            APIError: The server returned another unsuccessful HTTP status.
            TransportError: The request timed out, the connection dropped, or
                the client is closed.
            RequestRefusedError: The server refused the calendar request.
            ResponseError: The calendar body could not be parsed.
            SessionStoreError: The session could not be read or written.
        """
        start_epoch = _calendar_epoch("start", start)
        end_epoch = _calendar_epoch("end", end)
        if end.timestamp() <= start.timestamp():
            raise ValueError("end must be after start")
        with self._lock:
            self._prepare()
            return self._with_reauth(lambda: self._read_calendar(start_epoch, end_epoch))

    def list_favorite_workouts(self) -> tuple[FavoriteWorkout, ...]:
        """Return favorite workouts in the order sent by the server.

        The session must contain ``whoosh_id``. An empty list is an empty tuple.
        ``id`` is a string.

        Returns:
            Favorite workouts.

        Raises:
            AuthenticationError: The token or ``whoosh_id`` is missing, the
                token was rejected, or automatic login failed.
            RateLimitError: HTTP 429 after all attempts, or a retry wait over
                60 seconds.
            APIError: The server returned another unsuccessful HTTP status.
            TransportError: The request timed out, the connection dropped, or
                the client is closed.
            RequestRefusedError: The server refused the favorite request.
            ResponseError: The favorite body could not be parsed.
            SessionStoreError: The session could not be read or written.
        """
        with self._lock:
            self._prepare(whoosh_id=True)
            return self._with_reauth(self._read_favorites)

    def add_favorite_workout(self, workout: Workout) -> tuple[FavoriteWorkout, ...]:
        """Add one workout to favorites and return the list read back from the server.

        ``workout`` must be a catalog ``Workout``. An id is not enough: the
        server stores the title, and the client cannot take it from the id
        alone. ``workout.id`` must be a decimal number without leading zeros
        and at most 19 digits. ``title`` must be a non-empty string. The
        server stores the favorite list as a whole. A change made in the
        official app between the read and the write is lost. Close the app
        before calling this method.

        If the workout is already a favorite, the method does not write and
        returns the list from the first read. Otherwise it appends
        ``workoutName``, a numeric ``workoutId`` and ``type`` ``E_Cycling``.
        Items already on the server go back unchanged, including the original
        ``workoutId`` type, order and unknown fields.

        The write is not repeated after a timeout, a dropped connection,
        HTTP 429 or a 5xx response. When the client was created with
        ``username`` and ``password``, the whole operation is sent once more
        after a rejected token, starting from the read, so an outdated list
        is not written. If the write was sent and it is unknown whether the
        server applied it, or the confirming read failed, the method raises
        ``WriteOutcomeUnknownError``.

        Args:
            workout: Catalog workout to add.

        Returns:
            Favorite workouts read back from the server after the write, or
            the list from the first read when the workout was already a
            favorite.

        Raises:
            ValueError: ``workout`` is not a ``Workout``, ``workout.id`` is
                not a decimal number without leading zeros and at most 19
                digits, or ``title`` is empty.
            AuthenticationError: The token or ``whoosh_id`` is missing, the
                token was rejected, or automatic login failed.
            RateLimitError: HTTP 429 on the write, or the retry limit was
                reached on a read.
            APIError: The server returned another unsuccessful HTTP status.
            TransportError: A read timed out or dropped, the write request
                was not sent, or the client is closed.
            WriteOutcomeUnknownError: The write was sent, but it is unknown
                whether the server applied it.
            RequestRefusedError: The server refused a favorite read or the
                write with body code 400-499.
            ResponseError: A favorite read body could not be parsed.
            SessionStoreError: The session could not be read or written.
        """
        if not isinstance(workout, Workout):
            raise ValueError("workout must be a Workout")
        workout_id = workout.id
        title = workout.title
        _require_workout_id(workout_id)
        _require_title(title)
        with self._lock:
            self._prepare(whoosh_id=True)
            return self._finish_favorite_write(
                "add_favorite_workout",
                lambda: self._write_favorite_add(workout_id, title),
            )

    def remove_favorite_workout(
        self, workout: Workout | FavoriteWorkout | str
    ) -> tuple[FavoriteWorkout, ...]:
        """Remove one workout from favorites and return the list read back from the server.

        ``workout`` is a catalog ``Workout``, a ``FavoriteWorkout`` or a
        workout id. The id must be a decimal number without leading zeros and
        at most 19 digits. The server stores the favorite list as a whole. A
        change made in the official app between the read and the write is
        lost. Close the app before calling this method.

        If the workout is already absent, the method does not write and
        returns the list from the first read. Remaining items go back
        unchanged, including the original ``workoutId`` type, order and
        unknown fields. Removing the only favorite writes an empty list.

        The write is not repeated after a timeout, a dropped connection,
        HTTP 429 or a 5xx response. When the client was created with
        ``username`` and ``password``, the whole operation is sent once more
        after a rejected token, starting from the read, so an outdated list
        is not written. If the write was sent and it is unknown whether the
        server applied it, or the confirming read failed, the method raises
        ``WriteOutcomeUnknownError``.

        Args:
            workout: Catalog workout, favorite workout or workout identifier.

        Returns:
            Favorite workouts read back from the server after the write, or
            the list from the first read when the workout was already absent.

        Raises:
            ValueError: ``workout`` is not a ``Workout``, ``FavoriteWorkout``
                or an id, or the id is not a decimal number without leading
                zeros and at most 19 digits.
            AuthenticationError: The token or ``whoosh_id`` is missing, the
                token was rejected, or automatic login failed.
            RateLimitError: HTTP 429 on the write, or the retry limit was
                reached on a read.
            APIError: The server returned another unsuccessful HTTP status.
            TransportError: A read timed out or dropped, the write request
                was not sent, or the client is closed.
            WriteOutcomeUnknownError: The write was sent, but it is unknown
                whether the server applied it.
            RequestRefusedError: The server refused a favorite read or the
                write with body code 400-499.
            ResponseError: A favorite read body could not be parsed.
            SessionStoreError: The session could not be read or written.
        """
        workout_id = _id_from_object_or_id(
            "workout",
            workout,
            (Workout, FavoriteWorkout),
            "a Workout, FavoriteWorkout or an id",
        )
        _require_workout_id(workout_id)
        with self._lock:
            self._prepare(whoosh_id=True)
            return self._finish_favorite_write(
                "remove_favorite_workout",
                lambda: self._write_favorite_remove(workout_id),
            )

    def list_routes(self) -> tuple[Route, ...]:
        """Return free-ride routes from the catalog.

        Results keep the server order. A world without routes adds nothing.
        Each route includes its climbs and sprints when the catalog lists them.
        The download is about 160 KB. With a cache, a catalog hit sends no
        request and does not need a session.

        Returns:
            Catalog routes.

        Raises:
            AuthenticationError: The token is missing or was rejected, or
                automatic login failed.
            RateLimitError: HTTP 429 after all attempts, or a retry wait over
                60 seconds.
            APIError: The server returned another unsuccessful HTTP status.
            TransportError: The request timed out, the connection dropped, or
                the client is closed.
            RequestRefusedError: The server refused the route catalog request.
            ResponseError: The route catalog could not be parsed.
            SessionStoreError: The session could not be read or written.
        """
        with self._lock:
            self._require_ready()
            cached = self._cached_parsed(
                ROUTES_CACHE_KEY,
                parse_routes,
                max_age=self._catalog_max_age,
            )
            if cached is not None:
                return cached
            self._prepare()

            def load_routes() -> tuple[bytes, tuple[Route, ...]]:
                content = self._read_route_bytes()
                return content, parse_routes(content)

            content, routes = self._with_reauth(load_routes)
            self._cache_save(ROUTES_CACHE_KEY, content)
            return routes

    def list_achievements(self) -> tuple[Achievement, ...]:
        """Return achievements with the account progress.

        Results keep the catalog order. The session must contain
        ``whoosh_id``. ``completed`` is the server flag, not a comparison of
        ``progress`` and ``goal``. ``progress`` is ``None`` when the server
        sent no progress record. The catalog download is about 146 KB. With a
        cache, the catalog can be reused until ``catalog_max_age``. Progress
        is requested on every call. The method sends two requests on a catalog
        miss and one request on a catalog hit.

        Returns:
            Achievements with progress.

        Raises:
            AuthenticationError: The token or ``whoosh_id`` is missing, the
                token was rejected, or automatic login failed.
            RateLimitError: HTTP 429 after all attempts, or a retry wait over
                60 seconds.
            APIError: The server returned another unsuccessful HTTP status.
            TransportError: The request timed out, the connection dropped, or
                the client is closed.
            RequestRefusedError: The server refused the achievement catalog
                or progress request.
            ResponseError: The achievement catalog or progress body could not
                be parsed.
            SessionStoreError: The session could not be read or written.
        """
        with self._lock:
            self._prepare(whoosh_id=True)
            return self._read_achievements()

    def list_workouts(self) -> tuple[Workout, ...]:
        """Return ready-made workouts from the catalog.

        The download is about 1.5 MB. With a cache, a catalog hit sends no
        request and does not need a session.

        Returns:
            Catalog workouts.

        Raises:
            AuthenticationError: The token is missing or was rejected, or
                automatic login failed.
            RateLimitError: HTTP 429 after all attempts, or a retry wait over
                60 seconds.
            APIError: The server returned another unsuccessful HTTP status.
            TransportError: The request timed out, the connection dropped, or
                the client is closed.
            RequestRefusedError: The server refused the catalog request.
            ResponseError: The catalog address or the ZIP archive could not
                be parsed.
            SessionStoreError: The session could not be read or written.
        """
        with self._lock:
            self._require_ready()
            cached = self._cached_parsed(
                WORKOUTS_CACHE_KEY,
                parse_workout_catalog,
                max_age=self._catalog_max_age,
            )
            if cached is not None:
                return cached
            self._prepare()

            def load_workouts() -> tuple[bytes, tuple[Workout, ...]]:
                payload = self._read_workout_zip()
                return payload, parse_workout_catalog(payload)

            payload, workouts = self._with_reauth(load_workouts)
            self._cache_save(WORKOUTS_CACHE_KEY, payload)
            return workouts

    def create_custom_workout(
        self,
        *,
        title: str,
        steps: Sequence[WorkoutStep],
        description: str | None = None,
    ) -> CustomWorkout:
        """Create one custom workout and return it in the form that was sent.

        The list is read first. The identifier is the current Unix time in
        seconds, or the next unused value. This client remembers identifiers
        it has already issued, so two calls in the same second do not share
        one identifier. The write is not confirmed by a later read.

        The write is not repeated after a timeout, a dropped connection,
        HTTP 429 or a 5xx response. When the client was created with
        ``username`` and ``password``, the whole operation is sent once more
        after a rejected token, using the same identifier. If the write was
        sent and it is unknown whether the server applied it, the method
        raises ``WriteOutcomeUnknownError``. A blind retry of
        ``create_custom_workout`` creates a second workout.

        Args:
            title: Workout title.
            steps: Workout steps. At least one step is required.
            description: Optional workout description.

        Returns:
            The workout as it was sent.

        Raises:
            ValueError: An argument is invalid.
            AuthenticationError: The token is missing or was rejected, or
                automatic login failed.
            RateLimitError: HTTP 429 on the write, or the retry limit was
                reached on a read.
            APIError: The server returned another unsuccessful HTTP status.
            TransportError: A read timed out or dropped, the write request
                was not sent, or the client is closed.
            WriteOutcomeUnknownError: The write was sent, but it is unknown
                whether the server applied it.
            RequestRefusedError: The server refused a custom workout read or
                the write with body code 400-499.
            ResponseError: A custom workout read body could not be parsed.
            SessionStoreError: The session could not be read or written.
        """
        require_custom_title(title)
        checked_steps = require_custom_steps(steps)
        checked_description = require_custom_description(description)
        with self._lock:
            self._prepare()
            issued: int | None = None

            def operation() -> CustomWorkout:
                nonlocal issued
                records = self._read_custom_records()
                if issued is None:
                    issued = next_custom_workout_id(
                        existing_custom_ids(records),
                        self._issued_custom_ids,
                        int(time.time()),
                    )
                    self._issued_custom_ids.add(issued)
                workout = build_custom_workout(
                    issued,
                    title=title,
                    description=checked_description,
                    steps=checked_steps,
                )
                sent = sent_custom_workout(workout)
                self._write_custom_workout("create_custom_workout", workout)
                return sent

            return self._with_reauth(operation)

    def update_custom_workout(
        self,
        workout: CustomWorkout | str,
        *,
        title: str | None = None,
        description: str | None = None,
        steps: Sequence[WorkoutStep] | None = None,
    ) -> CustomWorkout:
        """Change one custom workout and return it in the form that was sent.

        ``None`` leaves a field unchanged. ``description=""`` clears the
        description. At least one of ``title``, ``description`` or ``steps``
        must be given. Unknown fields and other values go back as they came.
        ``SportsModeType`` is removed from the workout object. Without
        ``steps``, the steps, intensity factor, TSS, duration and step count
        stay unchanged. New steps replace the old steps as a whole.

        If the workout is not in the current list, this method raises
        ``WorkoutNotFoundError`` and does not send a write.

        The write is not repeated after a timeout, a dropped connection,
        HTTP 429 or a 5xx response. When the client was created with
        ``username`` and ``password``, the whole operation is sent once more
        after a rejected token, starting from the read. If the write was
        sent and it is unknown whether the server applied it, the method
        raises ``WriteOutcomeUnknownError``.

        Args:
            workout: Custom workout or custom workout identifier.
            title: New title, or ``None`` to leave it unchanged.
            description: New description, ``""`` to clear it, or ``None`` to
                leave it unchanged.
            steps: New steps, or ``None`` to leave them unchanged.

        Returns:
            The workout as it was sent.

        Raises:
            ValueError: An argument is invalid, or no field was given.
            WorkoutNotFoundError: The workout is not in the current list.
            AuthenticationError: The token is missing or was rejected, or
                automatic login failed.
            RateLimitError: HTTP 429 on the write, or the retry limit was
                reached on a read.
            APIError: The server returned another unsuccessful HTTP status.
            TransportError: A read timed out or dropped, the write request
                was not sent, or the client is closed.
            WriteOutcomeUnknownError: The write was sent, but it is unknown
                whether the server applied it.
            RequestRefusedError: The server refused a custom workout read or
                the write with body code 400-499.
            ResponseError: A custom workout read body could not be parsed.
            SessionStoreError: The session could not be read or written.
        """
        workout_id = _id_from_object_or_id(
            "workout", workout, (CustomWorkout,), "a CustomWorkout or an id"
        )
        _require_workout_id(workout_id)
        if title is None and description is None and steps is None:
            raise ValueError("title, description or steps must be given")
        checked_title = None if title is None else require_custom_title(title)
        checked_description = require_custom_description(description)
        checked_steps = None if steps is None else require_custom_steps(steps)
        with self._lock:
            self._prepare()

            def operation() -> CustomWorkout:
                records = self._read_custom_records()
                original = find_custom_record(records, workout_id)
                if original is None:
                    raise WorkoutNotFoundError("custom workout was not found")
                workout = apply_custom_update(
                    original,
                    title=checked_title,
                    description=checked_description,
                    steps=checked_steps,
                )
                sent = sent_custom_workout(workout)
                self._write_custom_workout("update_custom_workout", workout)
                return sent

            return self._with_reauth(operation)

    def delete_custom_workout(self, workout: CustomWorkout | str) -> None:
        """Delete one custom workout.

        The method does not read the list before the write. A missing workout
        is not an error: the server accepts that delete. If the workout is
        used in a plan, the server can refuse the delete with HTTP 200 and
        ``error`` true. That refusal raises ``RequestRefusedError`` and does
        not read the list.

        After an accepted delete the method reads the list. If the workout is
        gone, the call succeeds. If it is still present, the method waits
        0.5, 1, 2 and 4 seconds and reads the list after each wait. If the
        workout is still present, or a confirming read fails, the method
        raises ``WriteOutcomeUnknownError``. The library does not send the
        delete again. The caller can call this method again with the same id.

        The write is not repeated after a timeout, a dropped connection,
        HTTP 429 or a 5xx response. When the client was created with
        ``username`` and ``password``, it is sent once more after a rejected
        token, because the server did not apply the first one. A rejected
        token on a confirming read is retried from that read and does not
        send the delete again. If the write was sent and it is unknown
        whether the server applied it, the method raises
        ``WriteOutcomeUnknownError``.

        Args:
            workout: Custom workout or custom workout identifier.

        Raises:
            ValueError: ``workout`` is not a ``CustomWorkout`` or an id, or
                the id is not a decimal number without leading zeros and at
                most 19 digits.
            AuthenticationError: The token is missing or was rejected, or
                automatic login failed.
            RateLimitError: HTTP 429 on the write.
            APIError: The server returned another unsuccessful HTTP status.
            TransportError: The write request was not sent, or the client is
                closed.
            WriteOutcomeUnknownError: The write was sent, but it is unknown
                whether the server applied it.
            RequestRefusedError: The write was refused with body code 400-499,
                or the delete was refused because the workout is used in a plan.
            SessionStoreError: The session could not be read or written.
        """
        workout_id = _id_from_object_or_id(
            "workout", workout, (CustomWorkout,), "a CustomWorkout or an id"
        )
        _require_workout_id(workout_id)
        path = custom_delete_path(workout_id)
        with self._lock:
            self._prepare()
            self._with_reauth(lambda: self._delete_custom_workout(path))
            try:
                self._with_reauth(lambda: self._confirm_custom_delete(workout_id))
            except MyWhooshError as exc:
                raise WriteOutcomeUnknownError("delete_custom_workout outcome is unknown") from exc

    def get_free_workout_slots(self) -> int:
        """Return the number of free custom workout slots.

        Each new custom workout occupies one slot. Changing a workout does
        not occupy a slot. Deleting a workout frees a slot. A negative
        value is returned as sent.

        Returns:
            Free custom workout slots.

        Raises:
            AuthenticationError: The token is missing or was rejected, or
                automatic login failed.
            RateLimitError: HTTP 429 after all attempts, or a retry wait over
                60 seconds.
            APIError: The server returned another unsuccessful HTTP status.
            TransportError: The request timed out, the connection dropped, or
                the client is closed.
            RequestRefusedError: The server refused the credits request.
            ResponseError: The credits body could not be parsed.
            SessionStoreError: The session could not be read or written.
        """
        with self._lock:
            self._prepare()
            return self._with_reauth(self._read_free_workout_slots)

    def list_custom_workouts(self) -> tuple[CustomWorkout, ...]:
        """Return custom workouts of the logged-in account.

        An empty list is an empty tuple.

        Returns:
            Custom workouts.

        Raises:
            AuthenticationError: The token is missing or was rejected, or
                automatic login failed.
            RateLimitError: HTTP 429 after all attempts, or a retry wait over
                60 seconds.
            APIError: The server returned another unsuccessful HTTP status.
            TransportError: The request timed out, the connection dropped, or
                the client is closed.
            RequestRefusedError: The server refused the custom workout request.
            ResponseError: The custom workout body could not be parsed.
            SessionStoreError: The session could not be read or written.
        """
        with self._lock:
            self._prepare()
            return self._with_reauth(self._read_custom_workouts)

    def schedule_workout(
        self,
        workout: Workout | CustomWorkout | CalendarEntry,
        start: datetime,
    ) -> CalendarEntry:
        """Place one workout on the calendar and return the entry from the server.

        ``workout`` must be a ``Workout``, ``CustomWorkout`` or a calendar
        ``workout`` entry. Title, description, duration and TSS are taken from
        that object. ``tss=None`` is sent as 0. ``start`` must be a datetime
        with a timezone. Fractional seconds of ``start`` and duration are
        rounded up. Duration must be greater than zero. The app plans workouts
        by day. ``start`` selects the day, and its time is stored as sent.

        The write is not repeated after a timeout, a dropped connection,
        HTTP 429 or a 5xx response. When the client was created with
        ``username`` and ``password``, it is sent once more after a rejected
        token, because the server did not apply the first one. If the write
        was sent and it is unknown whether the server applied it, the method
        raises ``WriteOutcomeUnknownError``.

        Args:
            workout: Catalog workout, custom workout or calendar workout entry.
            start: Aware datetime of the planned day.

        Returns:
            Calendar entry parsed from the create response.

        Raises:
            ValueError: An argument is invalid.
            AuthenticationError: The token is missing or was rejected, or
                automatic login failed.
            RateLimitError: HTTP 429 on the write.
            APIError: The server returned another unsuccessful HTTP status.
            TransportError: The write request was not sent, or the client is
                closed.
            WriteOutcomeUnknownError: The write was sent, but it is unknown
                whether the server applied it.
            RequestRefusedError: The write was refused with body code 400-499.
            SessionStoreError: The session could not be read or written.
        """
        start_epoch = _calendar_epoch("start", start)
        body = schedule_workout_body(workout, start_epoch)
        with self._lock:
            self._prepare()
            return self._with_reauth(lambda: self._create_calendar_entry(body))

    def delete_calendar_entry(self, entry: CalendarEntry | str) -> None:
        """Delete one calendar entry.

        The method deletes the entry with that id, including a completed
        entry if the server allows it. It does not check the entry state.
        Deleting an entry that is already gone is not an error. After
        ``WriteOutcomeUnknownError``, call ``delete_calendar_entry`` again
        with the same id. HTTP 404 that does not report a missing entry
        raises ``APIError``.

        The write is not repeated after a timeout, a dropped connection,
        HTTP 429 or a 5xx response. When the client was created with
        ``username`` and ``password``, it is sent once more after a rejected
        token, because the server did not apply the first one. If the write
        was sent and it is unknown whether the server applied it, the method
        raises ``WriteOutcomeUnknownError``.

        Args:
            entry: Calendar entry or calendar entry identifier.

        Raises:
            ValueError: ``entry`` is not a ``CalendarEntry`` or an id, or the
                id is empty or unsafe for the request path.
            AuthenticationError: The token is missing or was rejected, or
                automatic login failed.
            RateLimitError: HTTP 429 on the write.
            APIError: The server returned another unsuccessful HTTP status,
                including HTTP 404 that does not mean the entry is missing.
            TransportError: The write request was not sent, or the client is
                closed.
            WriteOutcomeUnknownError: The write was sent, but it is unknown
                whether the server applied it.
            RequestRefusedError: The write was refused with body code 400-499.
            SessionStoreError: The session could not be read or written.
        """
        entry_id = _id_from_object_or_id(
            "entry", entry, (CalendarEntry,), "a CalendarEntry or an id"
        )
        path = calendar_entry_path(entry_id)
        with self._lock:
            self._prepare()
            self._with_reauth(lambda: self._delete_calendar_entry(path))

    def download_fit(self, activity: Activity | str) -> bytes:
        """Download the original FIT file of one activity.

        ``activity`` is an ``Activity`` or a string ``activity_file_id``. The
        string is not ``Activity.id``. An ``Activity`` must have
        ``activity_file_id``. The session must contain ``whoosh_id``. The file
        host does not receive the access token. Only the FIT header size and
        the declared length are checked. The CRC is not checked. The returned
        bytes are the original file. With a cache, a hit sends no request and
        does not need a session.

        Args:
            activity: Activity or ``activity_file_id`` of the FIT file.

        Returns:
            Original FIT bytes.

        Raises:
            ValueError: ``activity`` is not an ``Activity`` or a non-empty
                string, or the activity has no ``activity_file_id``.
            AuthenticationError: The token or ``whoosh_id`` is missing, the
                token was rejected, or automatic login failed.
            RateLimitError: HTTP 429 after all attempts, or a retry wait over
                60 seconds.
            APIError: The server returned another unsuccessful HTTP status.
            TransportError: The request timed out, the connection dropped, or
                the client is closed.
            RequestRefusedError: The server refused the file address request.
            ResponseError: The file address or the FIT body could not be used.
            SessionStoreError: The session could not be read or written.
        """
        file_id = _activity_file_id(activity)
        with self._lock:
            self._require_ready()
            cached = self._cached_parsed(fit_cache_key(file_id), _parsed_fit, max_age=None)
            if cached is not None:
                return cached
            self._prepare(whoosh_id=True)
            payload = self._with_reauth(lambda: self._read_fit(file_id))
            self._cache_save(fit_cache_key(file_id), payload)
            return payload

    def get_activity_summary(self, activity: Activity | str) -> ActivitySummary:
        """Return the server summary of one activity.

        ``activity`` is an ``Activity`` or a string ``activity_file_id``. The
        string is not ``Activity.id``. An ``Activity`` must have
        ``activity_file_id``. The session does not need ``whoosh_id``. This is
        a separate request for each activity. ``intensity_factor`` and ``tss``
        are the values reported by the server. The returned summary includes
        ``activity_file_id``. With a cache, a hit sends no request and does
        not need a session. A summary is stored only when all five metrics
        are present.

        Args:
            activity: Activity or ``activity_file_id`` of the summary.

        Returns:
            Activity summary.

        Raises:
            ValueError: ``activity`` is not an ``Activity`` or a non-empty
                string, or the activity has no ``activity_file_id``.
            AuthenticationError: The token is missing or was rejected, or
                automatic login failed.
            RateLimitError: HTTP 429 after all attempts, or a retry wait over
                60 seconds.
            APIError: The server returned another unsuccessful HTTP status.
            TransportError: The request timed out, the connection dropped, or
                the client is closed.
            RequestRefusedError: The server refused the summary request.
            ResponseError: The summary body could not be parsed.
            SessionStoreError: The session could not be read or written.
        """
        file_id = _activity_file_id(activity)
        with self._lock:
            self._require_ready()
            cached = self._cached_summary(file_id)
            if cached is not None:
                return cached
            self._prepare()

            def load_summary() -> tuple[bytes, ActivitySummary]:
                content = self._read_activity_summary_bytes(file_id)
                return content, parse_activity_summary(content, file_id)

            content, summary = self._with_reauth(load_summary)
            if _summary_complete(summary):
                self._cache_save(summary_cache_key(file_id), content)
            return summary

    def get_profile(self) -> Profile:
        """Return the account profile.

        The session must contain ``whoosh_id``. A custom ``SessionStore`` must
        save that field. If it is missing, log in again with a store that keeps
        ``whoosh_id``. Weight is kilograms, height is centimetres, FTP and
        power are watts, heart rate is beats per minute. For those measures
        zero is ``None``. Totals and progress keep zero. A rejected token
        raises ``AuthenticationError``.

        Returns:
            Account profile.

        Raises:
            AuthenticationError: The token or ``whoosh_id`` is missing, the
                token was rejected, or automatic login failed.
            RateLimitError: HTTP 429 after all attempts, or a retry wait over
                60 seconds.
            APIError: The server returned another unsuccessful HTTP status.
            TransportError: The request timed out, the connection dropped, or
                the client is closed.
            ResponseError: The profile body could not be parsed.
            SessionStoreError: The session could not be read or written.
        """
        with self._lock:
            self._prepare(whoosh_id=True)
            return self._with_reauth(self._read_profile)

    def update_profile(
        self,
        *,
        ftp_watts: float | None = None,
        weight_kg: float | None = None,
        height_cm: float | None = None,
    ) -> Profile:
        """Write FTP, weight or height and return the profile read back from the server.

        ``None`` leaves a field unchanged. Other profile fields stay unchanged.
        Values must be real: FTP and weight affect the race category, and
        MyWhoosh rules forbid changing weight or height during a competition.
        Do not call this during a ride or while the official app is open:
        changes made between the read and the write are lost. Weight and
        height verified by MyWhoosh for racing are not affected.

        An update is not repeated after a timeout, a dropped connection,
        HTTP 429 or a 5xx response. When the client was created with
        ``username`` and ``password``, it is sent once more after a rejected
        token, because the server did not apply the first one. If the write
        was sent and it is unknown whether the server applied it, or the
        confirming read failed, the method raises ``WriteOutcomeUnknownError``.

        Args:
            ftp_watts: New FTP in watts, or ``None`` to leave it unchanged.
            weight_kg: New weight in kilograms, or ``None`` to leave it unchanged.
            height_cm: New height in centimetres, or ``None`` to leave it unchanged.

        Returns:
            Profile read back from the server after the update.

        Raises:
            ValueError: No field was given, or a value is not a finite number
                greater than zero.
            AuthenticationError: The token or ``whoosh_id`` is missing, the
                token was rejected, or automatic login failed.
            RateLimitError: HTTP 429 on the write, or the retry limit was
                reached on a read.
            APIError: The server returned another unsuccessful HTTP status.
            TransportError: A read timed out or dropped, the write request
                was not sent, or the client is closed.
            WriteOutcomeUnknownError: The write was sent, but it is unknown
                whether the server applied it.
            ResponseError: A profile read body could not be parsed.
            SessionStoreError: The session could not be read or written.
        """
        changes = ProfileChanges(ftp_watts=ftp_watts, weight_kg=weight_kg, height_cm=height_cm)
        with self._lock:
            self._prepare(whoosh_id=True)
            return self._update_profile(changes)

    def iter_activities(self, *, since: datetime | None = None) -> Iterator[Activity]:
        """Yield activities, newest first, requesting pages as they are read.

        ``since`` keeps activities whose start is at or after that instant.
        It must be a datetime with a timezone. ``None`` reads the full list.
        If ``started_at`` is missing, ``created_at`` is used. If both are
        missing, the activity is yielded. Reading stops as soon as older
        activities are reached.

        Pages are requested as you read. An activity that appears twice is
        returned once. Incomplete paging data raises ``ResponseError``. If an
        activity is deleted while reading, a record can be skipped or the next
        request can raise ``RequestRefusedError`` or ``ResponseError``. Start
        the read again in that case.

        Args:
            since: Inclusive lower bound. ``None`` reads every activity.

        Yields:
            Each matching activity, newest first.

        Raises:
            ValueError: ``since`` is not a datetime with a timezone.
            AuthenticationError: The token is missing or was rejected, or
                automatic login failed.
            RateLimitError: HTTP 429 after all attempts, or a retry wait over
                60 seconds.
            APIError: The server returned another unsuccessful HTTP status.
            TransportError: The request timed out, the connection dropped, or
                the client is closed.
            RequestRefusedError: The server refused an activities page.
            ResponseError: A page could not be parsed, or paging data is incomplete.
            SessionStoreError: The session could not be read or written.
        """
        if since is not None:
            _require_aware_datetime("since", since)
        return self._iter_activities(since)

    def _iter_activities(self, since: datetime | None) -> Iterator[Activity]:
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
                if since is None:
                    yield activity
                    continue
                stamp = (
                    activity.started_at if activity.started_at is not None else activity.created_at
                )
                if stamp is None or stamp >= since:
                    yield activity
                # The server does not document which date it sorts by. Stopping on
                # created_at is safe for both: created_at is never earlier than
                # started_at, so every later item also started before since.
                if activity.created_at is not None and activity.created_at < since:
                    return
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

    def _read_calendar(self, start_epoch: int, end_epoch: int) -> tuple[CalendarEntry, ...]:
        response = self._authorized_request(
            "GET",
            f"{CALENDAR_PATH}?startDate={start_epoch}&endDate={end_epoch}",
            json=None,
            base_url=SERVICE_BASE_URL,
            retry=RetryPolicy.READ,
        )
        return parse_calendar(response.content)

    def _create_calendar_entry(self, body: dict[str, object]) -> CalendarEntry:
        return self._write(
            "schedule_workout",
            "POST",
            CALENDAR_CREATE_PATH,
            json=body,
            base_url=SERVICE_BASE_URL,
            parser=_parse_created_entry,
        )

    def _delete_calendar_entry(self, path: str) -> None:
        self._write(
            "delete_calendar_entry",
            "DELETE",
            path,
            json=None,
            base_url=SERVICE_BASE_URL,
            parser=_parse_deleted_entry,
            accept_error=missing_calendar_entry,
        )

    def _read_activities(self, page: int, limit: int) -> ActivityPage:
        response = self._authorized_request(
            "POST",
            ACTIVITIES_PATH,
            json={"page": page, "limit": limit, "sortDate": "DESC"},
            base_url=SERVICE_BASE_URL,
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

    def _update_profile(self, changes: ProfileChanges) -> Profile:
        payload = self._with_reauth(self._load_profile_payload)
        current = parse_profile(payload)
        if changes.mismatch(current) is None:
            return current
        player_data = player_data_text(payload, changes)
        self._with_reauth(lambda: self._write_profile(player_data))
        try:
            confirmed = self._with_reauth(self._read_profile)
        except MyWhooshError as exc:
            raise WriteOutcomeUnknownError("update_profile outcome is unknown") from exc
        mismatch = changes.mismatch(confirmed)
        if mismatch is not None:
            raise WriteOutcomeUnknownError("update_profile outcome is unknown") from ResponseError(
                f"profile update was not confirmed: {mismatch}"
            )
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
        self._write(
            "update_profile",
            "PUT",
            PROFILE_PATH,
            json=body,
            rejected=frozenset({426}),
            parser=_ignore_write_response,
        )

    def _read_favorites(self) -> tuple[FavoriteWorkout, ...]:
        return favorites_from_items(self._read_favorite_items())

    def _read_favorite_items(self) -> tuple[dict[str, object], ...]:
        _session, whoosh_id = self._session_with_whoosh_id()
        query = f"player_id={quote(whoosh_id, safe='')}&type={FAVORITE_TYPE}"
        response = self._authorized_request(
            "POST",
            f"{FAVORITE_PATH}?{query}",
            json=None,
            base_url=FAVORITE_BASE_URL,
            retry=RetryPolicy.READ,
        )
        return parse_favorite_items(response.content)

    def _write_favorite_add(
        self,
        workout_id: str,
        title: str,
    ) -> tuple[tuple[dict[str, object], ...], bool]:
        items = self._read_favorite_items()
        if any(favorite_item_id(item) == workout_id for item in items):
            return items, False
        sent = (*items, new_favorite_item(workout_id, title))
        self._write_favorite_items("add_favorite_workout", sent)
        return sent, True

    def _write_favorite_remove(
        self,
        workout_id: str,
    ) -> tuple[tuple[dict[str, object], ...], bool]:
        items = self._read_favorite_items()
        kept = tuple(item for item in items if favorite_item_id(item) != workout_id)
        if len(kept) == len(items):
            return items, False
        self._write_favorite_items("remove_favorite_workout", kept)
        return kept, True

    def _finish_favorite_write(
        self,
        operation: str,
        writer: Callable[[], tuple[tuple[dict[str, object], ...], bool]],
    ) -> tuple[FavoriteWorkout, ...]:
        items, written = self._with_reauth(writer)
        if not written:
            return favorites_from_items(items)
        return self._confirm_favorite_write(operation, items)

    def _write_favorite_items(
        self,
        operation: str,
        items: tuple[dict[str, object], ...],
    ) -> None:
        _session, whoosh_id = self._session_with_whoosh_id()
        self._write(
            operation,
            "POST",
            FAVORITE_UPLOAD_PATH,
            json=None,
            data={"player_id": whoosh_id, "type": FAVORITE_TYPE},
            files={
                "file": (
                    FAVORITE_FILE_NAME,
                    favorite_upload_bytes(items),
                    "application/json",
                )
            },
            base_url=FAVORITE_BASE_URL,
            parser=_parse_favorite_write,
        )

    def _confirm_favorite_write(
        self,
        operation: str,
        sent: tuple[dict[str, object], ...],
    ) -> tuple[FavoriteWorkout, ...]:
        try:
            return self._with_reauth(lambda: self._confirm_favorite_items(sent))
        except MyWhooshError as exc:
            raise WriteOutcomeUnknownError(f"{operation} outcome is unknown") from exc

    def _confirm_favorite_items(
        self,
        sent: tuple[dict[str, object], ...],
    ) -> tuple[FavoriteWorkout, ...]:
        confirmed = self._read_favorites()
        if {item.id for item in confirmed} != {favorite_item_id(item) for item in sent}:
            raise ResponseError("favorite update was not confirmed")
        return confirmed

    def _read_route_bytes(self) -> bytes:
        response = self._authorized_request(
            "GET",
            ROUTES_PATH,
            json=None,
            retry=RetryPolicy.READ,
        )
        return response.content

    def _read_achievements(self) -> tuple[Achievement, ...]:
        catalog: bytes | None = None

        def operation() -> tuple[Achievement, ...]:
            nonlocal catalog
            if catalog is None:
                catalog = self._read_cached_achievement_catalog()
            return parse_achievements(catalog, self._read_achievement_progress())

        return self._with_reauth(operation)

    def _read_cached_achievement_catalog(self) -> bytes:
        cached = self._cache_load(ACHIEVEMENTS_CACHE_KEY, max_age=self._catalog_max_age)
        if cached is not None:
            try:
                parse_achievement_catalog(cached)
            except (RequestRefusedError, ResponseError):
                cached = None
            else:
                return cached
        catalog = self._read_achievement_catalog()
        parse_achievement_catalog(catalog)
        self._cache_save(ACHIEVEMENTS_CACHE_KEY, catalog)
        return catalog

    def _read_achievement_catalog(self) -> bytes:
        response = self._authorized_request(
            "GET",
            f"{CHALLENGES_PATH}?sportType={SPORT_TYPE}",
            json=None,
            retry=RetryPolicy.READ,
        )
        return response.content

    def _read_achievement_progress(self) -> bytes:
        _session, whoosh_id = self._session_with_whoosh_id()
        query = f"UserId={quote(whoosh_id, safe='')}&sportType={SPORT_TYPE}"
        response = self._authorized_request(
            "GET",
            f"{PROGRESS_PATH}?{query}",
            json=None,
            retry=RetryPolicy.READ,
        )
        return response.content

    def _read_workout_zip(self) -> bytes:
        response = self._authorized_request(
            "GET",
            LIBRARY_PATH,
            json=None,
            retry=RetryPolicy.READ,
        )
        url = parse_library_zip_url(response.content)
        return download_file(
            self._http,
            url,
            timeout=self._timeout,
            user_agent_prefix=self._user_agent_prefix,
        )

    def _read_free_workout_slots(self) -> int:
        response = self._authorized_request(
            "GET",
            CREDITS_PATH,
            json=None,
            base_url=COACHING_BASE_URL,
            retry=RetryPolicy.READ,
        )
        return parse_free_workout_slots(response.content)

    def _read_custom_workouts(self) -> tuple[CustomWorkout, ...]:
        return tuple(item.workout for item in self._read_custom_records())

    def _read_custom_records(self) -> tuple[CustomWorkoutRecord, ...]:
        response = self._authorized_request(
            "GET",
            CUSTOM_PATH,
            json=None,
            base_url=COACHING_BASE_URL,
            retry=RetryPolicy.READ,
        )
        return parse_custom_records(response.content)

    def _write_custom_workout(self, operation: str, workout: dict[str, object]) -> None:
        self._write(
            operation,
            "POST",
            CUSTOM_WRITE_PATH,
            json=custom_write_body(workout),
            base_url=COACHING_BASE_URL,
            parser=_parse_custom_write,
        )

    def _delete_custom_workout(self, path: str) -> None:
        self._write(
            "delete_custom_workout",
            "DELETE",
            path,
            json=None,
            base_url=COACHING_BASE_URL,
            parser=_parse_custom_delete,
        )

    def _confirm_custom_delete(self, workout_id: str) -> None:
        if not self._custom_workout_listed(workout_id):
            return
        for seconds in _DELETE_CONFIRM_WAITS:
            _sleep(seconds)
            if not self._custom_workout_listed(workout_id):
                return
        raise ResponseError("custom workout delete was not confirmed")

    def _custom_workout_listed(self, workout_id: str) -> bool:
        return find_custom_record(self._read_custom_records(), workout_id) is not None

    def _read_activity_summary_bytes(self, file_id: str) -> bytes:
        response = self._authorized_request(
            "POST",
            SUMMARY_PATH,
            json={"fileId": file_id},
            base_url=SERVICE_BASE_URL,
            retry=RetryPolicy.READ,
        )
        return response.content

    def _cached_summary(self, file_id: str) -> ActivitySummary | None:
        content = self._cache_load(summary_cache_key(file_id), max_age=None)
        if content is None:
            return None
        try:
            return parse_activity_summary(content, file_id)
        except (RequestRefusedError, ResponseError):
            return None

    def _cached_parsed(
        self,
        key: str,
        parser: Callable[[bytes], _T],
        *,
        max_age: timedelta | None,
    ) -> _T | None:
        content = self._cache_load(key, max_age=max_age)
        if content is None:
            return None
        try:
            return parser(content)
        except (RequestRefusedError, ResponseError):
            return None

    def _cache_load(self, key: str, *, max_age: timedelta | None) -> bytes | None:
        cache = self._cache
        if cache is None:
            return None
        try:
            return cache.load(key, max_age=max_age)
        except OSError:
            _LOGGER.warning("cache read failed")
            return None

    def _cache_save(self, key: str, content: bytes) -> None:
        cache = self._cache
        if cache is None:
            return
        try:
            cache.save(key, content)
        except OSError:
            _LOGGER.warning("cache write failed")

    def _read_fit(self, file_id: str) -> bytes:
        _session, whoosh_id = self._session_with_whoosh_id()
        response = self._authorized_request(
            "POST",
            DOWNLOAD_PATH,
            json={"key": whoosh_id, "fileId": file_id},
            base_url=SERVICE_BASE_URL,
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
            error, retry_error, cause = exc.error, exc.retry_error, exc.__cause__
        credentials = self._credentials
        if credentials is not None and self._auto_login_budget > 0:
            self._auto_login_once(credentials)
            try:
                return operation()
            except TokenRejectedError as exc:
                error, cause = exc.retry_error, exc.__cause__
        elif self._credentials is not None:
            error = retry_error
        raise error from (None if cause is error else cause)

    def _prepare(self, *, whoosh_id: bool = False) -> None:
        self._require_ready()
        self._auto_login_budget = 1 if self._credentials is not None else 0
        self._ensure_session(whoosh_id=whoosh_id)

    def _ensure_session(self, *, whoosh_id: bool) -> None:
        if self._session_ready(whoosh_id=whoosh_id):
            return
        credentials = self._credentials
        if credentials is not None:
            self._auto_login_once(credentials)
        if not self._token_present():
            raise AuthenticationError("token is missing")
        if whoosh_id:
            self._session_with_whoosh_id()

    def _session_ready(self, *, whoosh_id: bool) -> bool:
        if not self._token_present():
            return False
        if not whoosh_id:
            return True
        session = self._session_store.load()
        stored = None if session is None else session.whoosh_id
        return stored is not None and stored != ""

    def _auto_login_once(self, credentials: tuple[str, str]) -> None:
        if self._remembered_login is not None:
            error_type, message = self._remembered_login
            raise error_type(message)
        self._auto_login_budget -= 1
        try:
            self._login(*credentials)
        except SessionBusyError:
            raise
        except DeviceTrustError as exc:
            self._remembered_login = (DeviceTrustError, str(exc))
            raise
        except AuthenticationError as exc:
            self._remembered_login = (AuthenticationError, str(exc))
            raise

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

    def _write(
        self,
        operation: str,
        method: str,
        url: str,
        *,
        json: object | None,
        parser: Callable[[Response], _T],
        base_url: str = DEFAULT_BASE_URL,
        rejected: frozenset[int] = frozenset(),
        data: dict[str, str] | None = None,
        files: dict[str, tuple[str, bytes, str]] | None = None,
        accept_error: Callable[[int, bytes], bool] | None = None,
    ) -> _T:
        try:
            response = self._authorized_request(
                method,
                url,
                json=json,
                retry=RetryPolicy.WRITE,
                base_url=base_url,
                rejected=rejected,
                data=data,
                files=files,
                accept_error=accept_error,
            )
            return parser(response)
        except WriteOutcomeUnknownError as exc:
            raise WriteOutcomeUnknownError(f"{operation} outcome is unknown") from exc.__cause__

    def _authorized_request(
        self,
        method: str,
        url: str,
        *,
        json: object | None,
        retry: RetryPolicy,
        base_url: str = DEFAULT_BASE_URL,
        rejected: frozenset[int] = frozenset(),
        data: dict[str, str] | None = None,
        files: dict[str, tuple[str, bytes, str]] | None = None,
        accept_error: Callable[[int, bytes], bool] | None = None,
    ) -> Response:
        try:
            return self._request(
                method,
                url,
                json=json,
                base_url=base_url,
                retry=retry,
                data=data,
                files=files,
                accept_error=accept_error,
            )
        except APIError as exc:
            if exc.status_code == 401:
                raise TokenRejectedError(AuthenticationError("token was rejected")) from exc
            if exc.status_code in rejected:
                raise TokenRejectedError(
                    AuthenticationError("token was rejected"),
                    retry_error=exc,
                ) from exc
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
        data: dict[str, str] | None = None,
        files: dict[str, tuple[str, bytes, str]] | None = None,
        accept_error: Callable[[int, bytes], bool] | None = None,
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
                data=data,
                files=files,
                accept_error=accept_error,
            )
        return Response(status_code=response.status_code, content=response.content)


def _require_aware_datetime(name: str, value: object) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None:
        raise ValueError(f"{name} must be a datetime with a timezone")
    if value.tzinfo.utcoffset(value) is None:
        raise ValueError(f"{name} must be a datetime with a timezone")
    return value


def _calendar_epoch(name: str, value: object) -> int:
    return math.ceil(_require_aware_datetime(name, value).timestamp())


def _require_label(name: str, value: object) -> None:
    if not isinstance(value, str) or value == "" or value.strip() != value:
        raise ValueError(f"{name} must be a non-empty string without surrounding spaces")


def _require_catalog_max_age(value: object) -> timedelta:
    if not isinstance(value, timedelta):
        raise ValueError("catalog_max_age must be a timedelta")
    if value < timedelta(0):
        raise ValueError("catalog_max_age must not be negative")
    return value


def _summary_complete(summary: ActivitySummary) -> bool:
    return all(getattr(summary, name) is not None for name in _SUMMARY_METRICS)


def _parsed_fit(content: bytes) -> bytes:
    check_fit(content)
    return content


def _require_credentials(
    username: object,
    password: object,
) -> tuple[str, str] | None:
    if username is None and password is None:
        return None
    if username is None:
        raise ValueError("username must be a non-empty string")
    if password is None:
        raise ValueError("password must be a non-empty string")
    if not isinstance(username, str) or username == "":
        raise ValueError("username must be a non-empty string")
    if not isinstance(password, str) or password == "":
        raise ValueError("password must be a non-empty string")
    return username, password


def _activity_file_id(activity: object) -> str:
    if isinstance(activity, str):
        if activity == "":
            raise ValueError("activity_file_id must be a non-empty string")
        return activity
    if not isinstance(activity, Activity):
        raise ValueError("activity must be an Activity or activity_file_id")
    file_id = activity.activity_file_id
    if file_id is None or file_id == "":
        raise ValueError("activity has no activity_file_id")
    return file_id


def _require_title(value: object) -> None:
    if not isinstance(value, str) or value.strip() == "":
        raise ValueError("title must be a non-empty string")


def _id_from_object_or_id(
    name: str,
    value: object,
    allowed: tuple[type, ...],
    allowed_text: str,
) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, allowed):
        identifier = getattr(value, "id", None)
        if isinstance(identifier, str):
            return identifier
    raise ValueError(f"{name} must be {allowed_text}")


def _require_workout_id(value: object) -> None:
    if (
        not isinstance(value, str)
        or not value.isascii()
        or not value.isdigit()
        or len(value) > 19
        or (len(value) > 1 and value.startswith("0"))
    ):
        raise ValueError(
            "workout id must be a decimal number without leading zeros and at most 19 digits"
        )


def _require_positive_int(name: str, value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError(f"{name} must be an integer greater than or equal to 1")
    return value


def _parse_created_entry(response: Response) -> CalendarEntry:
    return parse_created_entry(response.content)


def _parse_deleted_entry(response: Response) -> None:
    if response.status_code == 404:
        return
    parse_deleted_entry(response.content)


def _ignore_write_response(_response: Response) -> None:
    return None


def _parse_favorite_write(response: Response) -> None:
    parse_favorite_write(response.content)


def _parse_custom_write(response: Response) -> None:
    parse_custom_write(response.content)


def _parse_custom_delete(response: Response) -> None:
    parse_custom_delete(response.content)
