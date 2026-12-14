"""Local dashboard + the capture API used by the Chrome extension."""

from __future__ import annotations

import logging
import shutil
import tempfile
import threading
from contextlib import asynccontextmanager
from datetime import timedelta
from pathlib import Path

from fastapi import BackgroundTasks, FastAPI, File, Form, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel
from sqlmodel import col, func, or_, select

from leadgen import discovery, pipeline
from leadgen.config import env, settings
from leadgen.db import (STATUSES, WEBSITE_STATUSES, Activity, Business, LeadSource, kv_get,
                        latest_audit, latest_draft, log, now, session)
from leadgen.enrich.dedupe import Candidate, upsert
from leadgen.web import auth

logger = logging.getLogger("leadgen")
templates = Jinja2Templates(directory=str(Path(__file__).parent / "templates"))
OFFERS = ["new_website", "website_redesign", "booking_system", "crm", "custom_system", "not_a_fit"]


_nightly_lock = threading.Lock()


def _nightly_locked() -> None:
    """Runs discovery; the caller must already hold _nightly_lock."""
    try:
        discovery.nightly()
    except Exception:
        logger.exception("nightly run failed")
    finally:
        _nightly_lock.release()


def _scheduled_nightly() -> None:
    if _nightly_lock.acquire(blocking=False):  # skip if the trigger endpoint started one
        _nightly_locked()


@asynccontextmanager
async def lifespan(app: FastAPI):
    auth.check_config()
    scheduler = None
    sched = settings().get("schedule", {})
    if sched.get("enabled"):
        from apscheduler.schedulers.background import BackgroundScheduler
        scheduler = BackgroundScheduler()
        scheduler.add_job(_scheduled_nightly, "cron", hour=sched.get("hour", 2), minute=0,
                          id="nightly", max_instances=1, coalesce=True)
        scheduler.start()
        logger.info("nightly discovery scheduled for %02d:00", sched.get("hour", 2))
    yield
    if scheduler:
        scheduler.shutdown(wait=False)


app = FastAPI(title="Lead-gen", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=r"(chrome-extension|moz-extension)://.*",
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)
app.middleware("http")(auth.middleware)


def back(url: str) -> RedirectResponse:
    return RedirectResponse(url, status_code=303)


# --- Capture API (Chrome extension) ---------------------------------------------------------

class Capture(BaseModel):
    author: str = ""
    post_text: str = ""
    group: str | None = None
    profile_url: str | None = None
    post_url: str | None = None


def _capture_job(c: Capture) -> None:
    try:
        bid = pipeline.capture_facebook(c.author, c.post_text, c.group, c.profile_url, c.post_url)
    except Exception:
        logger.exception("capture failed; saving without AI extraction")
        bid = pipeline.capture_facebook(c.author, c.post_text, c.group, c.profile_url, c.post_url,
                                        use_ai=False)
    pipeline.process(bid)


@app.get("/api/ping")
def ping(request: Request):
    # key_ok: null = no key needed, true/false = whether the extension's key is right
    return {"ok": True, "key_ok": auth.key_ok(request)}


@app.post("/api/nightly")
def trigger_nightly():
    """Start the nightly run now (for an external scheduler when the server isn't always on)."""
    if not _nightly_lock.acquire(blocking=False):
        return {"ok": True, "started": False, "note": "already running"}
    threading.Thread(target=_nightly_locked, daemon=True).start()
    return {"ok": True, "started": True}


@app.post("/api/capture")
def capture(c: Capture, tasks: BackgroundTasks):
    if not (c.author or c.post_text):
        return {"ok": False, "error": "nothing captured"}
    tasks.add_task(_capture_job, c)
    return {"ok": True}


# --- Pages ------------------------------------------------------------------------------------

