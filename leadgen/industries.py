"""Which registered companies are worth importing, by industry code (NACE / UK SIC)."""

from __future__ import annotations

from collections.abc import Iterable

from leadgen.config import settings


def _table() -> list[tuple[str, str]]:
    table = settings().get("register_industries") or {}
    # Longest prefix first, so "4321" (electrician) beats "43" if both are listed.
    return sorted(((str(k), v) for k, v in table.items()), key=lambda kv: -len(kv[0]))


def trade_for(codes: Iterable[str | None]) -> str | None:
    """Return the trade label for the first code that matches the whitelist, else None.

    Accepts CRO NACE codes like '9602.0' and Companies House SIC codes like '96020'.
    """
    table = _table()
    for code in codes:
        digits = "".join(ch for ch in str(code or "") if ch.isdigit())
        if code and "." in str(code):  # '9602.0' -> '9602'
            digits = "".join(ch for ch in str(code).split(".")[0] if ch.isdigit())
        if not digits:
            continue
        for prefix, label in table:
            if digits.startswith(prefix):
                return label
    return None
