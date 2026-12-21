"""Response models. Unknown fields do not fail validation."""

from pydantic import BaseModel, ConfigDict, Field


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
