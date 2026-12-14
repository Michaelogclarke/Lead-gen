"""SQLite models. One Business row per real-world business, however many sources found it."""

from __future__ import annotations

import json
import ssl
from datetime import datetime, timezone
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from sqlalchemy import Column, Text, inspect, text
from sqlmodel import Field, Session, SQLModel, create_engine, select

from leadgen.config import DATA_DIR, env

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

    # Online presence (checked by web search for new registrations).
    # None = not checked, True = found somewhere, False = nothing found yet.
    has_presence: bool | None = Field(default=None, index=True)
    presence_checked_at: datetime | None = None
    presence_json: str | None = Field(default="{}", sa_column=Column(Text))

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

    @property
    def presence(self) -> dict[str, Any]:
        return json.loads(self.presence_json or "{}")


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


TABLES = [Business, LeadSource, Audit, Draft, Activity, KV]  # parents before children

_engine = None


def sqlite_url() -> str:
    return f"sqlite:///{DATA_DIR / 'leads.db'}"


def postgres_url(url: str) -> tuple[str, bool]:
    """Neon/Render give 'postgres(ql)://...?sslmode=require'. Returns a pg8000 URL and whether
    to use SSL. pg8000 is pure Python (no DLLs for Windows to block) and doesn't read libpq
    options like sslmode or channel_binding from the URL, so they're stripped and SSL is set up
    in code instead."""
    for prefix in ("postgres://", "postgresql://", "postgresql+psycopg://", "postgresql+pg8000://"):
        if url.startswith(prefix):
            url = "postgresql+pg8000://" + url[len(prefix):]
            break
    parts = urlsplit(url)
    query = dict(parse_qsl(parts.query))
    sslmode = query.pop("sslmode", None)
    query.pop("channel_binding", None)
    host = parts.hostname or ""
    use_ssl = sslmode not in (None, "disable") or host.endswith(".neon.tech") or (
        sslmode is None and host not in ("localhost", "127.0.0.1", "::1"))
    return urlunsplit(parts._replace(query=urlencode(query))), use_ssl


def make_engine(url: str):
    if url.startswith("sqlite"):
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        eng = create_engine(url, connect_args={"check_same_thread": False, "timeout": 30})
    else:
        pg_url, use_ssl = postgres_url(url)
        args = {"ssl_context": ssl.create_default_context()} if use_ssl else {}
        # Neon suspends idle databases, so test connections before use and recycle them.
        eng = create_engine(pg_url, connect_args=args, pool_pre_ping=True, pool_recycle=300,
                            pool_size=5, max_overflow=5)
    SQLModel.metadata.create_all(eng)
    add_missing_columns(eng)
    return eng


def add_missing_columns(eng) -> list[str]:
    """create_all() makes missing tables but never alters existing ones. When a field is added
    to a model, add its column to databases created before (as nullable, so old rows are fine)."""
    insp = inspect(eng)
    added = []
    with eng.begin() as conn:
        for table in SQLModel.metadata.sorted_tables:
            existing = {c["name"] for c in insp.get_columns(table.name)}
            for col in table.columns:
                if col.name not in existing:
                    ddl = col.type.compile(dialect=eng.dialect)
                    conn.execute(text(f'ALTER TABLE {table.name} ADD COLUMN "{col.name}" {ddl}'))
                    if col.index:
                        conn.execute(text(f'CREATE INDEX IF NOT EXISTS ix_{table.name}_{col.name} '
                                          f'ON {table.name} ("{col.name}")'))
                    added.append(f"{table.name}.{col.name}")
    return added


def engine():
    """Postgres when DATABASE_URL is set (e.g. Neon), otherwise data/leads.db."""
    global _engine
    if _engine is None:
        _engine = make_engine(env("DATABASE_URL") or sqlite_url())
    return _engine


def backend() -> str:
    return engine().dialect.name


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