@app.get("/", response_class=HTMLResponse)
def leads(request: Request, status: str = "", country: str = "", website: str = "",
          offer: str = "", q: str = "", min_score: str = "", source: str = "",
          presence: str = ""):
    with session() as s:
        query = select(Business)
        # Registrations with nothing online yet are parked: hidden unless asked for.
        if presence == "parked":
            query = query.where(Business.has_presence == False)  # noqa: E712
        elif presence == "found":
            query = query.where(Business.has_presence == True)  # noqa: E712
        else:
            query = query.where(Business.has_presence.is_not(False))
        if status:
            query = query.where(Business.status == status)
        else:
            query = query.where(col(Business.status).not_in(["lost"]))
        if country:
            query = query.where(Business.country == country)
        if website:
            query = query.where(Business.website_status == website)
        if offer:
            query = query.where(Business.offer == offer)
        if min_score.isdigit():
            query = query.where(Business.score >= int(min_score))
        if q:
            like = f"%{q}%"
            query = query.where(or_(col(Business.name).ilike(like), col(Business.town).ilike(like),
                                    col(Business.trade).ilike(like)))
        if source:
            query = query.where(col(Business.id).in_(
                select(LeadSource.business_id).where(LeadSource.source == source)))
        query = query.order_by(col(Business.score).desc().nulls_last(), col(Business.id).desc()).limit(500)
        rows = s.exec(query).all()
        counts = dict(s.exec(select(Business.status, func.count()).group_by(Business.status)).all())
        due = s.exec(select(func.count()).select_from(Business).where(
            Business.status == "contacted", Business.follow_up_at <= now())).one()
        parked = s.exec(select(func.count()).select_from(Business).where(
            Business.has_presence == False)).one()  # noqa: E712
    return templates.TemplateResponse(request, "leads.html", {
        "rows": rows, "counts": counts, "due": due, "parked": parked, "statuses": STATUSES,
        "website_statuses": WEBSITE_STATUSES, "offers": OFFERS,
        "f": {"status": status, "country": country, "website": website, "offer": offer,
              "q": q, "min_score": min_score, "source": source, "presence": presence},
    })


@app.get("/lead/{bid}", response_class=HTMLResponse)
def lead(request: Request, bid: int):
    with session() as s:
        b = s.get(Business, bid)
        if not b:
            return back("/")
        ctx = {
            "b": b,
            "audit": latest_audit(s, bid),
            "draft": latest_draft(s, bid),
            "sources": s.exec(select(LeadSource).where(LeadSource.business_id == bid)).all(),
            "activity": s.exec(select(Activity).where(Activity.business_id == bid)
                               .order_by(col(Activity.id).desc()).limit(30)).all(),
            "statuses": STATUSES,
            "followup_days": settings().get("followup_days", 4),
        }
    return templates.TemplateResponse(request, "lead.html", ctx)


@app.post("/lead/{bid}/status")
def set_status(bid: int, status: str = Form(...)):
    with session() as s:
        b = s.get(Business, bid)
        b.status, b.updated_at = status, now()
        if status in ("replied", "won", "lost"):
            b.follow_up_at = None
        log(s, bid, "status", status)
        s.add(b)
        s.commit()
    return back(f"/lead/{bid}")


@app.post("/lead/{bid}/contacted")
def contacted(bid: int, channel: str = Form("email"), days: int = Form(4)):
    with session() as s:
        b = s.get(Business, bid)
        b.status = "contacted"
        b.follow_up_at = now() + timedelta(days=days)
        b.updated_at = now()
        log(s, bid, "contacted", f"via {channel}; follow up in {days} days")
        s.add(b)
        s.commit()
    return back(f"/lead/{bid}")


@app.post("/lead/{bid}/dnc")
def do_not_contact(bid: int):
    with session() as s:
        b = s.get(Business, bid)
        b.do_not_contact = not b.do_not_contact
        if b.do_not_contact:
            b.status, b.follow_up_at = "lost", None
        log(s, bid, "status", "do not contact" if b.do_not_contact else "contact allowed again")
        s.add(b)
        s.commit()
    return back(f"/lead/{bid}")


@app.post("/lead/{bid}/edit")
def edit(bid: int, name: str = Form(...), contact_name: str = Form(""), trade: str = Form(""),
         town: str = Form(""), country: str = Form(""), phone: str = Form(""), email: str = Form(""),
         website: str = Form(""), facebook_url: str = Form(""), notes: str = Form("")):
    with session() as s:
        b = s.get(Business, bid)
        b.name = name
        for field, val in (("contact_name", contact_name), ("trade", trade), ("town", town),
                           ("country", country), ("phone", phone), ("email", email),
                           ("website", website), ("facebook_url", facebook_url)):
            setattr(b, field, val.strip() or None)
        b.notes = notes
        b.updated_at = now()
        s.add(b)
        s.commit()
    return back(f"/lead/{bid}")


@app.post("/lead/{bid}/process")
def reprocess(bid: int, tasks: BackgroundTasks):
    tasks.add_task(pipeline.process, bid)
    return back(f"/lead/{bid}?working=1")


def _recheck_presence(bid: int) -> None:
    if pipeline.check_presence(bid):
        pipeline.enrich(bid)
        pipeline.score_and_draft(bid)


@app.post("/lead/{bid}/presence")
def recheck_presence(bid: int, tasks: BackgroundTasks):
    tasks.add_task(_safe, _recheck_presence, bid)
    return back(f"/lead/{bid}?working=1")


@app.post("/lead/{bid}/redraft")
def redraft(bid: int, tasks: BackgroundTasks):
    tasks.add_task(_safe, pipeline.redraft, bid)
    return back(f"/lead/{bid}?working=1")


def _safe(fn, *args):
    try:
        fn(*args)
    except Exception as e:
        logger.exception("background job failed")
        if args and isinstance(args[0], int):
            with session() as s:
                log(s, args[0], "error", str(e))
                s.commit()


