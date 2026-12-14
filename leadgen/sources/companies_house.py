"""Companies House (UK) advanced search: newly incorporated Northern Ireland companies."""

from __future__ import annotations

from datetime import date, timedelta

import httpx

from leadgen.config import env
from leadgen.db import session
from leadgen.enrich.dedupe import Candidate, upsert

URL = "https://api.company-information.service.gov.uk/advanced-search/companies"
PAGE = 1000

# SIC codes that are rarely website customers (holding companies, dormant, property SPVs).
SKIP_SIC = {"64209", "64205", "64999", "68100", "68209", "99999", "74990", "70100"}


class NotConfigured(RuntimeError):
    pass


def is_ni(item: dict) -> bool:
    pc = ((item.get("registered_office_address") or {}).get("postal_code") or "").upper()
    return item.get("company_number", "").startswith("NI") or pc.startswith("BT")


def fetch_new(days: int) -> list[dict]:
    key = env("COMPANIES_HOUSE_KEY")
    if not key:
        raise NotConfigured("Set COMPANIES_HOUSE_KEY in .env")
    params = {
        "incorporated_from": (date.today() - timedelta(days=days)).isoformat(),
        "incorporated_to": date.today().isoformat(),
        "company_status": "active",
        "company_type": "ltd,llp",
        "size": str(PAGE),
    }
    out: list[dict] = []
    start = 0
    with httpx.Client(auth=(key, ""), timeout=60) as c:
        while True:
            resp = c.get(URL, params={**params, "start_index": str(start)})
            if resp.status_code == 404:  # no (more) results
                break
            resp.raise_for_status()
            items = resp.json().get("items", [])
            out.extend(i for i in items if is_ni(i))
            if len(items) < PAGE or start > 50_000:
                break
            start += PAGE
    return out


def run(days: int = 14) -> dict:
    stats = {"found": 0, "new": 0}
    with session() as s:
        for item in fetch_new(days):
            if SKIP_SIC & set(item.get("sic_codes") or []):
                continue
            addr = item.get("registered_office_address") or {}
            address = ", ".join(x for x in (addr.get("address_line_1"), addr.get("address_line_2"),
                                             addr.get("locality"), addr.get("postal_code")) if x)
            num = item["company_number"]
            b, created = upsert(s, Candidate(
                name=item.get("company_name", num).title(),
                source="companies_house",
                external_id=num,
                source_url=f"https://find-and-update.company-information.service.gov.uk/company/{num}",
                payload={"sic_codes": item.get("sic_codes")},
                town=(addr.get("locality") or "").title() or None,
                address=address,
                postcode=addr.get("postal_code"),
                country="NI",
                is_company=True,
                new_business=True,
                incorporated_on=item.get("date_of_creation"),
                notes=f"SIC: {', '.join(item.get('sic_codes') or [])}" if item.get("sic_codes") else None,
            ))
            stats["found"] += 1
            stats["new"] += int(created)
    return stats
