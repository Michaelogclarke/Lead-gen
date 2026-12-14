"""For leads with no known website: check Google Places, then try likely domains."""

from __future__ import annotations

import re

import httpx
from rapidfuzz import fuzz

from leadgen import geo
from leadgen.enrich.http import client
from leadgen.sources import places


def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", geo.normalise_name(name))


def guess_domains(name: str, country: str | None) -> list[str]:
    slug = _slug(name)
    if len(slug) < 4:
        return []
    tlds = [".co.uk", ".com", ".uk"] if country == "NI" else [".ie", ".com"]
    return [slug + t for t in tlds]


def _page_mentions(html: str, name: str) -> bool:
    text = re.sub(r"<[^>]+>", " ", html[:200_000]).lower()
    return fuzz.partial_ratio(geo.normalise_name(name), text) >= 90


def find(name: str, town: str | None, country: str | None) -> dict:
    """Returns any of: website, phone, address, place (raw Places result)."""
    out: dict = {}
    p = places.lookup_website(name, town, country)
    if p and fuzz.token_sort_ratio(geo.normalise_name(name),
                                   geo.normalise_name((p.get("displayName") or {}).get("text", ""))) >= 80:
        out["place"] = p
        out["phone"] = p.get("internationalPhoneNumber")
        out["address"] = p.get("formattedAddress")
        if p.get("websiteUri"):
            out["website"] = p["websiteUri"]
            return out

    with client(timeout=8) as c:
        for d in guess_domains(name, country):
            try:
                resp = c.get("https://" + d)
            except httpx.HTTPError:
                continue
            if resp.status_code < 400 and _page_mentions(resp.text, name):
                out["website"] = str(resp.url)
                break
    return out
