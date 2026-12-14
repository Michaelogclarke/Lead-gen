"""Import leads from a CSV (lists you've copied from directories, events, your own notes...).

Recognised headers (case-insensitive, any subset): name, trade, town, county, address,
postcode, phone, email, website, facebook, instagram, notes.
"""

from __future__ import annotations

import csv
from pathlib import Path

from leadgen.db import session
from leadgen.enrich.dedupe import Candidate, upsert

ALIASES = {
    "name": ("name", "business", "business name", "company", "company name"),
    "trade": ("trade", "category", "type"),
    "town": ("town", "city", "locality"),
    "county": ("county",),
    "address": ("address",),
    "postcode": ("postcode", "eircode", "post code"),
    "phone": ("phone", "telephone", "tel", "mobile"),
    "email": ("email", "e-mail"),
    "website": ("website", "url", "site"),
    "facebook_url": ("facebook", "facebook url"),
    "instagram_url": ("instagram", "instagram url"),
    "notes": ("notes", "note", "comments"),
}


def run(path: str | Path, source: str = "csv") -> dict:
    stats = {"found": 0, "new": 0}
    with open(path, encoding="utf-8-sig", newline="") as f, session() as s:
        reader = csv.DictReader(f)
        lookup = {h.strip().lower(): h for h in reader.fieldnames or []}
        cols = {field: next((lookup[a] for a in names if a in lookup), None)
                for field, names in ALIASES.items()}
        if not cols["name"]:
            raise ValueError(f"CSV needs a 'name' column; found {reader.fieldnames}")
        for row in reader:
            vals = {k: (row.get(c) or "").strip() or None for k, c in cols.items() if c}
            if not vals.get("name"):
                continue
            _, created = upsert(s, Candidate(source=source, **vals))
            stats["found"] += 1
            stats["new"] += int(created)
    return stats
