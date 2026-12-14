"""The nightly job: walk through trade x town searches, pull new registrations, process leads."""

from __future__ import annotations

import logging
import zlib
from itertools import product

from leadgen import pipeline
from leadgen.config import env, settings
from leadgen.db import kv_get, kv_set, now
from leadgen.sources import companies_house, cro, places

logger = logging.getLogger("leadgen")


def search_plan() -> list[tuple[str, str, str]]:
    cfg = settings()
    combos = []
    for country, towns in (cfg.get("towns") or {}).items():
        for town, trade in product(towns, cfg.get("trades") or []):
            combos.append((trade, town, country))
    # interleave so each run covers a mix of places rather than all of Dublin first
    combos.sort(key=lambda c: zlib.crc32(f"{c[1]}|{c[0]}".encode()))
    return combos


def run_places_batch(n: int | None = None) -> dict:
    cfg = settings().get("discovery", {})
    n = n or cfg.get("places_per_run", 20)
    plan = search_plan()
    if not plan or not env("GOOGLE_PLACES_KEY"):
        return {"skipped": "no GOOGLE_PLACES_KEY or empty trades/towns"}
    cursor = int(kv_get("places_cursor", "0"))
    totals = {"searches": 0, "found": 0, "new": 0, "no_website": 0}
    for i in range(n):
        trade, town, country = plan[(cursor + i) % len(plan)]
        try:
            st = places.run(trade, town, country, cfg.get("places_results_per_search", 20))
        except Exception as e:
            logger.warning("places %s/%s failed: %s", trade, town, e)
            continue
        totals["searches"] += 1
        for k in ("found", "new", "no_website"):
            totals[k] += st[k]
    kv_set("places_cursor", str((cursor + n) % len(plan)))
    return totals


def run_registers(days: int | None = None, country: str = "") -> dict:
    """country: "NI", "IE" or "" for both."""
    days = days or settings().get("discovery", {}).get("registers_days", 14)
    out = {}
    if country in ("", "NI"):
        if env("COMPANIES_HOUSE_KEY"):
            try:
                out["companies_house"] = companies_house.run(days)
            except Exception as e:
                out["companies_house"] = f"failed: {e}"
        else:
            out["companies_house"] = "skipped: no COMPANIES_HOUSE_KEY"
    if country in ("", "IE"):
        try:
            out["cro"] = cro.run(days)
        except Exception as e:
            out["cro"] = f"failed: {e}"
    return out


def find_online(days: int = 14, country: str = "", limit: int = 30) -> dict:
    """The Discover page's one-click run: fetch new registrations in customer-facing industries,
    then web-search them for an online presence and score/draft the ones that have one."""
    result = {"registers": run_registers(days, country)}
    ids = pipeline.pending_registrations(country, limit)
    for bid in ids:
        pipeline.process(bid)
    result["checked"] = len(ids)
    result["online"] = pipeline.count_online(ids)
    kv_set("last_find_online", f"{now():%d %b %H:%M}: checked {result['checked']}, "
                               f"{result['online']} online. Sources: {result['registers']}")
    logger.info("find online done: %s", result)
    return result


def nightly() -> dict:
    logger.info("nightly discovery starting")
    result = {
        "places": run_places_batch(),
        "registers": run_registers(),
        "processed": pipeline.process_pending(settings().get("discovery", {}).get("process_per_run", 60)),
    }
    kv_set("last_nightly", str(result))
    logger.info("nightly discovery done: %s", result)
    return result
