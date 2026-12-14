"""Ireland / Northern Ireland helpers: territory detection, phone and name normalisation."""

from __future__ import annotations

import re
from urllib.parse import urlparse

NI_COUNTIES = {"antrim", "armagh", "down", "fermanagh", "londonderry", "derry", "tyrone"}
IE_COUNTIES = {
    "carlow", "cavan", "clare", "cork", "donegal", "dublin", "galway", "kerry", "kildare",
    "kilkenny", "laois", "leitrim", "limerick", "longford", "louth", "mayo", "meath",
    "monaghan", "offaly", "roscommon", "sligo", "tipperary", "waterford", "westmeath",
    "wexford", "wicklow",
}

BT_POSTCODE = re.compile(r"\bBT\d{1,2}\s?\d[A-Z]{2}\b", re.I)
EIRCODE = re.compile(r"\b(?:[AC-FHKNPRTV-Y]\d{2}|D6W)\s?[0-9AC-FHKNPRTV-Y]{4}\b", re.I)

COMPANY_MARKERS = re.compile(
    r"\b(ltd|limited|teoranta|teo|cuideachta|dac|plc|clg|llp|uc|cpt)\.?\b", re.I
)

SOCIAL_HOSTS = (
    "facebook.com", "fb.com", "fb.me", "instagram.com", "linktr.ee", "tiktok.com",
    "x.com", "twitter.com", "linkedin.com", "youtube.com", "wa.me", "whatsapp.com",
)


def find_postcode(text: str | None) -> str | None:
    if not text:
        return None
    m = BT_POSTCODE.search(text) or EIRCODE.search(text)
    return m.group(0).upper() if m else None


def detect_country(*, address: str | None = None, postcode: str | None = None,
                   phone: str | None = None, county: str | None = None,
                   town: str | None = None, towns: dict | None = None) -> str | None:
    """Return "NI", "IE" or None. Checks the strongest signals first."""
    text = " ".join(x for x in (address, postcode) if x)
    if BT_POSTCODE.search(text):
        return "NI"
    if EIRCODE.search(text):
        return "IE"
    if county:
        c = county.lower().replace("co.", "").replace("county", "").strip()
        if c in NI_COUNTIES:
            return "NI"
        if c in IE_COUNTIES:
            return "IE"
    digits = normalise_phone(phone) if phone else None
    if digits:
        if digits.startswith("+4428"):
            return "NI"
        if digits.startswith("+353"):
            return "IE"
    if town and towns:
        for country, names in towns.items():
            if town.lower() in {n.lower() for n in names}:
                return country
    lowered = text.lower()
    if any(re.search(rf"\b(co\.?|county)\s+{c}\b", lowered) for c in NI_COUNTIES):
        return "NI"
    if any(re.search(rf"\b(co\.?|county)\s+{c}\b", lowered) for c in IE_COUNTIES):
        return "IE"
    return None


def normalise_phone(phone: str | None) -> str | None:
    """Best-effort E.164. 028/07 numbers become +44, other 0-prefixed numbers become +353."""
    if not phone:
        return None
    raw = re.sub(r"[^\d+]", "", phone)
    if raw.startswith("00"):
        raw = "+" + raw[2:]
    if raw.startswith("+"):
        return raw if len(raw) >= 10 else None
    if raw.startswith("028") or (raw.startswith("07") and len(raw) == 11):
        return "+44" + raw[1:]
    if raw.startswith("0") and len(raw) >= 9:
        return "+353" + raw[1:]
    return None


def is_company_name(name: str | None) -> bool | None:
    if not name:
        return None
    return True if COMPANY_MARKERS.search(name) else None


def normalise_name(name: str) -> str:
    n = name.lower()
    n = COMPANY_MARKERS.sub(" ", n)
    n = re.sub(r"&", " and ", n)
    n = re.sub(r"[^a-z0-9 ]+", " ", n)
    return re.sub(r"\s+", " ", n).strip()


def domain(url: str | None) -> str | None:
    if not url:
        return None
    if "://" not in url:
        url = "http://" + url
    host = (urlparse(url).hostname or "").lower()
    return host[4:] if host.startswith("www.") else host or None


def is_social_url(url: str | None) -> bool:
    d = domain(url)
    return bool(d) and any(d == h or d.endswith("." + h) for h in SOCIAL_HOSTS)
