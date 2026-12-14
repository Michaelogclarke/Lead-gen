"""SQLite models. One Business row per real-world business, however many sources found it."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import Column, Text
from sqlmodel import Field, Session, SQLModel, create_engine, select

from leadgen.config import DATA_DIR

STATUSES = ["new", "qualified", "drafted", "contacted", "replied", "won", "lost"]
WEBSITE_STATUSES = ["unknown", "none", "social_only", "poor", "ok"]


def now() -> datetime:
    return datetime.now(timezone.utc)


class Business(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    name: str = Field(index=True)
    contact_name: str | None = None
    trade: str | None = None
    town: str | None = None
    county: str | None = None
    country: str | None = Field(default=None, index=True)  # "IE" | "NI"
    address: str | None = None
    postcode: str | None = None
    phone: str | None = None
    email: str | None = None
    website: str | None = None
    website_status: str = Field(default="unknown", index=True)
    facebook_url: str | None = None
    instagram_url: str | None = None
    is_company: bool | None = None  # True = Ltd etc, False = sole trader / partnership
    new_business: bool = False
    incorporated_on: str | None = None

    status: str = Field(default="new", index=True)
    score: int | None = Field(default=None, index=True)
    offer: str | None = None
    score_reason: str | None = None
    hooks_json: str = Field(default="[]", sa_column=Column(Text))
    notes: str = Field(default="", sa_column=Column(Text))

    do_not_contact: bool = False
    lawful_basis: str = "legitimate interest (business contact details from public listing)"
    follow_up_at: datetime | None = None
    enriched_at: datetime | None = None
    scored_at: datetime | None = None
    created_at: datetime = Field(default_factory=now)
    updated_at: datetime = Field(default_factory=now)

    @property
    def hooks(self) -> list[str]:
        return json.loads(self.hooks_json or "[]")


class LeadSource(SQLModel, table=True):
    """Where a lead came from. external_id makes re-runs idempotent."""

    id: int | None = Field(default=None, primary_key=True)
    business_id: int = Field(foreign_key="business.id", index=True)
    source: str = Field(index=True)  # facebook | places | companies_house | cro | directory | manual
    external_id: str | None = Field(default=None, index=True)
    url: str | None = None
    payload_json: str = Field(default="{}", sa_column=Column(Text))
    created_at: datetime = Field(default_factory=now)

    @property
    def payload(self) -> dict[str, Any]:
        return json.loads(self.payload_json or "{}")


class Audit(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    business_id: int = Field(foreign_key="business.id", index=True)
    url: str
    final_url: str | None = None
    reachable: bool = False
    https: bool = False
    mobile_viewport: bool = False
    pagespeed_mobile: int | None = None
    load_ms: int | None = None
    copyright_year: int | None = None
    builder: str | None = None
    has_contact_form: bool = False
    has_booking: bool = False
    score: int = 0
    issues_json: str = Field(default="[]", sa_column=Column(Text))
    error: str | None = None
    created_at: datetime = Field(default_factory=now)

    @property
    def issues(self) -> list[str]:
        return json.loads(self.issues_json or "[]")


class Draft(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    business_id: int = Field(foreign_key="business.id", index=True)
    email_subject: str = ""
    email_body: str = Field(default="", sa_column=Column(Text))
    fb_message: str = Field(default="", sa_column=Column(Text))
    created_at: datetime = Field(default_factory=now)


class Activity(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    business_id: int = Field(foreign_key="business.id", index=True)
    kind: str  # created | status | contacted | note | enriched | scored | drafted | error
    note: str = Field(default="", sa_column=Column(Text))
    created_at: datetime = Field(default_factory=now)


class KV(SQLModel, table=True):
    """Small key/value store, e.g. the discovery cursor."""

    key: str = Field(primary_key=True)
    value: str = ""


_engine = None


def engine():
    global _engine
    if _engine is None:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        _engine = create_engine(
            f"sqlite:///{DATA_DIR / 'leads.db'}",
            connect_args={"check_same_thread": False, "timeout": 30},
        )
        SQLModel.metadata.create_all(_engine)
    return _engine


def session() -> Session:
    return Session(engine(), expire_on_commit=False)


def log(s: Session, business_id: int, kind: str, note: str = "") -> None:
    s.add(Activity(business_id=business_id, kind=kind, note=note))


def kv_get(key: str, default: str = "") -> str:
    with session() as s:
        row = s.get(KV, key)
        return row.value if row else default


def kv_set(key: str, value: str) -> None:
    with session() as s:
        row = s.get(KV, key) or KV(key=key)
        row.value = value
        s.add(row)
        s.commit()


def latest_audit(s: Session, business_id: int) -> Audit | None:
    return s.exec(
        select(Audit).where(Audit.business_id == business_id).order_by(Audit.id.desc())
    ).first()


def latest_draft(s: Session, business_id: int) -> Draft | None:
    return s.exec(
        select(Draft).where(Draft.business_id == business_id).order_by(Draft.id.desc())
    ).first()
