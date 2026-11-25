"""Test setup: run the real app against an isolated copy of the project.

The project's src/, app/, configs/ and eval/ are copied to a temporary folder, src/search.py is swapped for a
fast stand-in (tests/fixtures/fake_search.py, no model download) and a deterministic synthetic catalog is
written to the copy's data/ folder. Your real data/, events and accounts are never touched, and no LLM is
called (API keys are removed from the environment for the test run).
"""
import os
import shutil
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
FIX = Path(__file__).resolve().parent / "fixtures"
ADMIN = ("admin_test", "Adm1n-Test-Passw0rd!")
ANALYST = ("analyst_test", "An4lyst-Test-Passw0rd")


@pytest.fixture(scope="session")
def project(tmp_path_factory):
    root = tmp_path_factory.mktemp("intentiq")
    for d in ("src", "app", "configs", "eval"):
        if (REPO / d).exists():
            shutil.copytree(REPO / d, root / d, ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copy(FIX / "fake_search.py", root / "src" / "search.py")
    (root / "data").mkdir()
    sys.path.insert(0, str(FIX))
    import make_catalog
    make_catalog.make(root / "data" / "catalog.parquet")
    for k in ("GROQ_API_KEY", "GEMINI_API_KEY", "IQ_ENV", "IQ_TRUST_PROXY"):
        os.environ.pop(k, None)
    os.environ["IQ_DATA_DIR"] = str(root / "data")
    os.environ["IQ_LOG_LEVEL"] = "WARNING"
    sys.path.insert(0, str(root / "src"))
    return root


@pytest.fixture(scope="session")
def app_module(project):
    import api  # noqa: F401  (builds the app, the searcher and the auth tables)
    import security
    security.create_user(*ADMIN, role="admin")
    security.create_user(*ANALYST, role="analyst")
    return api


@pytest.fixture(autouse=True)
def _clean_limits(app_module):
    """Rate-limit counters and cached flags are process-global; reset them around every test."""
    import security
    security._hits.clear()
    security._flags_cache.clear()
    with security.db() as con:
        con.execute("DELETE FROM feature_flags")
    yield
    security._hits.clear()
    security._flags_cache.clear()


@pytest.fixture
def client(app_module):
    from fastapi.testclient import TestClient
    with TestClient(app_module.app) as c:
        yield c


def sign_in(c, user, pw):
    r = c.post("/admin/api/login", json={"username": user, "password": pw})
    assert r.status_code == 200, r.text
    return r.json()["csrf"]


@pytest.fixture
def admin_client(app_module):
    from fastapi.testclient import TestClient
    with TestClient(app_module.app) as c:
        c.csrf = sign_in(c, *ADMIN)
        yield c


@pytest.fixture
def analyst_client(app_module):
    from fastapi.testclient import TestClient
    with TestClient(app_module.app) as c:
        c.csrf = sign_in(c, *ANALYST)
        yield c
