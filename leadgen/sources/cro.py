"""CRO open data (Ireland): newly registered companies from the bulk companies CSV."""

from __future__ import annotations

import csv
import io
import re
import time
import zipfile
from datetime import date, datetime, timedelta
from pathlib import Path

import httpx

from leadgen import geo
from leadgen.config import DATA_DIR, settings
from leadgen.db import session
from leadgen.enrich.dedupe import Candidate, upsert

MAX_AGE = 7 * 24 * 3600

# NACE codes that are almost never website customers: financial holding/funds (64-66),
# real estate (68), head offices (701), extraterritorial (99).
SKIP_NACE = ("64", "65", "66", "68", "701", "99")
SKIP_NAME = re.compile(r"\b(holdings?|investments?|capital|properties|property|credit|"
                       r"fund|finance|leasing|designated activity|spv|nominees?)\b", re.I)


def download(force: bool = False) -> Path:
    path = DATA_DIR / "cro" / "companies.csv.zip"
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and not force and time.time() - path.stat().st_mtime < MAX_AGE:
        return path
    tmp = path.with_suffix(".part")
    with httpx.stream("GET", settings()["cro_csv_url"], timeout=300, follow_redirects=True) as r:
        r.raise_for_status()
        with open(tmp, "wb") as f:
            for chunk in r.iter_bytes():
                f.write(chunk)
    tmp.replace(path)
    return path


def _col(headers: list[str], *keywords: str, avoid: tuple[str, ...] = (),
         exact: str | None = None) -> str | None:
    """Find a CSV column: exact name first, then by keyword in case CRO renames columns."""
    if exact and exact in headers:
        return exact
    avoid = avoid + ("code",)
    for h in headers:
        low = h.lower()
        if all(k in low for k in keywords) and not any(a in low for a in avoid):
            return h
    return None


def _date(v: str | None) -> date | None:
    v = (v or "").strip()[:19]
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S", "%d-%m-%Y"):
        try:
            return datetime.strptime(v[: len(datetime.now().strftime(fmt))], fmt).date()
        except ValueError:
            continue
    return None


def split_address(lines: list[str]) -> list[str]:
    """CRO address lines repeat themselves and pack several parts per line; flatten and dedupe."""
    out: list[str] = []
    for line in lines:
        for p in line.split(","):
            p = p.strip()
            if p and p.upper() != "IRELAND" and p.upper() not in (x.upper() for x in out):
                out.append(p)
    return out


def _county_of(part: str) -> str | None:
    p = re.sub(r"^(co\.?|county)\s+", "", part.strip().lower())
    p = re.sub(r"\s+\d+w?$", "", p)  # "dublin 8", "dublin 6w"
    return p.title() if p in geo.IE_COUNTIES else None


def county_and_town(parts: list[str]) -> tuple[str | None, str | None]:
    county = next((c for p in reversed(parts) if (c := _county_of(p))), None)
    town = None
    for p in reversed(parts):
        if re.match(r"^(co\.?|county)\s", p, re.I) or any(ch.isdigit() for ch in p[:3]):
            continue
        town = p.title()
        break
    return county, town


def rows(path: Path):
    with zipfile.ZipFile(path) as z:
        name = next(n for n in z.namelist() if n.lower().endswith(".csv"))
        with z.open(name) as raw:
            yield from csv.DictReader(io.TextIOWrapper(raw, encoding="utf-8-sig", errors="replace"))


def run(days: int = 14) -> dict:
    path = download()
    since = date.today() - timedelta(days=days)
    stats = {"found": 0, "new": 0}
    cols = None
    with session() as s:
        for row in rows(path):
            if cols is None:
                h = list(row.keys())
                cols = {
                    "num": _col(h, "num", exact="company_num") or _col(h, "number"),
                    "name": _col(h, "name", avoid=("prev", "old", "date"), exact="company_name"),
                    "reg": _col(h, "reg", "date", exact="company_reg_date") or _col(h, "registration"),
                    "status": _col(h, "status", avoid=("date",), exact="company_status"),
                    "type": _col(h, "type", avoid=("date",), exact="company_type"),
                    "eircode": _col(h, "eircode", exact="eircode"),
                    "addr": [c for c in h if "address" in c.lower() or "addr" in c.lower()],
                }
                if not (cols["num"] and cols["name"] and cols["reg"]):
                    raise RuntimeError(f"Unrecognised CRO CSV columns: {h}")
            reg = _date(row.get(cols["reg"]))
            if not reg or reg < since:
                continue
            status = (row.get(cols["status"]) or "").lower() if cols["status"] else ""
            if status and "normal" not in status and "active" not in status:
                continue
            ctype = (row.get(cols["type"]) or "").lower() if cols["type"] else ""
            if any(x in ctype for x in ("guarantee", "unlimited", "external", "society")):
                continue  # charities, clubs, foreign branches
            nace = (row.get("nace_v2_code") or "").replace(".", "").strip()
            if nace.startswith(SKIP_NACE) or SKIP_NAME.search(row[cols["name"]]):
                continue  # holding companies, funds, property SPVs
            parts = split_address([row.get(c) or "" for c in cols["addr"]])
            eircode = (row.get(cols["eircode"]) or "").strip() if cols["eircode"] else ""
            address = ", ".join(parts + ([eircode] if eircode else []))
            county, town = county_and_town(parts)
            num = row[cols["num"]].strip()
            b, created = upsert(s, Candidate(
                name=row[cols["name"]].strip().title(),
                source="cro",
                external_id=num,
                source_url=f"https://core.cro.ie/search?q={num}",
                town=town,
                county=county,
                address=address,
                postcode=eircode or None,
                country="IE",
                is_company=True,
                new_business=True,
                incorporated_on=reg.isoformat(),
            ))
            stats["found"] += 1
            stats["new"] += int(created)
    return stats
