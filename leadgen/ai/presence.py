"""Does a newly registered company have any online presence yet? Claude searches the web.

Two calls: one with the web search tool that writes up what it found, then a structured-output
call that turns the write-up into fields. (Structured outputs can't be combined with the
citations web search returns, so they can't be one call.)
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from leadgen.ai.llm import AIError, _client, api_errors, ask, effort, model
from leadgen.config import settings

MAX_RESUMES = 3

SEARCH_SYSTEM = """You check whether a small business in Ireland or Northern Ireland has any
online presence. Search for it and report what you find: its own website (including a parked
or "coming soon" page), Facebook page, Instagram, Google Maps / Business listing, directory or
review-site listings (Golden Pages, Yell, Checkatrade, Tripadvisor, etc.), and any public phone
number or email.

Only report things that clearly belong to THIS business: same or very similar name, same area
or trade. Many new companies share a name with an unrelated business elsewhere; leave those out.
If you find nothing that matches, say so plainly. Be brief: a list of what you found, with URLs."""

EXTRACT_SYSTEM = """Turn a web-research write-up about one business into structured fields.
Use only what the write-up states. Use null or empty when something wasn't found, and never
invent URLs."""


class Presence(BaseModel):
    website: str | None = Field(description="The business's own site URL, including parked/coming-soon pages")
    facebook_url: str | None
    instagram_url: str | None
    google_listing: bool = Field(description="A Google Maps / Business profile was found")
    other_listings: list[str] = Field(description="Directory or review-site listings (URLs or site names)")
    phone: str | None
    email: str | None
    summary: str = Field(description="One sentence on what was found, or 'Nothing found online yet.'")

    @property
    def channels(self) -> list[str]:
        out = []
        if self.website:
            out.append("website")
        if self.facebook_url:
            out.append("facebook")
        if self.instagram_url:
            out.append("instagram")
        if self.google_listing:
            out.append("google")
        if self.other_listings:
            out.append("directories")
        return out

    @property
    def found(self) -> bool:
        return bool(self.channels)


def describe(name: str, trade: str | None, town: str | None, county: str | None,
             country: str | None, address: str | None) -> str:
    where = ", ".join(x for x in (town, county) if x) or (address or "unknown area")
    region = "Northern Ireland" if country == "NI" else "Ireland"
    return (f"Business: {name}\nTrade: {trade or 'unknown'}\nArea: {where}, {region}\n"
            f"Registered address: {address or 'unknown'}")


def search_report(company: str, country: str | None) -> str:
    """Claude + web search. Returns its plain-text findings."""
    tool = {
        "type": "web_search_20260318",
        "name": "web_search",
        "max_uses": int(settings().get("presence_max_searches", 3)),
        "user_location": {"type": "approximate", "country": "GB" if country == "NI" else "IE"},
    }
    messages = [{"role": "user", "content": company}]
    with api_errors():
        resp = _client().messages.create(
            model=model(), max_tokens=8000, system=SEARCH_SYSTEM, messages=messages,
            tools=[tool], output_config={"effort": effort()},
        )
        container = getattr(resp, "container", None)
        # The server-side search loop can pause; resume by sending the paused turn back as-is.
        for _ in range(MAX_RESUMES):
            if resp.stop_reason != "pause_turn":
                break
            messages.append({"role": "assistant", "content": resp.content})
            extra = {"container": container.id} if container else {}
            resp = _client().messages.create(
                model=model(), max_tokens=8000, system=SEARCH_SYSTEM, messages=messages,
                tools=[tool], output_config={"effort": effort()}, **extra,
            )
            container = getattr(resp, "container", None) or container
    if resp.stop_reason == "refusal":
        raise AIError("Claude declined the presence search")
    if resp.stop_reason == "pause_turn":
        raise AIError("Presence search didn't finish")
    text = "\n".join(b.text for b in resp.content if b.type == "text").strip()
    if not text:
        raise AIError(f"Presence search returned no findings (stop_reason={resp.stop_reason})")
    return text


def check(name: str, trade: str | None = None, town: str | None = None, county: str | None = None,
          country: str | None = None, address: str | None = None) -> tuple[Presence, str]:
    """Returns (structured findings, the raw write-up)."""
    company = describe(name, trade, town, county, country, address)
    report = search_report(company, country)
    found = ask(EXTRACT_SYSTEM, f"{company}\n\nWrite-up:\n{report}", Presence, max_tokens=2000)
    return found, report
