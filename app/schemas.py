from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field, HttpUrl, field_validator

from app.models import MAX_URL_LENGTH


class LinkCreate(BaseModel):
    long_url: HttpUrl

    @field_validator("long_url")
    @classmethod
    def fits_column(cls, url: HttpUrl) -> HttpUrl:
        # Measure the normalised URL, which is what gets stored (it can be longer than the input).
        if len(str(url)) > MAX_URL_LENGTH:
            raise ValueError(f"URL must be at most {MAX_URL_LENGTH} characters")
        return url


class LinkOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    short_code: str
    long_url: str
    created_at: datetime


class LinkCreated(LinkOut):
    short_url: str


class DayCount(BaseModel):
    day: date
    clicks: int


class ReferrerCount(BaseModel):
    referrer: str
    clicks: int


class LinkStats(BaseModel):
    short_code: str
    long_url: str
    total_clicks: int
    clicks_per_day: list[DayCount]
    top_referrers: list[ReferrerCount]


class UserCreate(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    email: str


class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"


class ApiKeyCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)


class ApiKeyOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    created_at: datetime


class ApiKeyCreated(ApiKeyOut):
    key: str
