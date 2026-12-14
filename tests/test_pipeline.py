"""End-to-end through the web app with Claude and the network mocked out."""

from fastapi.testclient import TestClient
from sqlmodel import select

from leadgen import pipeline
from leadgen.ai import draft as ai_draft
from leadgen.ai import score as ai_score
from leadgen.db import Business, Draft, session
from leadgen.enrich import find_site


def fake_extract(author, post_text, group):
    return ai_score.PostExtraction(
        is_business=True, business_name="Paws & Claws Grooming", contact_name=author,
        trade="dog groomer", town="Omagh", county="Tyrone", phone="07700 900123", email=None,
        website=None, signal="asking how to get more bookings",
    )


def fake_assess(facts):
    assert "Paws & Claws" in facts and "Website status: social_only" in facts
    return ai_score.Assessment(score=86, offer="new_website", why="No website, takes bookings.",
                               hooks=["Only on Facebook", "Takes bookings by phone"],
                               business_type="dog groomer")


def fake_write(facts, offer, hooks):
    return ai_draft.OutreachDraft(email_subject="A website for Paws & Claws",
                                  email_body="Hi Sarah ... reply 'no thanks' and I won't contact you again.",
                                  fb_message="Hi Sarah, saw your post...")


def test_capture_to_draft(monkeypatch):
    monkeypatch.setattr(ai_score, "extract_post", fake_extract)
    monkeypatch.setattr(ai_score, "assess", fake_assess)
    monkeypatch.setattr(ai_draft, "write", fake_write)
    monkeypatch.setattr(find_site, "find", lambda *a: {})

    from leadgen.web.app import app
    client = TestClient(app)
    resp = client.post("/api/capture", json={
        "author": "Sarah Byrne", "post_text": "Any tips on getting more bookings for my grooming business?",
        "group": "Omagh Small Businesses", "profile_url": "https://www.facebook.com/sarah.byrne",
        "post_url": "https://www.facebook.com/groups/123/posts/456/",
    })
    assert resp.json() == {"ok": True}

    with session() as s:
        b = s.exec(select(Business)).one()
        assert b.name == "Paws & Claws Grooming"
        assert b.contact_name == "Sarah Byrne"
        assert b.country == "NI"
        assert b.website_status == "social_only"
        assert b.score == 86 and b.status == "drafted"
        assert s.exec(select(Draft)).one().fb_message.startswith("Hi Sarah")

    page = client.get(f"/lead/{b.id}")
    assert page.status_code == 200 and "A website for Paws" in page.text
    assert "Paws &amp; Claws" in client.get("/").text

    client.post(f"/lead/{b.id}/contacted", data={"channel": "facebook", "days": "0"})
    assert "Paws &amp; Claws" in client.get("/followups").text


def test_low_score_not_drafted(monkeypatch):
    monkeypatch.setattr(ai_score, "assess", lambda f: ai_score.Assessment(
        score=15, offer="not_a_fit", why="chain", hooks=[], business_type="franchise"))
    monkeypatch.setattr(find_site, "find", lambda *a: {})
    with session() as s:
        b = Business(name="Big Chain Ltd")
        s.add(b)
        s.commit()
        s.refresh(b)
    pipeline.process(b.id)
    with session() as s:
        b = s.get(Business, b.id)
        assert b.score == 15 and b.status == "new"
        assert s.exec(select(Draft)).first() is None


def test_maps_search_off_without_key(monkeypatch):
    monkeypatch.delenv("GOOGLE_PLACES_KEY", raising=False)
    from leadgen.web.app import app
    client = TestClient(app)
    assert "Off: no" in client.get("/discover").text
    r = client.post("/discover/places", data={"trade": "plumber", "town": "Sligo"},
                    follow_redirects=False)
    from urllib.parse import unquote
    assert "Maps search is off" in unquote(r.headers["location"])


def test_pages_render_empty():
    from leadgen.web.app import app
    client = TestClient(app)
    for path in ("/", "/followups", "/new", "/discover"):
        assert client.get(path).status_code == 200, path
