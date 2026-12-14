from sqlalchemy import create_engine, inspect, text
from sqlmodel import Session, select

from leadgen import db


def test_old_database_gets_new_columns(tmp_path):
    """A database made before the presence fields existed is upgraded in place."""
    url = f"sqlite:///{tmp_path / 'old.db'}"
    old = create_engine(url)
    with old.begin() as conn:
        conn.execute(text(
            "CREATE TABLE business (id INTEGER PRIMARY KEY, name VARCHAR NOT NULL, "
            "website_status VARCHAR NOT NULL DEFAULT 'unknown', status VARCHAR NOT NULL DEFAULT 'new', "
            "hooks_json TEXT, notes TEXT, new_business BOOLEAN NOT NULL DEFAULT 0, "
            "do_not_contact BOOLEAN NOT NULL DEFAULT 0, lawful_basis VARCHAR NOT NULL DEFAULT '', "
            "created_at DATETIME NOT NULL DEFAULT '2026-01-01', updated_at DATETIME NOT NULL DEFAULT '2026-01-01')"))
        conn.execute(text("INSERT INTO business (id, name) VALUES (1, 'Old Lead Ltd')"))
    old.dispose()

    eng = db.make_engine(url)
    cols = {c["name"] for c in inspect(eng).get_columns("business")}
    assert {"has_presence", "presence_checked_at", "presence_json", "email", "score"} <= cols

    with Session(eng) as s:
        b = s.exec(select(db.Business)).one()
        assert b.name == "Old Lead Ltd" and b.has_presence is None and b.presence == {}

    assert db.add_missing_columns(eng) == []  # running again changes nothing
