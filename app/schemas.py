from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, HttpUrl


class LinkCreate(BaseModel):
    long_url: HttpUrl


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
