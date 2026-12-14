"""Google Places API (New) Text Search. A missing websiteUri is the main 'no website' signal.

Asking for websiteUri and phone numbers puts requests in a higher pricing tier. Google's
free monthly credit still covers a few thousand searches; keep `places_per_run` modest.
"""

from __future__ import annotations

import httpx

from leadgen.config import env
from leadgen.db import session
from leadgen.enrich.dedupe import Candidate, upsert

URL = "https://places.googleapis.com/v1/places:searchText"
FIELDS = ",".join([
    "places.id", "places.displayName", "places.formattedAddress", "places.addressComponents",
    "places.nationalPhoneNumber", "places.internationalPhoneNumber", "places.websiteUri",
    "places.googleMapsUri", "places.businessStatus", "places.primaryTypeDisplayName",
    "places.userRatingCount", "places.rating", "nextPageToken",
])


class PlacesNotConfigured(RuntimeError):
    pass


def search(query: str, region: str, limit: int = 20) -> list[dict]:
    key = env("GOOGLE_PLACES_KEY")
    if not key:
        raise PlacesNotConfigured("Set GOOGLE_PLACES_KEY in .env")
    headers = {"X-Goog-Api-Key": key, "X-Goog-FieldMask": FIELDS}
    results: list[dict] = []
    token = None
    with httpx.Client(timeout=30) as c:
        while len(results) < limit:
            body = {"textQuery": query, "regionCode": region, "pageSize": min(20, limit - len(results))}
            if token:
                body["pageToken"] = token
            resp = c.post(URL, json=body, headers=headers)
            resp.raise_for_status()
            data = resp.json()
            results.extend(data.get("places", []))
            token = data.get("nextPageToken")
            if not token:
                break
    return results[:limit]


def _component(place: dict, kind: str) -> str | None:
    for comp in place.get("addressComponents", []):
        if kind in comp.get("types", []):
            return comp.get("longText")
    return None


def to_candidate(p: dict, trade: str | None, town: str | None) -> Candidate:
    county = _component(p, "administrative_area_level_1") or _component(p, "administrative_area_level_2")
    return Candidate(
        name=(p.get("displayName") or {}).get("text", "Unknown"),
        source="places",
        external_id=p.get("id"),
        source_url=p.get("googleMapsUri"),
        payload={k: p.get(k) for k in ("rating", "userRatingCount", "businessStatus", "primaryTypeDisplayName")},
        trade=trade or (p.get("primaryTypeDisplayName") or {}).get("text"),
        town=_component(p, "postal_town") or _component(p, "locality") or town,
        county=county,
        address=p.get("formattedAddress"),
        postcode=_component(p, "postal_code"),
        phone=p.get("internationalPhoneNumber") or p.get("nationalPhoneNumber"),
        website=p.get("websiteUri"),
    )


def run(trade: str, town: str, country: str, limit: int = 20) -> dict:
    region = "GB" if country == "NI" else "IE"
    suffix = "Northern Ireland" if country == "NI" else "Ireland"
    places = search(f"{trade} in {town}, {suffix}", region, limit)
    stats = {"found": 0, "new": 0, "no_website": 0}
    with session() as s:
        for p in places:
            if p.get("businessStatus") not in (None, "OPERATIONAL"):
                continue
            cand = to_candidate(p, trade, town)
            cand.country = country
            b, created = upsert(s, cand)
            stats["found"] += 1
            stats["new"] += int(created)
            stats["no_website"] += int(not p.get("websiteUri"))
    return stats


def lookup_website(name: str, town: str | None, country: str | None) -> dict | None:
    """Find a single business's listing (used by the site finder for FB captures)."""
    if not env("GOOGLE_PLACES_KEY"):
        return None
    region = "GB" if country == "NI" else "IE"
    try:
        hits = search(f"{name} {town or ''}".strip(), region, limit=1)
    except httpx.HTTPError:
        return None
    return hits[0] if hits else None