@app.get("/followups", response_class=HTMLResponse)
def followups(request: Request):
    with session() as s:
        rows = s.exec(select(Business).where(Business.status == "contacted")
                      .order_by(col(Business.follow_up_at).asc().nulls_last())).all()
    return templates.TemplateResponse(request, "followups.html", {"rows": rows, "now": now()})


@app.get("/new", response_class=HTMLResponse)
def new_form(request: Request):
    return templates.TemplateResponse(request, "new.html", {})


@app.post("/new")
def new_lead(tasks: BackgroundTasks, name: str = Form(...), trade: str = Form(""),
             town: str = Form(""), phone: str = Form(""), email: str = Form(""),
             website: str = Form(""), facebook_url: str = Form(""), notes: str = Form("")):
    with session() as s:
        b, _ = upsert(s, Candidate(
            name=name, source="manual", trade=trade or None, town=town or None, phone=phone or None,
            email=email or None, website=website or None, facebook_url=facebook_url or None,
            notes=notes or None))
    tasks.add_task(pipeline.process, b.id)
    return back(f"/lead/{b.id}?working=1")


@app.get("/discover", response_class=HTMLResponse)
def discover_page(request: Request, msg: str = ""):
    cfg = settings()
    return templates.TemplateResponse(request, "discover.html", {
        "trades": cfg.get("trades", []), "towns": cfg.get("towns", {}), "msg": msg,
        "places_on": bool(env("GOOGLE_PLACES_KEY")),
        "last": kv_get("last_nightly", "never"),
        "last_online": kv_get("last_find_online", "never"),
        "ch_on": bool(env("COMPANIES_HOUSE_KEY")),
        "ai_on": bool(env("ANTHROPIC_API_KEY")),
        "running": _nightly_lock.locked(),
    })


@app.post("/discover/places")
def discover_places(tasks: BackgroundTasks, trade: str = Form(...), town: str = Form(...),
                    limit: int = Form(20)):
    from leadgen.sources import places
    if not env("GOOGLE_PLACES_KEY"):
        return back("/discover?msg=Maps search is off: no GOOGLE_PLACES_KEY set.")
    country = next((c for c, ts in settings()["towns"].items() if town in ts), "IE")

    def job():
        places.run(trade, town, country, limit)
        pipeline.process_pending(limit)
    tasks.add_task(_safe, job)
    return back(f"/discover?msg=Searching for {trade} in {town}. Leads will appear on the dashboard shortly.")


def _find_online_locked(days: int, country: str, limit: int) -> None:
    try:
        discovery.find_online(days, country, limit)
    except Exception:
        logger.exception("find online failed")
    finally:
        _nightly_lock.release()


@app.post("/discover/online")
def discover_online(days: int = Form(14), country: str = Form(""), limit: int = Form(30)):
    country = country if country in ("NI", "IE") else ""
    if country == "NI" and not env("COMPANIES_HOUSE_KEY"):
        return back("/discover?msg=Northern Ireland needs COMPANIES_HOUSE_KEY (free). See the note on this page.")
    if not _nightly_lock.acquire(blocking=False):
        return back("/discover?msg=A discovery run is already going. Try again when it finishes.")
    threading.Thread(target=_find_online_locked, args=(days, country, limit), daemon=True).start()
    where = {"NI": "Northern Ireland", "IE": "Ireland"}.get(country, "Ireland and Northern Ireland")
    return back(f"/discover?msg=Finding new {where} businesses that are online. Checking up to {limit}; "
                f"leads with a presence appear on the dashboard as they're done.")


@app.post("/discover/registers")
def discover_registers(tasks: BackgroundTasks, days: int = Form(14)):
    tasks.add_task(_safe, discovery.run_registers, days)
    return back("/discover?msg=Fetching new company registrations. The CRO file is large, so the first run takes a few minutes.")


@app.post("/discover/process")
def discover_process(tasks: BackgroundTasks, limit: int = Form(30)):
    tasks.add_task(_safe, pipeline.process_pending, limit)
    return back(f"/discover?msg=Processing up to {limit} unscored leads.")


@app.post("/discover/import")
def discover_import(tasks: BackgroundTasks, file: UploadFile = File(...)):
    from leadgen.sources import csv_import
    tmp = Path(tempfile.mkstemp(suffix=".csv")[1])
    with open(tmp, "wb") as out:
        shutil.copyfileobj(file.file, out)
    try:
        stats = csv_import.run(tmp)
    except ValueError as e:
        return back(f"/discover?msg={e}")
    finally:
        tmp.unlink(missing_ok=True)
    return back(f"/discover?msg=Imported {stats['found']} rows ({stats['new']} new). Use 'Process' to score them.")
