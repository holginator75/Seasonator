"""Merkliste der Saison (eigene Werte) und eigenständige Saison-Version."""

import dataclasses
import importlib.util
import json
import os
import subprocess
import sys
import zipfile
from pathlib import Path

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from seasonator import seasonal
from seasonator import seasonal_watchlist as wl
from seasonator.app import apply_seed, create_app
from seasonator.config import Config, load_config
from seasonator.db import create_db_engine, session_factory
from seasonator.providers import yahoo
from seasonator.storage.history_store import HistoryStore
from seasonator.web.season_watchlist import safe_next

ROOT = Path(__file__).resolve().parent.parent
UNKNOWN = "NIXDA"  # Ticker, den der Yahoo-Ersatz nicht kennt


def _fake_daily(symbol: str) -> pd.DataFrame:
    if symbol == UNKNOWN:
        raise ValueError(f"Yahoo: {symbol} nicht gefunden")
    days = pd.bdate_range("2012-01-02", "2024-06-28")
    close = [100.0 + (d.month == 11) * 5 for d in days]
    return pd.DataFrame({"date": days.date, "close": close, "adj_close": close})


def _fake_info(symbol: str) -> yahoo.Info:
    currency = "CHF" if symbol.endswith(".SW") else "EUR" if symbol.endswith(".DE") else "USD"
    return yahoo.Info(symbol, f"Name von {symbol}", currency, "Börse")


@pytest.fixture
def fake_yahoo(monkeypatch):
    monkeypatch.setattr("seasonator.providers.yahoo.fetch_daily", _fake_daily)
    monkeypatch.setattr("seasonator.providers.yahoo.fetch_info", _fake_info)
    monkeypatch.setattr(
        "seasonator.providers.fred.fetch_series",
        lambda sid: pd.DataFrame({"date": [pd.Timestamp("1999-01-04").date()], "value": [1.1]}),
    )


@pytest.fixture
def db(tmp_path):
    config = dataclasses.replace(load_config(), data_dir=tmp_path)
    return session_factory(create_db_engine(config)), HistoryStore(tmp_path / "history")


def test_normalize_ticker():
    assert wl.normalize(" sap.de ") == "SAP.DE"
    assert wl.normalize("^gdaxi") == "^GDAXI" and wl.normalize("gc=f") == "GC=F"
    for bad in ("", "SAP DE", "a/b", "https://x"):
        with pytest.raises(ValueError):
            wl.normalize(bad)


def test_add_and_remove_custom_watch(fake_yahoo, db):
    sessions, store = db
    with sessions.begin() as s:
        added = wl.add_watch(s, store, "sap.de", fetch_info=_fake_info)
    assert added.watch == seasonal.Watch("SAP.DE", "SAP.DE", "Name von SAP.DE", "EUR", custom=True)
    assert added.first_day.year == 2012 and added.strategy_ready
    with sessions() as s:
        watches = wl.all_watches(s)
    assert watches[: len(seasonal.WATCHLIST)] == seasonal.WATCHLIST and watches[-1].custom
    # Währung des eigenen Werts gilt auch in der Strategie (watch_for mit Merkliste)
    assert seasonal.watch_for("sap.de", watches).currency == "EUR"
    with sessions.begin() as s, pytest.raises(ValueError, match="schon in der Merkliste"):
        wl.add_watch(s, store, "SAP.DE", fetch_info=_fake_info)
    with sessions.begin() as s, pytest.raises(ValueError, match="schon in der Merkliste"):
        wl.add_watch(s, store, "sxr8", fetch_info=_fake_info)  # fester Wert
    with sessions.begin() as s, pytest.raises(ValueError, match="keine Kurshistorie"):
        wl.add_watch(s, store, UNKNOWN, fetch_info=_fake_info)
    with sessions.begin() as s:
        assert wl.remove_watch(s, "sap.de") and not wl.remove_watch(s, "SXR8")
    with sessions() as s:
        assert wl.all_watches(s) == seasonal.WATCHLIST


