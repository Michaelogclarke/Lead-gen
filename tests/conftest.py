import os
import tempfile

# Point the app at a throwaway database before anything imports leadgen.
os.environ["LEADGEN_DATA_DIR"] = tempfile.mkdtemp(prefix="leadgen-test-")
# Empty values win over .env, so tests never touch a real Neon database.
for key in ("DATABASE_URL", "GOOGLE_PLACES_KEY", "COMPANIES_HOUSE_KEY", "PAGESPEED_KEY"):
    os.environ[key] = ""

import pytest  # noqa: E402
from sqlmodel import SQLModel  # noqa: E402

from leadgen import db  # noqa: E402


@pytest.fixture(autouse=True)
def fresh_db():
    eng = db.engine()
    SQLModel.metadata.drop_all(eng)
    SQLModel.metadata.create_all(eng)
    yield
