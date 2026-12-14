"""Enrich -> score -> draft, for one lead or for everything pending."""

from __future__ import annotations

import json
import logging
import re
from datetime import timedelta

from sqlmodel import or_, select

from leadgen import geo
from leadgen.ai import draft as ai_draft
from leadgen.ai import presence
from leadgen.ai import score as ai_score
from leadgen.ai.llm import AIError
from leadgen.config import settings
from leadgen.db import (Audit, Business, Draft, LeadSource, latest_audit, log, now, session)
from leadgen.enrich import audit as site_audit
from leadgen.enrich import contacts, find_site
from leadgen.enrich.dedupe import Candidate, upsert

logger = logging.getLogger("leadgen")

QUALIFY_SCORE = 50
PHONE_IN_TEXT = re.compile(r"(?:\+353|\+44|0)[\d\s-]{8,13}\d")


def enrich(business_id: int) -> Business:
    with session() as s:
        b = s.get(Business, business_id)
        if not b.website:
            found = find_site.find(b.name, b.town, b.country)
            if found.get("website"):
                if geo.is_social_url(found["website"]):
                    b.facebook_url = b.facebook_url or found["website"]
                else:
                    b.website = found["website"]
            b.phone = b.phone or geo.normalise_phone(found.get("phone"))
            b.address = b.address or found.get("address")

        result = None
        if b.website:
            result = site_audit.audit_site(b.website)
            s.add(Audit(
                business_id=b.id, url=result.url, final_url=result.final_url,
                reachable=result.reachable, https=result.https,
                mobile_viewport=result.mobile_viewport, pagespeed_mobile=result.pagespeed_mobile,
                load_ms=result.load_ms, copyright_year=result.copyright_year,
                builder=result.builder, has_contact_form=result.has_contact_form,
                has_booking=result.has_booking, score=result.score,
                issues_json=json.dumps(result.issues), error=result.error,
            ))
            if result.html:
                found = contacts.extract(result.html)
                b.email = b.email or found.email
                b.phone = b.phone or geo.normalise_phone(found.phone)
                b.facebook_url = b.facebook_url or found.facebook_url
                b.instagram_url = b.instagram_url or found.instagram_url

        if b.website:
            b.website_status = site_audit.website_status(result, b.website)
        else:
            b.website_status = "social_only" if (b.facebook_url or b.instagram_url) else "none"
        if not b.country:
            b.country = geo.detect_country(address=b.address, postcode=b.postcode, phone=b.phone,
                                           county=b.county)
        b.enriched_at = b.updated_at = now()
        log(s, b.id, "enriched", f"website: {b.website_status}")
        s.add(b)
        s.commit()
        s.refresh(b)
        return b


def score_and_draft(business_id: int, draft: bool = True) -> Business:
    with session() as s:
        b = s.get(Business, business_id)
        audit = latest_audit(s, b.id)
        sources = sorted({x.source for x in s.exec(select(LeadSource).where(LeadSource.business_id == b.id))})
        facts = ai_score.lead_facts(b, audit, sources)

        a = ai_score.assess(facts)
        b.score, b.offer, b.score_reason = a.score, a.offer, a.why
        b.hooks_json = json.dumps(a.hooks)
        b.trade = b.trade or a.business_type
        b.scored_at = b.updated_at = now()
        if b.status == "new" and a.score >= QUALIFY_SCORE and a.offer != "not_a_fit":
            b.status = "qualified"
        log(s, b.id, "scored", f"{a.score} / {a.offer}: {a.why}")

        if draft and b.status == "qualified" and not b.do_not_contact:
            d = ai_draft.write(facts, a.offer, a.hooks)
            s.add(Draft(business_id=b.id, email_subject=d.email_subject,
                        email_body=d.email_body, fb_message=d.fb_message))
            b.status = "drafted"
            log(s, b.id, "drafted")
        s.add(b)
        s.commit()
        s.refresh(b)
        return b


def redraft(business_id: int) -> None:
    with session() as s:
        b = s.get(Business, business_id)
        audit = latest_audit(s, b.id)
        sources = sorted({x.source for x in s.exec(select(LeadSource).where(LeadSource.business_id == b.id))})
        facts = ai_score.lead_facts(b, audit, sources)
        d = ai_draft.write(facts, b.offer or "new_website", b.hooks)
        s.add(Draft(business_id=b.id, email_subject=d.email_subject,
                    email_body=d.email_body, fb_message=d.fb_message))
        if b.status in ("new", "qualified"):
            b.status = "drafted"
        log(s, b.id, "drafted", "redrafted")
        s.add(b)
        s.commit()


def process(business_id: int, use_ai: bool = True) -> None:
    """Full pipeline for one lead. Errors are logged on the lead, not raised.

    Leads that only came from a company register must show some online presence first;
    the rest are parked and re-checked later (see presence_due)."""
    if use_ai and needs_presence_gate(business_id):
        try:
            if not check_presence(business_id):
                return  # parked until the next re-check
        except AIError as e:
            _log_error(business_id, f"presence check: {e}")
            return
        except Exception as e:
            logger.exception("presence check failed for %s", business_id)
            _log_error(business_id, f"presence check: {e}")
            return
    try:
        enrich(business_id)
    except Exception as e:  # network weirdness shouldn't kill a batch
        logger.exception("enrich failed for %s", business_id)
        _log_error(business_id, f"enrich: {e}")
    if use_ai:
        try:
            score_and_draft(business_id)
        except AIError as e:
            _log_error(business_id, str(e))
        except Exception as e:
            logger.exception("scoring failed for %s", business_id)
            _log_error(business_id, f"score: {e}")


