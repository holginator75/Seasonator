"""Seasonator: saisonale Auswertungen und Strategien, lokal im Browser.

Läuft ohne Schlüssel; Kurse kommen von Yahoo, der Wechselkurs von FRED. Alle Daten (Kurse,
Merkliste, gespeicherte Strategien) liegen im Datenordner (`--daten`, sonst `DATA_DIR`, sonst
`Dokumente/Seasonator`).

Start: `python -m seasonator --daten <ordner>`; öffnet den Browser selbst. Im
Home-Assistant-Add-on: `--host 0.0.0.0 --port 8099` (fester Port, kein Browser, Ingress-Präfix aus
dem Header `X-Ingress-Path`).
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import socket
import sys
import threading
import urllib.request
import webbrowser
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import PlainTextResponse, RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from seasonator.config import Config
from seasonator.db import create_db_engine, session_factory
from seasonator.db.models import SeasonalStrategy
from seasonator.install import (
    DEV_VERSION,
    adopt_old_data,
    backup_on_update,
    default_data_dir,
    old_data_dir,
    read_version,
)
from seasonator.seasonal_data import Preloader
from seasonator.seasonal_watchlist import all_watches, import_custom, symbols_to_load
from seasonator.storage.history_store import HistoryStore
from seasonator.web import season, season_watchlist, seasonal, seasonal_indicators, strategy
from seasonator.web.render import make_render, setup_templates

log = logging.getLogger(__name__)

LOCAL_HOST = "127.0.0.1"
APP_ID = "seasonator"  # Antwort von /kennung: läuft schon eine Instanz?
DEFAULT_PORT = 8765
PORT_TRIES = 10
SEED_FILE = "vorbelegung.json"  # neben dem Paket; Inhalt siehe `apply_seed`


def apply_seed(sessions: sessionmaker[Session], seed: dict) -> tuple[int, int]:
    """Vorbelegung übernehmen: `werte` (eigene Werte) und `strategien` (Name, Query, verfolgt).

    Vorhandene Werte und Strategien gleichen Namens bleiben unverändert. Liefert die Anzahl
    neuer Werte und Strategien.
    """
    with sessions.begin() as s:
        watches = import_custom(s, seed.get("werte", []))
        known = set(s.scalars(select(SeasonalStrategy.name)))
        strategies = 0
        for item in seed.get("strategien", []):
            if item["name"] in known:
                continue
            tracked = bool(item.get("verfolgt"))
            s.add(SeasonalStrategy(name=item["name"], query=item["query"], tracked=tracked,
                                   updated=datetime.now(UTC)))  # fmt: skip
            strategies += 1
    return watches, strategies


def create_app(
    config: Config, seed: dict | None = None, preload: bool = True, version: str = DEV_VERSION
) -> FastAPI:
    """App mit allen Reitern. `seed` gilt nur, wenn die Datenbank neu ist."""
    fresh = not config.db_path.exists()
    sessions = session_factory(create_db_engine(config))
    if fresh and seed:
        added = apply_seed(sessions, seed)
        log.info("Vorbelegung: %d eigene Werte, %d Strategien", *added)
    loader = Preloader(HistoryStore(config.data_dir / "history"))

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        if preload:
            with sessions() as s:
                loader.start(symbols_to_load(all_watches(s)))
        yield

    app = FastAPI(title="Seasonator", docs_url=None, redoc_url=None, lifespan=lifespan)
    app.state.preloader = loader

    @app.middleware("http")
    async def ingress_prefix(request: Request, call_next):
        """Home-Assistant-Ingress: Präfix (z. B. /api/hassio_ingress/<token>) für Links merken.

        Bewusst nicht als `root_path`: Das Routing (auch der statischen Dateien) arbeitet mit dem
        Pfad ohne Präfix, so wie Ingress ihn weiterreicht.
        """
        request.state.ingress = request.headers.get("X-Ingress-Path", "").rstrip("/")
        return await call_next(request)

    templates = setup_templates(
        app, preload=loader, app_version=version, data_dir=str(config.data_dir)
    )
    render = make_render(templates)
    seasonal.register(app, config, render, sessions)
    seasonal_indicators.register_indicators(app, config, render, sessions)
    strategy.register(app, config, render, sessions)
    season.register_season(app, config, render, sessions)
    season_watchlist.register_season_watchlist(app, config, render, sessions)

    @app.get("/")
    def start():
        return RedirectResponse("saison", 307)

    @app.get("/kennung", response_class=PlainTextResponse)
    def identity():
        return APP_ID

    return app


def running_instance(port: int) -> bool:
    """Läuft auf dem Port schon ein Seasonator (z. B. zweiter Doppelklick)?"""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/kennung", timeout=1) as resp:
            return resp.read().decode() == APP_ID
    except OSError:
        return False


def port_free(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        try:
            sock.bind(("127.0.0.1", port))
        except OSError:
            return False
    return True


def load_seed(path: Path | None = None) -> dict | None:
    """Vorbelegung aus `path`, sonst `vorbelegung.json` neben dem Paket (Zip zum Weitergeben)."""
    path = path or Path(__file__).resolve().parent.parent / SEED_FILE
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def data_dir_from(arg: Path | None) -> Path:
    """`--daten`, sonst Umgebungsvariable `DATA_DIR`, sonst `Dokumente/Seasonator`."""
    env = os.getenv("DATA_DIR")
    return (arg or (Path(env) if env else default_data_dir())).resolve()


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="seasonator", description="Seasonator")
    parser.add_argument("--daten", type=Path, help="Datenordner (Standard: Dokumente/Seasonator)")
    parser.add_argument(
        "--uebernehmen",
        type=Path,
        help="früherer Datenordner (Tradinator oder Tradinator Saison), aus dem Merkliste, "
        "Strategien und Kurse beim ersten Start kopiert werden (Standard: "
        "Dokumente/Tradinator Saison)",
    )
    parser.add_argument(
        "--vorbelegung", type=Path, help="Merkliste und Strategien für eine neue Datenbank (JSON)"
    )
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument(
        "--host",
        default=LOCAL_HOST,
        help="Adresse (Add-on: 0.0.0.0; dann fester Port und kein Browser)",
    )
    parser.add_argument("--kein-browser", action="store_true", help="Browser nicht öffnen")
    args = parser.parse_args(argv)
    logging.basicConfig(
        level=os.getenv("LOG_LEVEL", "INFO").upper(),
        stream=sys.stdout,
        format="%(asctime)s %(levelname)s %(message)s",
    )
    if args.host != LOCAL_HOST:
        serve(args)
        return
    if running_instance(args.port):
        url = f"http://127.0.0.1:{args.port}/saison"
        print(f"Seasonator läuft schon – öffne {url}", flush=True)
        if not args.kein_browser:
            webbrowser.open(url)
        return
    port = next((p for p in range(args.port, args.port + PORT_TRIES) if port_free(p)), None)
    if port is None:
        sys.exit(f"Kein freier Port zwischen {args.port} und {args.port + PORT_TRIES - 1}.")

    import uvicorn

    data_dir, app, version = prepare(args)
    url = f"http://127.0.0.1:{port}/saison"
    print(
        f"\nSeasonator (Version {version}) läuft unter {url}\n"
        f"Daten: {data_dir}\n"
        "Dieses Fenster offen lassen. Zum Beenden schließen oder Strg+C drücken.\n",
        flush=True,
    )
    if not args.kein_browser:
        threading.Timer(1.5, webbrowser.open, args=(url,)).start()
    uvicorn.run(app, host=LOCAL_HOST, port=port, log_level="warning")


def prepare(args: argparse.Namespace) -> tuple[Path, FastAPI, str]:
    """Datenordner bestimmen, alte Daten übernehmen, bei neuer Version sichern, App anlegen."""
    data_dir = data_dir_from(args.daten)
    adopt_old_data(args.uebernehmen or old_data_dir(), data_dir)
    version = read_version()
    backup_on_update(data_dir, version)
    app = create_app(Config(data_dir=data_dir), load_seed(args.vorbelegung), version=version)
    return data_dir, app, version


def serve(args: argparse.Namespace) -> None:
    """Betrieb als Dienst (Add-on): fester Port, kein Browser, keine Suche nach Instanzen."""
    import uvicorn

    data_dir, app, version = prepare(args)
    log.info("Seasonator %s auf %s:%d, Daten in %s", version, args.host, args.port, data_dir)
    uvicorn.run(app, host=args.host, port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
