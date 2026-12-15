# Seasonator

Saisonale Auswertungen und Strategien für Aktien, ETFs und Rohstoffe: fester Ein- und
Ausstiegstag in jedem Jahr, Ausstiegsregeln im Vergleich, Crash-Indikatoren, Auswahl der Jahre
nach US-Wahlzyklus und Strategien aus mehreren saisonalen Positionen. Läuft lokal und wird im
Browser bedient; Kurse von Yahoo Finance, EUR/USD von FRED, keine Schlüssel nötig.

Abgetrennt aus dem [Tradinator](https://github.com/holginator75/Tradinator) (Bereich „Saison“).
Architektur, Entscheidungen und Entwicklungsgeschichte: [docs/architektur.md](docs/architektur.md)

## Bereiche

| Reiter | Inhalt |
|---|---|
| Anstehend | Käufe und Verkäufe der verfolgten Strategien in den nächsten 60 Tagen |
| Werte analysieren | Saisonalität eines Werts, Ausstiegsregeln, Crash-Indikatoren, Tabelle aller Werte |
| Strategie planen | mehrere saisonale Positionen als Jahresplan simulieren und speichern |
| Gespeicherte | gespeicherte Strategien öffnen, verfolgen, löschen; Strategie aus einem Link öffnen |
| Merkliste | eigene Werte über den Yahoo-Ticker hinzufügen |

## Entwicklung

Voraussetzung: Python ≥ 3.11.

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe -m seasonator --daten data
```

Der Browser öffnet sich mit http://127.0.0.1:8765/saison. Ohne `--daten` liegen die Daten in
`Dokumente/Seasonator`. Beim ersten Start übernimmt Seasonator Merkliste, Strategien und Kurse
aus `Dokumente/Tradinator Saison`, oder mit `--uebernehmen <ordner>` aus einem anderen
Datenordner (z. B. dem `data`-Ordner eines Tradinator).

```powershell
.venv\Scripts\python.exe -m pytest
.venv\Scripts\python.exe -m ruff check src tests scripts
```

## Weitergeben

```powershell
.venv\Scripts\python.exe scripts\build.py
```

erzeugt `dist/Seasonator.zip` mit Programm, Startskripten (Windows, macOS, Linux) und
`LIESMICH.txt`. Beim Empfänger genügt Python ≥ 3.11; das Startskript richtet beim ersten Start
alles Weitere ein.

## Home Assistant

Seasonator läuft auch als lokales Add-on auf Home Assistant OS (Seitenleiste, von unterwegs über
Nabu Casa). Anleitung: [docs/home-assistant.md](docs/home-assistant.md).

## Projektstruktur

```
Seasonator/
├── src/seasonator/
│   ├── app.py            # FastAPI-App und Kommandozeile (python -m seasonator)
│   ├── install.py        # Version, Datenordner, Übernahme, Sicherung
│   ├── start.py          # Start des weitergegebenen Pakets
│   ├── config.py         # Datenordner, Log-Level
│   ├── db/               # SQLite (Merkliste, gespeicherte Strategien)
│   ├── providers/        # Yahoo, FRED
│   ├── storage/          # Parquet-Ablage der Kurse
│   ├── seasonal*.py      # Fachlogik
│   └── web/              # Seiten, Templates, Gestaltung
├── standalone/           # Startskripte und LIESMICH für das Zip
├── homeassistant/        # Home-Assistant-Add-on
├── scripts/              # build.py (Zip), build_addon.py (Add-on)
├── tests/
└── docs/architektur.md
```

Vergangene Saisonalität ist keine Garantie für die Zukunft. Keine Anlageberatung.