def _log_error(business_id: int, msg: str) -> None:
    with session() as s:
        log(s, business_id, "error", msg)
        s.commit()


SOURCE_PRIORITY = {"facebook": 0, "manual": 0, "csv": 1, "places": 2, "companies_house": 3, "cro": 3}
REGISTER_SOURCES = {"cro", "companies_house"}


def recheck_cutoff():
    return now() - timedelta(days=int(settings().get("presence_recheck_days", 30)))


def needs_presence_gate(business_id: int) -> bool:
    """True if the lead came only from a company register and hasn't passed a recent check.
    Leads you picked yourself (Facebook, manual, CSV, Maps) skip the gate."""
    with session() as s:
        b = s.get(Business, business_id)
        sources = set(s.exec(select(LeadSource.source).where(LeadSource.business_id == business_id)))
    if not sources or not sources <= REGISTER_SOURCES:
        return False
    recent = b.presence_checked_at and b.presence_checked_at >= recheck_cutoff()
    return not (b.has_presence and recent)


def check_presence(business_id: int) -> bool:
    """Web-search the business, store what was found, and return whether it has a presence."""
    with session() as s:
        b = s.get(Business, business_id)
        p, report = presence.check(b.name, b.trade, b.town, b.county, b.country, b.address)
        if p.website and not geo.is_social_url(p.website):
            b.website = b.website or p.website
        b.facebook_url = b.facebook_url or p.facebook_url
        b.instagram_url = b.instagram_url or p.instagram_url
        b.phone = b.phone or geo.normalise_phone(p.phone) or p.phone
        b.email = b.email or p.email
        b.has_presence = p.found
        b.presence_checked_at = b.updated_at = now()
        b.presence_json = json.dumps({
            "channels": p.channels, "summary": p.summary, "google_listing": p.google_listing,
            "other_listings": p.other_listings, "report": report[:4000],
        })
        log(s, b.id, "presence", (", ".join(p.channels) or "nothing found yet") + f": {p.summary}")
        s.add(b)
        s.commit()
        return p.found


def pending_registrations(country: str = "", limit: int = 30) -> list[int]:
    """Unscored company-register leads due a presence check, newest companies first."""
    with session() as s:
        q = (select(Business.id)
             .join(LeadSource, LeadSource.business_id == Business.id)
             .where(LeadSource.source.in_(REGISTER_SOURCES),
                    Business.scored_at.is_(None), Business.do_not_contact == False,  # noqa: E712
                    or_(Business.presence_checked_at.is_(None),
                        Business.presence_checked_at < recheck_cutoff()))
             .distinct())
        if country:
            q = q.where(Business.country == country)
        ids = list(s.exec(q).all())
        inc = dict(s.exec(select(Business.id, Business.incorporated_on).where(Business.id.in_(ids))).all())
    return sorted(ids, key=lambda i: (inc.get(i) or "", i), reverse=True)[:limit]


def count_online(ids: list[int]) -> int:
    if not ids:
        return 0
    with session() as s:
        return len(s.exec(select(Business.id).where(Business.id.in_(ids),
                                                    Business.has_presence == True)).all())  # noqa: E712


def process_pending(limit: int = 50, use_ai: bool = True) -> int:
    """Hand-picked leads first, then Maps leads without a site, then new registrations.
    Registrations with no presence are skipped until their re-check is due."""
    with session() as s:
        pending = s.exec(
            select(Business.id, Business.website, LeadSource.source)
            .join(LeadSource, LeadSource.business_id == Business.id)
            .where(Business.scored_at.is_(None), Business.do_not_contact == False,  # noqa: E712
                   or_(Business.has_presence.is_not(False),
                       Business.presence_checked_at.is_(None),
                       Business.presence_checked_at < recheck_cutoff()))
        ).all()
    best: dict[int, tuple] = {}
    for bid, website, source in pending:
        key = (SOURCE_PRIORITY.get(source, 4), website is not None, -bid)
        best[bid] = min(best.get(bid, key), key)
    ids = sorted(best, key=best.get)[:limit]
    for i in ids:
        process(i, use_ai)
    return len(ids)


def capture_facebook(author: str, post_text: str, group: str | None, profile_url: str | None,
                     post_url: str | None, use_ai: bool = True) -> int:
    """Turn a Facebook post saved from the extension into a lead. Returns the business id."""
    cand = Candidate(name=author or "Unknown", source="facebook", external_id=post_url or None,
                     source_url=post_url or profile_url,
                     payload={"group": group, "post": post_text[:4000], "profile": profile_url})
    if profile_url and "facebook.com" in profile_url:
        cand.facebook_url = profile_url
    if use_ai and post_text:
        try:
            x = ai_score.extract_post(author, post_text, group)
            cand.name = x.business_name or author or "Unknown"
            cand.contact_name = x.contact_name or (author if x.business_name else None)
            cand.trade, cand.town, cand.county = x.trade, x.town, x.county
            cand.phone, cand.email, cand.website = x.phone, x.email, x.website
            cand.notes = f"FB ({group or 'group'}): {x.signal}"
        except AIError as e:
            logger.warning("post extraction failed: %s", e)
    if not cand.phone and post_text:
        m = PHONE_IN_TEXT.search(post_text)
        cand.phone = m.group(0) if m else None
    if not cand.notes:
        cand.notes = f"FB ({group or 'group'}): {post_text[:300]}"
    with session() as s:
        b, _ = upsert(s, cand)
        return b.id
