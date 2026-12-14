from datetime import timedelta
from types import SimpleNamespace

from fastapi.testclient import TestClient
from sqlmodel import select

from leadgen import pipeline
from leadgen.ai import draft as ai_draft
from leadgen.ai import presence
from leadgen.ai import score as ai_score
from leadgen.db import Business, Draft, now, session
from leadgen.enrich import find_site
from leadgen.enrich.dedupe import Candidate, upsert
from leadgen.industries import trade_for

NOTHING = presence.Presence(website=None, facebook_url=None, instagram_url=None, google_listing=False,
                            other_listings=[], phone=None, email=None, summary="Nothing found online yet.")
ON_FACEBOOK = presence.Presence(website=None, facebook_url="https://www.facebook.com/brightsmilesdental",
                                instagram_url=None, google_listing=True, other_listings=[],
                                phone="028 9012 3456", email=None,
                                summary="New Facebook page and a Google listing in Lisburn.")


def registration(name="Bright Smiles Dental Ltd"):
    with session() as s:
        b, _ = upsert(s, Candidate(name=name, source="companies_house", external_id=name,
                                   trade="dentist", town="Lisburn", country="NI", new_business=True))
        return b.id


def fake_ai(monkeypatch, found: presence.Presence):
    calls = {"presence": 0, "score": 0}

    def check(*a, **k):
        calls["presence"] += 1
        return found, "notes"

    def assess(facts):
        calls["score"] += 1
        assert "Online presence found by web search" in facts
        return ai_score.Assessment(score=80, offer="new_website", why="On Facebook, no site.",
                                   hooks=["New Facebook page"], business_type="dentist")
    monkeypatch.setattr(presence, "check", check)
    monkeypatch.setattr(ai_score, "assess", assess)
    monkeypatch.setattr(ai_draft, "write", lambda *a: ai_draft.OutreachDraft(
        email_subject="s", email_body="b", fb_message="f"))
    monkeypatch.setattr(find_site, "find", lambda *a: {})
    return calls


def test_industry_codes():
    assert trade_for(["9602.0"]) == "hair & beauty"        # CRO NACE format
    assert trade_for(["96020"]) == "hair & beauty"         # Companies House SIC format
    assert trade_for(["43220"]) == "plumber / heating"     # longest prefix wins over "41"-style
    assert trade_for(["56101"]) == "cafe / restaurant / takeaway"
    assert trade_for(["64209", "70100"]) is None           # holding company, head office
    assert trade_for(["62012", "47910"]) == "retail shop"  # any matching code counts
    assert trade_for([None, ""]) is None


def test_no_presence_parks_the_lead(monkeypatch):
    calls = fake_ai(monkeypatch, NOTHING)
    bid = registration()
    pipeline.process(bid)
    with session() as s:
        b = s.get(Business, bid)
        assert b.has_presence is False and b.score is None and b.status == "new"
    assert calls == {"presence": 1, "score": 0}

    # Not picked up again until the re-check is due...
    assert pipeline.process_pending(10) == 0
    # ...then it is.
    with session() as s:
        b = s.get(Business, bid)
        b.presence_checked_at = now() - timedelta(days=31)
        s.add(b)
        s.commit()
    assert pipeline.process_pending(10) == 1
    assert calls["presence"] == 2


def test_presence_found_gets_scored_and_drafted(monkeypatch):
    calls = fake_ai(monkeypatch, ON_FACEBOOK)
    bid = registration()
    pipeline.process(bid)
    with session() as s:
        b = s.get(Business, bid)
        assert b.has_presence is True
        assert b.facebook_url == ON_FACEBOOK.facebook_url
        assert b.phone == "+442890123456"
        assert b.website_status == "social_only"
        assert b.presence["channels"] == ["facebook", "google"]
        assert b.status == "drafted" and s.exec(select(Draft)).one()
    assert calls == {"presence": 1, "score": 1}


def test_handpicked_leads_skip_the_gate(monkeypatch):
    calls = fake_ai(monkeypatch, NOTHING)
    monkeypatch.setattr(ai_score, "assess", lambda f: ai_score.Assessment(
        score=70, offer="new_website", why="x", hooks=[], business_type="cafe"))
    with session() as s:
        b, _ = upsert(s, Candidate(name="Cafe Nua", source="cro", external_id="1"))
        upsert(s, Candidate(name="Cafe Nua", source="facebook", external_id="post-1"))
    pipeline.process(b.id)
    assert calls["presence"] == 0
    with session() as s:
        assert s.get(Business, b.id).score == 70


def test_search_resumes_paused_turn(monkeypatch):
    responses = [
        SimpleNamespace(stop_reason="pause_turn", content=["partial"], container=SimpleNamespace(id="c1")),
        SimpleNamespace(stop_reason="end_turn", container=None,
                        content=[SimpleNamespace(type="text", text="Facebook: facebook.com/x")]),
    ]
    sent = []

    class FakeMessages:
        def create(self, **kw):
            sent.append(kw)
            return responses[len(sent) - 1]

    monkeypatch.setattr(presence, "_client", lambda: SimpleNamespace(messages=FakeMessages()))
    assert presence.search_report("Business: X", "IE") == "Facebook: facebook.com/x"
    assert sent[1]["container"] == "c1"
    assert sent[1]["messages"][-1] == {"role": "assistant", "content": ["partial"]}
    tool = sent[0]["tools"][0]
    assert tool["type"] == "web_search_20260318" and tool["max_uses"] == 3
    assert tool["user_location"]["country"] == "IE"


def test_find_online(monkeypatch):
    calls = fake_ai(monkeypatch, ON_FACEBOOK)
    from leadgen import discovery
    monkeypatch.setattr(discovery, "run_registers", lambda days, country: {"cro": {"found": 0}})
    ni = registration("Bright Smiles Dental Ltd")
    with session() as s:  # an IE registration and a hand-picked lead are left alone with country=NI
        upsert(s, Candidate(name="Dublin Bakes Ltd", source="cro", external_id="9", country="IE"))
        upsert(s, Candidate(name="Cafe Nua", source="facebook", external_id="p", country="NI"))
    res = discovery.find_online(14, "NI", 10)
    assert res["checked"] == 1 and res["online"] == 1
    assert calls["presence"] == 1
    with session() as s:
        assert s.get(Business, ni).has_presence is True
    assert discovery.find_online(14, "NI", 10)["checked"] == 0  # checked recently, so skipped


def test_find_online_button(monkeypatch):
    monkeypatch.delenv("COMPANIES_HOUSE_KEY", raising=False)
    from urllib.parse import unquote
    from leadgen.web.app import app
    c = TestClient(app)
    page = c.get("/discover").text
    assert "Find new businesses that are online" in page and "Northern Ireland is off" in page
    r = c.post("/discover/online", data={"country": "NI"}, follow_redirects=False)
    assert "COMPANIES_HOUSE_KEY" in unquote(r.headers["location"])


def test_dashboard_hides_parked(monkeypatch):
    fake_ai(monkeypatch, NOTHING)
    bid = registration("Quiet Co Ltd")
    pipeline.process(bid)
    from leadgen.web.app import app
    c = TestClient(app)
    assert "Quiet Co" not in c.get("/").text
    parked = c.get("/?presence=parked").text
    assert "Quiet Co" in parked and "not online yet (1)" in parked
    assert "Nothing online yet." in c.get(f"/lead/{bid}").text
