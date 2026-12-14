"""Insert-or-merge leads so the same business found by several sources becomes one row."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

from rapidfuzz import fuzz
from sqlmodel import Session, select

from leadgen import geo
from leadgen.config import settings
from leadgen.db import Business, LeadSource, log, now


@dataclass
class Candidate:
    name: str
    source: str
    external_id: str | None = None
    source_url: str | None = None
    payload: dict[str, Any] = field(default_factory=dict)
    contact_name: str | None = None
    trade: str | None = None
    town: str | None = None
    county: str | None = None
    country: str | None = None
    address: str | None = None
    postcode: str | None = None
    phone: str | None = None
    email: str | None = None
    website: str | None = None
    facebook_url: str | None = None
    instagram_url: str | None = None
    is_company: bool | None = None
    new_business: bool = False
    incorporated_on: str | None = None
    notes: str | None = None


MERGE_FIELDS = (
    "contact_name", "trade", "town", "county", "country", "address", "postcode", "phone",
    "email", "website", "facebook_url", "instagram_url", "is_company", "incorporated_on",
)


def find_match(s: Session, c: Candidate) -> Business | None:
    if c.external_id:
        src = s.exec(
            select(LeadSource).where(LeadSource.source == c.source,
                                     LeadSource.external_id == c.external_id)
        ).first()
        if src:
            return s.get(Business, src.business_id)

    phone = geo.normalise_phone(c.phone)
    if phone:
        hit = s.exec(select(Business).where(Business.phone == phone)).first()
        if hit:
            return hit

    dom = geo.domain(c.website)
    if dom and not geo.is_social_url(c.website):
        for b in s.exec(select(Business).where(Business.website.is_not(None))):
            if geo.domain(b.website) == dom:
                return b

    if c.facebook_url:
        hit = s.exec(select(Business).where(Business.facebook_url == c.facebook_url)).first()
        if hit:
            return hit

    target = geo.normalise_name(c.name)
    if not target:
        return None
    query = select(Business)
    if c.town:
        query = query.where(Business.town == c.town)
    for b in s.exec(query):
        if fuzz.token_sort_ratio(target, geo.normalise_name(b.name)) >= 92:
            return b
    return None


def upsert(s: Session, c: Candidate) -> tuple[Business, bool]:
    """Returns (business, created). Commits."""
    c.phone = geo.normalise_phone(c.phone) or c.phone
    c.postcode = c.postcode or geo.find_postcode(c.address)
    c.country = c.country or geo.detect_country(
        address=c.address, postcode=c.postcode, phone=c.phone, county=c.county,
        town=c.town, towns=settings().get("towns"),
    )
    if c.is_company is None:
        c.is_company = geo.is_company_name(c.name)
    if c.website and geo.is_social_url(c.website):
        if "facebook" in c.website or "fb." in c.website:
            c.facebook_url = c.facebook_url or c.website
        elif "instagram" in c.website:
            c.instagram_url = c.instagram_url or c.website
        c.website = None

    b = find_match(s, c)
    created = b is None
    if created:
        b = Business(name=c.name)
        s.add(b)
        s.flush()
        log(s, b.id, "created", f"from {c.source}")
    for f in MERGE_FIELDS:
        val = getattr(c, f)
        if val not in (None, "") and getattr(b, f) in (None, ""):
            setattr(b, f, val)
    if c.new_business:
        b.new_business = True
    if c.notes:
        b.notes = (b.notes + "\n" + c.notes).strip() if b.notes else c.notes
    b.updated_at = now()

    exists = c.external_id and s.exec(
        select(LeadSource).where(LeadSource.source == c.source,
                                 LeadSource.external_id == c.external_id)
    ).first()
    if not exists:
        s.add(LeadSource(business_id=b.id, source=c.source, external_id=c.external_id,
                         url=c.source_url, payload_json=json.dumps(c.payload, default=str)))
    s.commit()
    s.refresh(b)
    return b, created
