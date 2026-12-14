"""Website audit: cheap heuristics that make good, concrete outreach hooks."""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from datetime import date

import httpx
from selectolax.lexbor import LexborHTMLParser as HTMLParser

from leadgen import geo
from leadgen.config import env
from leadgen.enrich.http import client

FREE_SUBDOMAINS = {
    "wixsite.com": "Wix (free plan)",
    "weebly.com": "Weebly (free plan)",
    "jimdosite.com": "Jimdo (free plan)",
    "wordpress.com": "WordPress.com (free plan)",
    "godaddysites.com": "GoDaddy builder",
    "business.site": "Google Business site (discontinued)",
    "sites.google.com": "Google Sites",
    "square.site": "Square Online (free plan)",
    "webnode.page": "Webnode (free plan)",
    "carrd.co": "Carrd",
}

BUILDER_MARKERS = [
    ("Wix", re.compile(r"static\.wixstatic\.com|wix\.com website builder", re.I)),
    ("Squarespace", re.compile(r"squarespace", re.I)),
    ("WordPress", re.compile(r"wp-content|wp-includes", re.I)),
    ("Shopify", re.compile(r"cdn\.shopify\.com", re.I)),
    ("GoDaddy", re.compile(r"img1\.wsimg\.com|godaddy", re.I)),
    ("Weebly", re.compile(r"weebly", re.I)),
    ("Jimdo", re.compile(r"jimdo", re.I)),
    ("Webflow", re.compile(r"webflow", re.I)),
]

BOOKING_MARKERS = re.compile(
    r"booksy|fresha|calendly|setmore|timely|simplybook|acuityscheduling|square\.site/book|"
    r"treatwell|phorest|vagaro|opentable|resdiary|book\s*(now|online|an appointment)",
    re.I,
)

COPYRIGHT = re.compile(r"(?:©|&copy;|copyright)\s*(?:\d{4}\s*[-–]\s*)?(\d{4})", re.I)


@dataclass
class AuditResult:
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
    issues: list[str] = field(default_factory=list)
    error: str | None = None
    html: str = ""


def analyse(url: str, final_url: str, html: str, load_ms: int | None,
            today: date | None = None) -> AuditResult:
    """Pure function over fetched HTML, so it can be tested with fixtures."""
    today = today or date.today()
    r = AuditResult(url=url, final_url=final_url, reachable=True, load_ms=load_ms, html=html)
    tree = HTMLParser(html)
    issues: list[str] = []
    score = 100

    r.https = final_url.lower().startswith("https://")
    if not r.https:
        issues.append("No HTTPS: browsers show 'Not secure'")
        score -= 20

    viewport = tree.css_first('meta[name="viewport"]')
    r.mobile_viewport = bool(viewport and "width=device-width" in (viewport.attributes.get("content") or ""))
    if not r.mobile_viewport:
        issues.append("Not mobile-friendly (no responsive viewport)")
        score -= 25

    host = geo.domain(final_url) or ""
    for sub, label in FREE_SUBDOMAINS.items():
        if host == sub or host.endswith("." + sub) or (sub == "sites.google.com" and host == sub):
            r.builder = label
            issues.append(f"Uses a free builder address ({label}), not their own domain")
            score -= 25
            break
    if not r.builder:
        for name, pat in BUILDER_MARKERS:
            if pat.search(html):
                r.builder = name
                break

    years = [int(y) for y in COPYRIGHT.findall(html) if 1995 <= int(y) <= today.year]
    if years:
        r.copyright_year = max(years)
        if r.copyright_year <= today.year - 3:
            issues.append(f"Looks unmaintained (copyright {r.copyright_year})")
            score -= 10

    title = tree.css_first("title")
    if not title or not title.text(strip=True):
        issues.append("Missing page title (hurts Google ranking)")
        score -= 5
    if not tree.css_first('meta[name="description"]'):
        issues.append("Missing meta description")
        score -= 5

    forms = tree.css("form")
    r.has_contact_form = any(f.css_first("textarea") or f.css_first('input[type="email"]') for f in forms)
    has_tel = bool(tree.css_first('a[href^="tel:"]'))
    if not r.has_contact_form and not has_tel:
        issues.append("No contact form or click-to-call button")
        score -= 10

    r.has_booking = bool(BOOKING_MARKERS.search(html))

    text = tree.body.text(separator=" ", strip=True) if tree.body else ""
    if len(text) < 300:
        issues.append("Very little content on the home page")
        score -= 10

    if load_ms and load_ms > 4000:
        issues.append(f"Slow to load ({load_ms / 1000:.1f}s)")
        score -= 10

    r.issues = issues
    r.score = max(0, min(100, score))
    return r


def pagespeed(url: str) -> int | None:
    key = env("PAGESPEED_KEY")
    if not key:
        return None
    try:
        with client(timeout=60) as c:
            resp = c.get(
                "https://www.googleapis.com/pagespeedonline/v5/runPagespeed",
                params={"url": url, "strategy": "mobile", "category": "performance", "key": key},
            )
            resp.raise_for_status()
            perf = resp.json()["lighthouseResult"]["categories"]["performance"]["score"]
            return round(perf * 100)
    except (httpx.HTTPError, KeyError, TypeError, ValueError):
        return None


def audit_site(url: str) -> AuditResult:
    if "://" not in url:
        url = "http://" + url
    start = time.monotonic()
    try:
        with client() as c:
            resp = c.get(url)
        load_ms = int((time.monotonic() - start) * 1000)
        if resp.status_code >= 400:
            return AuditResult(url=url, final_url=str(resp.url), error=f"HTTP {resp.status_code}",
                               issues=[f"Website returns an error (HTTP {resp.status_code})"])
        r = analyse(url, str(resp.url), resp.text, load_ms)
    except httpx.HTTPError as e:
        return AuditResult(url=url, error=type(e).__name__,
                           issues=["Website doesn't load (down, expired or broken)"])

    ps = pagespeed(r.final_url or url)
    if ps is not None:
        r.pagespeed_mobile = ps
        if ps < 50:
            r.issues.append(f"Poor Google mobile speed score ({ps}/100)")
            r.score = max(0, r.score - 10)
    return r


def website_status(r: AuditResult | None, website: str | None) -> str:
    if not website:
        return "none"
    if r is None or not r.reachable:
        return "poor"  # a dead site is a great lead
    return "poor" if r.score < 65 else "ok"
