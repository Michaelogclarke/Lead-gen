"""Pull email, phone and social links out of a site's HTML."""

from __future__ import annotations

import re
from dataclasses import dataclass

from selectolax.lexbor import LexborHTMLParser as HTMLParser

EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
JUNK_EMAIL = re.compile(
    r"(sentry|wixpress|example\.|domain\.com|email\.com|yourname|\.png|\.jpg|\.webp|godaddy)", re.I
)


@dataclass
class Contacts:
    email: str | None = None
    phone: str | None = None
    facebook_url: str | None = None
    instagram_url: str | None = None


def extract(html: str) -> Contacts:
    out = Contacts()
    tree = HTMLParser(html)

    for a in tree.css("a[href]"):
        href = (a.attributes.get("href") or "").strip()
        low = href.lower()
        if low.startswith("mailto:") and not out.email:
            addr = href[7:].split("?")[0].strip()
            if EMAIL.fullmatch(addr) and not JUNK_EMAIL.search(addr):
                out.email = addr
        elif low.startswith("tel:") and not out.phone:
            out.phone = href[4:].strip()
        elif "facebook.com/" in low and not out.facebook_url and "sharer" not in low:
            out.facebook_url = href
        elif "instagram.com/" in low and not out.instagram_url:
            out.instagram_url = href

    if not out.email:
        for m in EMAIL.findall(tree.body.text(separator=" ") if tree.body else ""):
            if not JUNK_EMAIL.search(m):
                out.email = m
                break
    return out
