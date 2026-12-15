"""Home-Assistant-Add-on: Zusammenstellen, Vorbelegung, Ingress."""

import importlib.util
import json
import sqlite3
from pathlib import Path

from fastapi.testclient import TestClient

from seasonator import install
from seasonator.app import create_app, load_seed
from seasonator.config import Config

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("build_addon", ROOT / "scripts" / "build_addon.py")
build_addon = importlib.util.module_from_spec(spec)
spec.loader.exec_module(build_addon)


def test_build_sets_version_copies_sources_and_seed(tmp_path):
    seed = {"werte": [{"symbol": "SAP.DE", "name": "SAP", "currency": "EUR"}], "strategien": []}
    out = tmp_path / "addon"
    build_addon.build(out, "2026.12.15.1200", seed)
    assert 'version: "2026.12.15.1200"' in (out / "config.yaml").read_text("utf-8")
    assert (out / "VERSION").read_text("utf-8").strip() == "2026.12.15.1200"
    assert (out / "src" / "seasonator" / "app.py").is_file()
    assert not list(out.rglob("__pycache__"))
    assert json.loads((out / "vorbelegung.json").read_text("utf-8")) == seed
    # Dockerfile kopiert beide Dateien: sie müssen immer da sein
    assert "COPY VERSION vorbelegung.json" in (out / "Dockerfile").read_text("utf-8")
    assert "ports:" not in (out / "config.yaml").read_text("utf-8")  # nur über Ingress
    assert build_addon.installed_version(out) == "2026.12.15.1200"
    assert build_addon.same_content(out, out)


def test_make_seed_takes_all_strategies_and_links(tmp_path):
    db = tmp_path / "seasonator.db"
    with sqlite3.connect(db) as con:
        con.execute("CREATE TABLE seasonal_watch (symbol, name, currency)")
        con.execute("CREATE TABLE seasonal_strategy (name, query, tracked)")
        con.execute("INSERT INTO seasonal_watch VALUES ('SAP.DE', 'SAP', 'EUR')")
        con.execute("INSERT INTO seasonal_strategy VALUES ('Alt', 'w=X', 0)")
        con.execute("INSERT INTO seasonal_strategy VALUES ('Plan', 'w=Y', 0)")
    con.close()
    links = tmp_path / "links.txt"
    links.write_text("http://x/saison/strategie?w=SXR8&gespeichert=Plan\n", "utf-8")
    seed = build_addon.make_seed(db, links)
    assert [w["symbol"] for w in seed["werte"]] == ["SAP.DE"]
    assert {s["name"]: s["verfolgt"] for s in seed["strategien"]} == {"Alt": False, "Plan": True}
    assert build_addon.make_seed(None, None) == {"werte": [], "strategien": []}


def test_ingress_prefix_in_links_and_redirects(tmp_path):
    client = TestClient(create_app(Config(tmp_path), preload=False))
    headers = {"X-Ingress-Path": "/api/hassio_ingress/abc"}
    page = client.get("/saison/gespeichert", headers=headers)
    assert '<base href="/api/hassio_ingress/abc/">' in page.text
    assert '<base href="/">' in client.get("/saison/gespeichert").text


def test_seed_file_and_version_from_environment(tmp_path, monkeypatch):
    path = tmp_path / "vorbelegung.json"
    assert load_seed(path) is None
    path.write_text('{"werte": [], "strategien": []}', "utf-8")
    assert load_seed(path) == {"werte": [], "strategien": []}
    monkeypatch.setenv("SEASONATOR_VERSION", "2026.12.15.1200\n")
    assert install.read_version(tmp_path) == "2026.12.15.1200"
