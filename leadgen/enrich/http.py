from __future__ import annotations

import httpx

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0 Safari/537.36 LeadAudit/0.1"
)


def client(timeout: float = 15.0) -> httpx.Client:
    return httpx.Client(
        headers={"User-Agent": UA, "Accept-Language": "en-IE,en;q=0.9"},
        timeout=timeout,
        follow_redirects=True,
    )
