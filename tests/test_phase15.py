"""Phase 1.5: product cut-outs, design-system page shells, AI-ops overview, heavy-laptop penalty."""
import re

import pytest

PAGES = ["/", "/search", "/assistant", "/compare", "/saved"]


@pytest.mark.parametrize("path", PAGES)
def test_pages_use_the_design_system(client, path):
    html = client.get(path).text
    assert '<script src="/static/js/theme.js"></script>' in html, "theme is set before first paint"
    assert "/static/css/app.css" in html
    assert "<style" not in html and 'style="' not in html, "no one-off page styles"


def test_console_pages_use_the_design_system(client):
    html = client.get("/admin/login").text
    assert "/static/js/theme.js" in html and "/static/css/admin.css" in html


def test_fonts_are_self_hosted(client):
    css = client.get("/static/css/app.css").text
    assert "fonts.googleapis.com" not in css
    assert client.get("/static/fonts/Geist-Variable.woff2").status_code == 200


def test_cutout_url_only_when_file_exists(app_module, tmp_path, monkeypatch):
    import discovery
    monkeypatch.setattr(discovery, "CUTOUT_DIR", tmp_path)
    assert discovery.cutout_url("B0H0000001") is None
    (tmp_path / "B0H0000001.webp").write_bytes(b"RIFF")
    assert discovery.cutout_url("B0H0000001") == "/media/cutouts/B0H0000001.webp"
    assert discovery.cutout_url("../etc/passwd") is None, "ids are validated before touching the disk"


def test_search_results_carry_cutout_field(client):
    d = client.post("/api/search", json={"query": "laptop for programming", "session_id": "t-cut"}).json()
    assert d["results"] and all("cutout" in p for p in d["results"])
    assert all("cutout" in c for c in client.get("/api/featured").json()["collections"])


def test_media_route_serves_only_from_cutout_dir(client):
    assert client.get("/media/cutouts/NOPE000000.webp").status_code == 404
    assert client.get("/media/cutouts/../../src/api.py").status_code == 404


def test_classic_page_redirects_home(client):
    r = client.get("/classic", follow_redirects=False)
    assert r.status_code in (302, 307) and r.headers["location"] == "/"


def test_overview_has_ai_ops_and_benchmark(admin_client):
    d = admin_client.get("/admin/api/overview").json()
    assert "ai_ops" in d and "benchmark" in d
    assert set(d["benchmark"]) == {"runs", "history"}


def test_heavy_laptops_are_penalised_when_portability_matters():
    import pandas as pd
    from rank import heavy_penalty
    r = pd.Series({"weight_lb": 5.1})
    mult, note = heavy_penalty(r, ["portability"], "laptops", "inferred")
    assert 0.65 < mult < 0.75 and "5.1" in note
    assert heavy_penalty(r, ["portability"], "laptops", "stated")[0] < mult, "stated portability penalises more"
    assert heavy_penalty(pd.Series({"weight_lb": 3.9}), ["portability"], "laptops") is None
    assert heavy_penalty(r, ["performance"], "laptops") is None
    assert heavy_penalty(pd.Series({"weight_lb": None}), ["portability"], "laptops") is None


def test_no_inline_null_guard_regression():
    """core.js must keep the guard that stops replaceChildren/append printing 'null'."""
    from pathlib import Path
    js = (Path(__file__).resolve().parent.parent / "app" / "static" / "js" / "core.js").read_text()
    assert re.search(r'for \(const name of \["replaceChildren", "append"\]\)', js)
