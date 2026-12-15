# Seasonator in Home Assistant (lokales Add-on)

Seasonator läuft auf dem Mini-PC als **lokales Add-on**: Ein Skript stellt einen fertigen
Add-on-Ordner zusammen und kopiert ihn in den `addons`-Ordner von Home Assistant. Home Assistant
baut daraus das Docker-Image auf dem Mini-PC. Zugriff über die Seitenleiste (Ingress), von
unterwegs über Nabu Casa.

## Einmalig einrichten

1. **Samba-Freigabe** in Home Assistant (Add-on „Samba share“) – ist vom Tradinator schon
   eingerichtet. Seit der neuen Fritzbox heißt der Pfad `\\homeassistant.fritz.box\addons`.
2. **Add-on zusammenstellen und kopieren** (im Projektordner auf dem PC, in PowerShell):

   ```
   .venv\Scripts\python scripts\build_addon.py --ziel \\homeassistant.fritz.box\addons
   ```

   Ohne `--ziel` landet der Ordner in `dist\ha-addon\seasonator`.
3. **Installieren:** Einstellungen → Add-ons → Add-on-Store → Menü ⋮ oben rechts →
   „Nach Updates suchen“. Unter „Lokale Add-ons“ erscheint **Seasonator** → Installieren.
   Der erste Bau dauert einige Minuten (Python-Pakete werden geladen).
4. **Starten** und „In Seitenleiste anzeigen“ einschalten. Beim ersten Start lädt das Add-on
   die Kurse aller Werte (etwa eine Minute).

## Daten

- Datenbank und Kurse liegen in `/data` des Add-ons und sind in den HA-Backups enthalten.
- **Vorbelegung:** `build_addon.py` legt `vorbelegung.json` bei – Merkliste und alle
  gespeicherten Strategien aus `data/seasonator.db` sowie die Links aus
  `data/saison_strategien.txt` (beides lokal, nie im Repository). Sie gilt nur beim ersten Start
  mit leerer Datenbank; danach ändert ein Update nichts mehr an Merkliste und Strategien.
- Daten des Tradinator-Add-ons sind von hier aus nicht erreichbar (jedes Add-on hat sein eigenes
  `/data`). Strategien von dort übernimmt man über ihren Link: im Tradinator öffnen, Link in
  Seasonator aufrufen und speichern.

## Updates

Skript aus Schritt 2 erneut ausführen. Nur bei geändertem Inhalt bekommt das Add-on eine neue
Version (Datum/Uhrzeit); Home Assistant zeigt dann „Aktualisieren“ an (ggf. vorher „Nach Updates
suchen“). Vor dem ersten Start einer neuen Version sichert Seasonator die Datenbank nach
`/data/sicherungen`.

## Technik

- `homeassistant/seasonator/`: `config.yaml` (Ingress auf Port 8099, Seitenleiste, keine
  offenen Ports), `Dockerfile` (python:3.12-slim, `pip install .`), `run.py` (Diagnose der
  kompilierten Bibliotheken, Log-Level, Version, Start mit `--host 0.0.0.0 --port 8099`),
  `DOCS.md` (Hilfe im Add-on).
- Ingress: Home Assistant reicht Anfragen ohne Präfix weiter und sendet den Präfix im Header
  `X-Ingress-Path`. Die App setzt ihn als `<base href>`; alle Links sind relativ.
- Mit `--host` ungleich `127.0.0.1` läuft Seasonator als Dienst: fester Port, kein Browser,
  keine Suche nach einer laufenden Instanz.
- Der Mini-PC (Celeron N4100) hat kein AVX; die Bibliotheken von Seasonator (pandas, pyarrow,
  SQLAlchemy) laufen dort wie im Tradinator-Add-on.

Hinweis: Den Befehl in **PowerShell** ausführen. In Git Bash verschluckt die Shell einen der
beiden führenden Backslashes; das Skript bricht dann ab, weil der Zielordner nicht existiert.