def test_export_and_import_custom(fake_yahoo, db):
    sessions, store = db
    with sessions.begin() as s:
        wl.add_watch(s, store, "NOVN.SW", name="Novartis", fetch_info=_fake_info)
    with sessions() as s:
        items = wl.export_custom(s)
    assert items == [{"symbol": "NOVN.SW", "name": "Novartis", "currency": "CHF"}]
    with sessions.begin() as s:
        assert wl.import_custom(s, items + [{"symbol": "SXR8"}, {"symbol": "msft"}]) == 1


def test_safe_next_stays_in_season():
    assert safe_next("saison?symbol=X") == "saison?symbol=X"
    for bad in (None, "", "heute", "//evil.example", "saison\\..", "https://x"):
        assert safe_next(bad) is None


def test_watchlist_pages(fake_yahoo, tmp_path):
    config = dataclasses.replace(load_config(), data_dir=tmp_path)
    client = TestClient(create_app(config))
    page = client.get("/saison/werte")
    assert page.status_code == 200 and "Wert hinzufügen" in page.text and "PPFB" in page.text
    added = client.post("/saison/werte", data={"ticker": "novn.sw", "name": ""})
    assert added.status_code == 200 and "NOVN.SW" in added.text and "steht jetzt" in added.text
    assert "nur Analyse" in added.text  # CHF lässt sich in der Strategie nicht umrechnen
    failed = client.post("/saison/werte", data={"ticker": UNKNOWN})
    assert failed.status_code == 200 and "keine Kurshistorie" in failed.text
    analyze = client.get("/saison?symbol=NOVN.SW&von=01.11.&bis=30.11.")
    assert '<option value="NOVN.SW" selected>' in analyze.text
    assert "Zur Merkliste hinzufügen" not in analyze.text
    every = client.get("/saison/alle?von=01.11.&bis=30.11.")
    assert "NOVN.SW" in every.text
    free = client.get("/saison?ticker=AAPL&von=01.11.&bis=30.11.")
    assert "Zur Merkliste hinzufügen" in free.text
    back = client.post(
        "/saison/werte", data={"ticker": "AAPL", "weiter": "saison?symbol=AAPL&von=01.11."}
    )
    assert back.status_code == 200 and str(back.url).endswith("saison?symbol=AAPL&von=01.11.")
    # Eigener USD-Wert in der Strategie (Umrechnung in EUR)
    strategy = client.get("/saison/strategie?w=AAPL&v=01.11.&b=30.11.&a=100&vergleich=SXR8")
    assert strategy.status_code == 200 and "Endwert" in strategy.text
    removed = client.post("/saison/werte/NOVN.SW/entfernen")
    assert "aus der Merkliste entfernt" in removed.text


def test_app_with_seed(fake_yahoo, tmp_path):
    seed = {
        "werte": [{"symbol": "SAP.DE", "name": "SAP", "currency": "EUR"}],
        "strategien": [{"name": "Winter", "query": "w=SXR8&v=01.11.&b=30.04.&a=100",
                        "verfolgt": True}],
    }  # fmt: skip
    client = TestClient(create_app(Config(tmp_path / "daten"), seed, preload=False))
    start = client.get("/")
    assert start.status_code == 200 and "Seasonator" in start.text
    assert "Neuer Trade" not in start.text and 'href="heute"' not in start.text
    assert "SAP" in client.get("/saison/werte").text
    assert "Winter" in client.get("/saison/gespeichert").text
    assert client.get("/saison/anstehend").status_code == 200
    assert client.get("/kennung").text == "seasonator"
    # Vorbelegung nur bei neuer Datenbank: zweiter Start legt nichts doppelt an
    sessions = session_factory(
        create_db_engine(dataclasses.replace(load_config(), data_dir=tmp_path / "daten"))
    )
    assert apply_seed(sessions, seed) == (0, 0)


