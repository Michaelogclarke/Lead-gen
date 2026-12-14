"""Copy every row from the local SQLite database into another database (e.g. Neon Postgres)."""

from __future__ import annotations

from pathlib import Path

from sqlalchemy import func, select, text

from leadgen.db import TABLES, make_engine

BATCH = 500  # ~35 columns x 500 rows stays under SQLite's 32,766 bound-variable limit


def counts(eng) -> dict[str, int]:
    with eng.connect() as conn:
        return {t.__tablename__: conn.execute(select(func.count()).select_from(t.__table__)).scalar_one()
                for t in TABLES}


def copy(source: Path, target_url: str, replace: bool = False) -> dict[str, int]:
    if not source.exists():
        raise FileNotFoundError(f"No SQLite database at {source}")
    src = make_engine(f"sqlite:///{source}")
    dst = make_engine(target_url)
    if src.url == dst.url:
        raise ValueError("Source and target are the same database")

    existing = counts(dst)
    if any(existing.values()) and not replace:
        raise RuntimeError(f"Target already has data {existing}; rerun with --replace to overwrite it")

    with dst.begin() as out:
        if replace:
            for t in reversed(TABLES):  # children first, for the foreign keys
                out.execute(t.__table__.delete())
        with src.connect() as inp:
            for t in TABLES:
                result = inp.execute(t.__table__.select())
                while rows := result.mappings().fetchmany(BATCH):
                    # One multi-row INSERT per batch: a row-by-row insert costs a network
                    # round trip each, which is slow against a remote database like Neon.
                    out.execute(t.__table__.insert().values([dict(r) for r in rows]))
        if dst.dialect.name == "postgresql":
            # Rows kept their ids, so move each id sequence past the highest copied id.
            for t in TABLES:
                if "id" in t.__table__.c:
                    name = t.__tablename__
                    out.execute(text(
                        f"SELECT setval(pg_get_serial_sequence('{name}', 'id'), "
                        f"COALESCE((SELECT MAX(id) FROM {name}), 1), "
                        f"(SELECT MAX(id) FROM {name}) IS NOT NULL)"
                    ))

    before, after = counts(src), counts(dst)
    if before != after:
        raise RuntimeError(f"Row counts differ after copy: sqlite={before} target={after}")
    return after
