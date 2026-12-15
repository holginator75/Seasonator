# CLAUDE.md

Hinweise für Claude Code zur Arbeit in diesem Repository.

## Projekt

Seasonator ist das Werkzeug des Users für saisonale Investments: Saisonalität einzelner Werte auswerten (Ausstiegsregeln, Crash-Indikatoren, Wahlzyklus), Strategien aus mehreren saisonalen Positionen planen und simulieren, verfolgte Strategien mit anstehenden Käufen und Verkäufen anzeigen. Läuft lokal im Browser und lässt sich als Zip an andere weitergeben. Abgetrennt am 13.12.2026 aus dem Tradinator (Bereich „Saison“, eigenständige Version „Tradinator Saison“); der Tradinator selbst ruht.

**Architektur, Entscheidungen und Entwicklungsgeschichte: [docs/architektur.md](docs/architektur.md).** Vor größeren Änderungen lesen; Entscheidungen, die davon abweichen, dort nachtragen.

**Aktueller Stand und nächste Schritte: [docs/architektur.md, Abschnitt 4](docs/architektur.md).** Zu Beginn einer neuen Sitzung dort einsteigen und den Abschnitt nach jedem abgeschlossenen Arbeitsschritt aktualisieren. Neue Arbeitsschritte bekommen einen eigenen Unterabschnitt unter Abschnitt 4 (B.1, B.2, …), die Geschichte aus dem Tradinator (Abschnitt A) bleibt unverändert.

Kernentscheidungen: SQLite (SQLAlchemy) für Merkliste und Strategien, Parquet für Kurse, Yahoo (Kurse) und FRED (EUR/USD) ohne Schlüssel, FastAPI + HTMX-Oberfläche, ein Programm für Entwicklung und weitergegebenes Paket (`seasonator.app`).

Datenschutz: `data/` (Datenbank, Kurse, `saison_strategien.txt`) bleibt lokal und wird nie committet; keine persönlichen Anlageergebnisse oder gespeicherten Strategien des Users in die Doku.

Weitergabe: Das Zip (`scripts/build.py`) läuft beim Empfänger auf Windows, macOS und Linux mit Python ≥ 3.11. Daher:
- Keine Windows-spezifischen Pfade im Code; Pfade über `pathlib`.
- Nur die Abhängigkeiten aus `pyproject.toml` (sie stehen gleichlautend in `REQUIREMENTS` von `scripts/build.py`); neue Bibliotheken nur, wenn sie ohne Compiler installierbar sind und unter Windows Smart App Control laufen (A.54).
- Datenbankänderungen nur additiv (`add_missing_columns`), damit Updates beim Empfänger keine Daten verlieren; die Vorbelegung gilt nur für eine neue Datenbank.
- Logging nach stdout.

## Struktur

- `src/seasonator/` – Python-Paket (src-Layout), Start mit `python -m seasonator --daten data`
- `app.py` App und Kommandozeile, `install.py` Datenordner/Übernahme/Sicherung, `start.py` Start des Pakets, `seasonal*.py` Fachlogik, `web/` Oberfläche.
- `standalone/` – Startskripte und `LIESMICH.txt` fürs Zip; `scripts/build.py` baut es nach `dist/`.
- `homeassistant/seasonator/` – Home-Assistant-Add-on (Ingress, Port 8099) auf dem Mini-PC; `scripts/build_addon.py --ziel \\homeassistant.fritz.box\addons` kopiert es (in PowerShell), siehe [docs/home-assistant.md](docs/home-assistant.md). Mini-PC: Celeron N4100 **ohne AVX** – Bibliotheken mit kompiliertem Code müssen ohne AVX laufen; RAM ist knapp.
- Konfiguration nur über `--daten` bzw. `DATA_DIR` und `LOG_LEVEL` (`.env`, siehe `.env.example`).

## Konventionen

- Python ≥ 3.11, Type Hints überall, `zoneinfo` für Zeitzonen (kein `pytz`).
- Datenquellen hinter schmalen Funktionen kapseln (`providers/`), damit sie austauschbar sind.
- Yahoo ist inoffiziell und kann brechen: Fehler je Ticker abfangen, verständlich melden.
- Kommentare, Doku und Commit-Messages auf Deutsch; Bezeichner im Code auf Englisch.

## Code-Struktur

- Schichten sauber trennen: Datenquellen (`providers/`) → Ablage (`storage/`, `db/`) → Fachlogik (`seasonal*`) → Oberfläche (`web/`) → `app.py`. Abhängigkeiten zeigen nur in diese Richtung.
- `web/` bereitet nur auf: Berechnungen und Regeln gehören in die Fachmodule, damit sie ohne Oberfläche testbar sind.
- Funktionen klein und mit einer Aufgabe; Module über ~400 Zeilen bei der nächsten Änderung aufteilen statt erweitern (`seasonal_strategy.py` steht bei 400).
- Fachliche Werte als `dataclass`/typisierte Strukturen statt loser `dict`s weiterreichen.
- Gespeicherte Strategien stehen als Query-String in der Datenbank: alte Links müssen weiter funktionieren, neue Parameter brauchen einen Standard, der das bisherige Verhalten ergibt.
- Jede neue Fachlogik bekommt Tests in `tests/`; vor dem Abschluss `python -m pytest` und `ruff check src tests scripts` laufen lassen.

