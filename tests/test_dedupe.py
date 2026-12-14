from leadgen.db import LeadSource, session
from leadgen.enrich.dedupe import Candidate, upsert
from sqlmodel import select


def test_same_phone_merges_across_sources():
    with session() as s:
        a, created_a = upsert(s, Candidate(name="Joe's Plumbing", source="facebook",
                                           phone="087 123 4567", town="Sligo"))
        b, created_b = upsert(s, Candidate(name="Joe Bloggs Plumbing & Heating", source="places",
                                           external_id="p1", phone="+353871234567",
                                           website="https://joesplumbing.ie"))
        assert created_a and not created_b
        assert a.id == b.id
        assert b.website == "https://joesplumbing.ie"
        assert b.country == "IE"
        assert len(s.exec(select(LeadSource)).all()) == 2


def test_external_id_is_idempotent():
    with session() as s:
        upsert(s, Candidate(name="Cafe Nua", source="places", external_id="x1"))
        _, created = upsert(s, Candidate(name="Cafe Nua", source="places", external_id="x1"))
        assert not created
        assert len(s.exec(select(LeadSource)).all()) == 1


def test_fuzzy_name_same_town():
    with session() as s:
        a, _ = upsert(s, Candidate(name="Bloom Florists Ltd", source="cro", town="Navan"))
        b, created = upsert(s, Candidate(name="Bloom Florists", source="manual", town="Navan"))
        assert not created and a.id == b.id
        c, created = upsert(s, Candidate(name="Bloom Florists", source="manual", town="Galway"))
        assert created and c.id != a.id


def test_social_website_moves_to_facebook_field():
    with session() as s:
        b, _ = upsert(s, Candidate(name="Glam Nails", source="places",
                                   website="https://www.facebook.com/glamnails"))
        assert b.website is None
        assert b.facebook_url == "https://www.facebook.com/glamnails"
