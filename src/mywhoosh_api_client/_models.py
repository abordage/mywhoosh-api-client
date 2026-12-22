"""Response models. Unknown fields do not fail validation."""

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field


class LoginResult(BaseModel):
    """Successful login. Tokens stay in the session store."""

    model_config = ConfigDict(frozen=True, extra="ignore")

    whoosh_id: str | None = None


class _LoginResponse(BaseModel):
    """Parsed login body. Token fields are omitted from the representation."""

    model_config = ConfigDict(frozen=True, extra="ignore")

    access_token: str = Field(alias="AccessToken", repr=False)
    refresh_token: str | None = Field(default=None, alias="RefreshToken", repr=False)
    whoosh_id: str | None = Field(default=None, alias="WhooshId")


class Activity(BaseModel):
    """One activity. The identifier, title, route and times are omitted from ``repr``."""

    model_config = ConfigDict(frozen=True, extra="ignore", populate_by_name=True)

    id: str = Field(min_length=1, repr=False)
    title: str | None = Field(default=None, repr=False)
    type: str | None = None
    sport_type: str | None = Field(default=None, alias="sportType")
    route_name: str | None = Field(default=None, alias="routeName", repr=False)
    started_at: AwareDatetime | None = Field(default=None, alias="startDatetime", repr=False)
    created_at: AwareDatetime | None = Field(default=None, alias="createdAt", repr=False)

    def __repr__(self) -> str:
        return "Activity()"


class ActivityPage(BaseModel):
    """One page of activities. Page counters are absent when the server omitted them."""

    model_config = ConfigDict(frozen=True, extra="ignore")

    activities: tuple[Activity, ...]
    current_page: int | None = None
    total_pages: int | None = None
    total_count: int | None = None