def test_app_preloads_prices(fake_yahoo, tmp_path):
    app = create_app(Config(tmp_path), None, preload=True)
    with TestClient(app):
        app.state.preloader.join(timeout=30)
    loader = app.state.preloader
    assert not loader.running and loader.done == loader.total and not loader.failed
    assert (tmp_path / "history" / "yahoo" / "SXR8.DE.parquet").exists()
    assert (tmp_path / "history" / "yahoo" / "GC=F.parquet").exists()  # Vorbild Gold


def _build_module():
    path = ROOT / "scripts" / "build.py"
    spec = importlib.util.spec_from_file_location("build", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_build_imports_cleanly(tmp_path):
    build = _build_module()
    folder = tmp_path / "Seasonator"
    build.build(folder, {"werte": [], "strategien": []})
    bat = (folder / "Seasonator starten.bat").read_bytes()
    assert b"\r\n" in bat and b"seasonator.start" in bat
    assert b"\r\n" not in (folder / "Seasonator starten.command").read_bytes()
    assert json.loads((folder / "app" / "vorbelegung.json").read_text("utf-8"))["werte"] == []
    # Import im eigenen Prozess: nur das kopierte Paket, nichts aus dem Tradinator
    code = (
        "import sys, seasonator.app as a; from pathlib import Path;"
        "from seasonator.config import Config;"
        "a.create_app(Config(Path(sys.argv[1])), None, preload=False);"
        "bad = [m for m in sys.modules if m.split('.')[0] in ('alpaca', 'ib_async', 'anthropic')"
        " or m.startswith(('tradinator',))];"
        "print(a.__file__); print(bad)"
    )
    env = dict(os.environ, PYTHONPATH=str(folder / "app"))
    out = subprocess.run(
        [sys.executable, "-c", code, str(tmp_path / "daten")],
        env=env, capture_output=True, text=True, timeout=120, check=True,
    ).stdout.splitlines()  # fmt: skip
    assert Path(out[0]).is_relative_to(folder) and out[1] == "[]"
    for local in (".venv", "daten"):  # entstehen beim Start beim Empfänger
        (folder / local).mkdir()
        (folder / local / "x.txt").write_text("lokal")
    archive = tmp_path / "x.zip"
    build.zip_dir(folder, archive)
    build.build(folder, {"werte": [], "strategien": []})  # erneuter Bau behält .venv
    assert (folder / ".venv" / "x.txt").exists()
    with zipfile.ZipFile(archive) as zf:
        assert not any("/.venv/" in n or "/daten/" in n for n in zf.namelist())
        info = zf.getinfo("Seasonator/starten.sh")
        assert (info.external_attr >> 16) & 0o111
        assert "Seasonator/app/seasonator/web/templates/seasonal.html" in zf.namelist()


def test_build_reads_seed_from_database(fake_yahoo, db, tmp_path):
    sessions, store = db
    with sessions.begin() as s:
        wl.add_watch(s, store, "SAP.DE", fetch_info=_fake_info)
    build = _build_module()
    path = tmp_path / "seasonator.db"
    assert build.read_seed(path, False)["werte"][0]["symbol"] == "SAP.DE"
    assert build.read_seed(path, True)["strategien"] == []
    assert build.read_seed(tmp_path / "fehlt.db", True) == {"werte": [], "strategien": []}


def test_strategy_from_link_drops_hints_and_host():
    build = _build_module()
    link = ("http://ha.local/api/hassio_ingress/TOKEN/saison/strategie?k=p&w=SXR8&v=1.11.&b=30.4."
            "&a=100&kapital=55.000&gespeichert=Mein+Plan&uebernommen=x")  # fmt: skip
    item = build.strategy_from_link(link)
    assert item == {"name": "Mein Plan", "verfolgt": True,
                    "query": "k=p&w=SXR8&v=1.11.&b=30.4.&a=100&kapital=55.000"}  # fmt: skip
    with pytest.raises(SystemExit):
        build.strategy_from_link("http://x/saison/strategie?w=SXR8")