## Oberfläche und Gestaltung

Ziel: Der User (und Empfänger des Zips) soll jede Seite ohne Erklärung bedienen können und das Wichtigste auf einen Blick sehen. Bestehende Muster wiederverwenden statt neue erfinden.

**Gestaltungssystem** (`web/static/style.css`)
- Stil „Private Banking“: Marine und Champagner-Gold, Serifen-Überschriften (`--font-serif`), Bezeichnungen in Versalien; dunkel ist die Hauptvariante, hell dieselbe Linie auf Elfenbein.
- Farben nur über die Tokens in `:root` (`--bg`, `--surface`, `--surface-2`, `--text`, `--muted`, `--border`, `--accent`, `--accent-soft`, `--pos`, `--neg`, `--warn`, `--row-hover`, Kopfleiste `--chrome*`, Diagramme `--chart-grid` und `--series-1` … `--series-12`). Keine neuen Hex-Werte in Regeln oder Templates; braucht es eine neue Farbe, als Token mit Hell- **und** Dunkel-Wert anlegen.
- Abstände im 4-px-Raster (4, 8, 12, 16, 24); Ecken über `--radius` bzw. 6 px für Bedienelemente.
- Vorhandene Bausteine nutzen: `.card`, `.grid-2/3`, `.kpis/.kpi`, `.controls`, `.filters`, `.chip`, `.segmented`, `.badge`/`.status`, `.table-wrap`, `.form-grid`, `a.button`/`.secondary`/`.danger`, `details.help`.
- Inline-`style`-Attribute nur für berechnete Werte (Positionen, Breiten); alles andere als Klasse in `style.css`, thematisch gruppiert mit Kommentarüberschrift.

**Zahlen und Texte**
- Zahlen immer mit dem Jinja-Filter `de` (bzw. `signed`) formatieren; in Tabellen und KPIs `font-variant-numeric: tabular-nums`.
- Gewinne/Verluste mit `.pos`/`.neg` einfärben, aber nie nur über Farbe unterscheiden (Vorzeichen bzw. Text dazu).
- Beschriftungen kurz, deutsch und fachlich. Buttons nennen die Aktion („Strategie speichern“ statt „OK“).
- Nachgebildete oder aufgefüllte Werte deutlich markieren (`--warn`, `.fill-badge`) – echte und geschätzte Daten müssen immer unterscheidbar sein.

**Bedienung**
- Jede Seite beantwortet zuerst die Hauptfrage (KPIs bzw. Kernaussage oben), Details darunter oder per Klick.
- Leere Zustände erklären, was fehlt und was zu tun ist (mit Link/Button), statt eine leere Tabelle zu zeigen.
- Fehler- und Hinweistexte sagen, was passiert ist und wie es weitergeht.
- Filter und Auswahl bleiben in der URL (Query-Parameter), damit Ansichten verlinkbar und nach Neuladen gleich sind.
- HTMX für Teilaktualisierungen (Teil-Templates mit `_`-Präfix); während Anfragen greift `.htmx-request`. Destruktive Aktionen mit Rückfrage.
- Alles per Tastatur erreichbar, sichtbarer Fokus, `label` an jedem Eingabefeld, Icon-Buttons mit `aria-label`.
- Mobil nutzbar: ab 375 px Breite kein horizontales Scrollen der Seite; breite Tabellen in `.table-wrap`.
- Links relativ schreiben (`<base href="{{ root }}/">`), damit ein späterer Betrieb hinter einem Präfix (Home-Assistant-Ingress) funktioniert.

**Diagramme**
- Plotly für Auswertungen, Lightweight Charts für Kursverläufe. Farben immer über `themeColors()`/`plotLayout()` aus `app.js` (mehrere Reihen: `c.series`, Flächen: `withAlpha`/`goldFade`, Kursverläufe: `lwOptions`), damit Hell/Dunkel stimmt.
- Achsen beschriften (Einheit), Tooltips mit deutschem Zahlenformat, keine Diagramm-Werkzeugleiste (`plotConfig`).
- Ein Diagramm, eine Aussage: lieber zwei klare Diagramme als eines mit vielen Reihen.

**Prüfen vor dem Abschluss**
- UI-Änderungen im Browser-Pane ansehen (`.claude/launch.json` → `seasonator-web`, Port 8765): hell **und** dunkel, Desktop **und** Handybreite (375 px), Konsole ohne Fehler.
- Ist der Skill `frontend-design` installiert, ihn bei neuen Seiten oder größeren Umgestaltungen laden; die Regeln hier haben Vorrang.

## Wichtige Fallstricke

- Yahoo-Daten haben Lücken und Sprünge (A.12): Tagesbewegungen über 20 % werden angezeigt; bekannte Fehler über `Watch.data_from` ausblenden.
- Werktage = Montag bis Freitag; Börsenfeiertage sind nicht berücksichtigt (Hinweis in der Oberfläche).
- Die Strategie rechnet in EUR und kann nur USD umrechnen (FRED `DEXUSEU`); Werte in anderen Währungen sind „nur Analyse“.
- `start.py` löscht kompilierte SQLAlchemy-Module in der Umgebung, in der es läuft – nur im Paket verwenden, in der Entwicklung `python -m seasonator`.
