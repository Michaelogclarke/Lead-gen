import json

import pytest

from leadgen import db, migrate
from leadgen.config import DATA_DIR
from leadgen.db import Business, Draft, KV, LeadSource, session
from leadgen.enrich.dedupe import Candidate, upsert


def test_postgres_url_for_neon():
    url, ssl = db.postgres_url(
        "postgresql://u:p@ep-cool-1.eu-west-2.aws.neon.tech/neondb?sslmode=require&channel_binding=require")
    assert url == "postgresql+pg8000://u:p@ep-cool-1.eu-west-2.aws.neon.tech/neondb"
    assert ssl is True


def test_postgres_url_local_no_ssl():
    url, ssl = db.postgres_url("postgres://u:p@localhost:5432/leads")
    assert url == "postgresql+pg8000://u:p@localhost:5432/leads"
    assert ssl is False
    assert db.postgres_url("postgresql://u:p@db.internal/x?sslmode=disable")[1] is False
    assert db.postgres_url("postgresql://u:p@db.example.com/x")[1] is True


def test_tests_use_sqlite():
    assert db.backend() == "sqlite"


def test_copy_keeps_rows_ids_and_links(tmp_path):
    with session() as s:
        b, _ = upsert(s, Candidate(name="Kelly Electrical", source="places", external_id="p9",
                                   phone="071 123 4567", town="Sligo"))
        s.add(Draft(business_id=b.id, email_subject="Hi", email_body="Body", fb_message="FB"))
        s.add(KV(key="places_cursor", value="7"))
        b.hooks_json = json.dumps(["No HTTPS"])
        s.add(b)
        s.commit()

    target = f"sqlite:///{tmp_path / 'copy.db'}"
    result = migrate.copy(DATA_DIR / "leads.db", target)
    assert result["business"] == 1 and result["leadsource"] == 1 and result["kv"] == 1

    from sqlmodel import Session, select
    with Session(db.make_engine(target)) as s:
        copied = s.exec(select(Business)).one()
        assert copied.id == b.id and copied.phone == "+353711234567"
        assert copied.hooks == ["No HTTPS"]
        assert copied.created_at.tzinfo is not None
        assert s.exec(select(LeadSource)).one().business_id == copied.id
        assert s.exec(select(Draft)).one().fb_message == "FB"

    # More rows than one batch, on the widest table.
    with session() as s:
        for i in range(1200):
            s.add(Business(name=f"Bulk {i}", town="Cork", notes="n" * 50))
        s.commit()
    assert migrate.copy(DATA_DIR / "leads.db", target, replace=True)["business"] == 1201

    with pytest.raises(RuntimeError, match="already has data"):
        migrate.copy(DATA_DIR / "leads.db", target)
