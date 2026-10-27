from datetime import datetime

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
