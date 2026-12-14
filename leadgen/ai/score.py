"""Claude: pull business details out of a Facebook post, and score each lead."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from leadgen.ai.llm import ask
from leadgen.config import settings
from leadgen.db import Audit, Business


class PostExtraction(BaseModel):
    is_business: bool = Field(description="True if the poster runs or represents a business")
    business_name: str | None = Field(description="Trading name if stated or clearly implied, else null")
    contact_name: str | None = Field(description="Person's name, if known")
    trade: str | None = Field(description="e.g. plumber, hair salon, cafe")
    town: str | None
    county: str | None
    phone: str | None
    email: str | None
    website: str | None = Field(description="Any website or link mentioned for the business")
    signal: str = Field(description="One line: why this might be a lead, e.g. 'asking for website recommendations'")


EXTRACT_SYSTEM = (
    "You read posts from Irish and Northern Irish small-business Facebook groups and extract "
    "structured details about the poster's business. Only use what the post and author name "
    "support; use null rather than guessing."
)


def extract_post(author: str, post_text: str, group: str | None) -> PostExtraction:
    prompt = f"Group: {group or 'unknown'}\nAuthor: {author}\n\nPost:\n{post_text[:4000]}"
    return ask(EXTRACT_SYSTEM, prompt, PostExtraction, max_tokens=2000)


Offer = Literal["new_website", "website_redesign", "booking_system", "crm", "custom_system", "not_a_fit"]


class Assessment(BaseModel):
    score: int = Field(description="0-100: how likely and how valuable a sale is")
    offer: Offer = Field(description="The single best thing to pitch first")
    why: str = Field(description="One or two sentences explaining the score")
    hooks: list[str] = Field(description="2-4 specific, factual talking points for outreach, drawn from the data")
    business_type: str = Field(description="Short description, e.g. 'mobile dog groomer'")


SCORE_SYSTEM = """You qualify sales leads for a freelance web developer in Ireland / Northern Ireland.
They sell: {pitch}

Scoring guide:
- 80-100: active local business, no website or a clearly broken/outdated one, reachable contact details.
- 50-79: decent fit but weaker signal (site is mediocre, or contact details are thin).
- 20-49: has a reasonable site; only a CRM/booking/custom-system angle.
- 0-19: not a real trading business, a chain or franchise, or nothing to offer.
Newly incorporated companies with no site are strong leads. Businesses that take bookings
(salons, groomers, trainers, clinics) without online booking are strong booking_system leads.
Trades that quote jobs (builders, roofers) are good CRM/quoting leads if their site is fine.
Hooks must be facts from the data provided, never invented."""


def lead_facts(b: Business, audit: Audit | None, sources: list[str], extra: str = "") -> str:
    lines = [
        f"Name: {b.name}",
        f"Trade: {b.trade or 'unknown'}",
        f"Location: {', '.join(x for x in (b.town, b.county, b.country) if x) or 'unknown'}",
        f"Company type: {'limited company' if b.is_company else 'unknown / possibly sole trader'}",
        f"Found via: {', '.join(sources) or 'unknown'}",
        f"Phone: {'yes' if b.phone else 'no'}; Email: {'yes' if b.email else 'no'}",
        f"Facebook: {b.facebook_url or 'none known'}; Instagram: {b.instagram_url or 'none known'}",
        f"Website status: {b.website_status}",
    ]
    if b.new_business:
        lines.append(f"Newly incorporated: {b.incorporated_on or 'yes'}")
    p = b.presence
    if p.get("summary"):
        lines.append(f"Online presence found by web search: {', '.join(p.get('channels') or []) or 'none'}. "
                     f"{p['summary']}")
        if p.get("other_listings"):
            lines.append(f"Listed on: {', '.join(p['other_listings'][:5])}")
    if b.website:
        lines.append(f"Website: {b.website}")
    if audit:
        if audit.error:
            lines.append(f"Website check failed: {audit.error}")
        lines.append(f"Audit score: {audit.score}/100; builder: {audit.builder or 'unknown'}; "
                     f"online booking: {'yes' if audit.has_booking else 'no'}")
        for issue in audit.issues:
            lines.append(f"- {issue}")
    if b.notes:
        lines.append(f"Notes: {b.notes[:1500]}")
    if extra:
        lines.append(extra)
    return "\n".join(lines)


def assess(facts: str) -> Assessment:
    pitch = settings().get("me", {}).get("pitch", "websites and bespoke business systems")
    a = ask(SCORE_SYSTEM.format(pitch=pitch.strip()), facts, Assessment, max_tokens=3000)
    a.score = max(0, min(100, a.score))
    return a
