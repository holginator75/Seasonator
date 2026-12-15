# Seasonator – Architektur

Seasonator ist das Werkzeug des Users für saisonale Investments: Saisonalität einzelner Werte
auswerten, Strategien aus mehreren saisonalen Positionen planen und simulieren, verfolgte
Strategien mit anstehenden Käufen und Verkäufen anzeigen. Es läuft lokal und wird im Browser
bedient; das Paket lässt sich als Zip an andere weitergeben.

**Herkunft:** Abgetrennt am 13.12.2026 aus dem Tradinator (Repository
`holginator75/Tradinator`), dort Bereich „Saison“ und eigenständige Version „Tradinator Saison“.
Die Entwicklungsgeschichte steht unten in Abschnitt A (Abschnittsnummern wie im Tradinator,
dort 18.x).

## 1. Entscheidungen

- **Eigenes Repository** statt eines zweiten Pakets im Tradinator: Seasonator braucht keinen
  Broker, kein Journal, keine Schlüssel und keine Backtests. Gemeinsame Teile (Kursablage,
  Yahoo/FRED, Oberfläche) sind kopiert und entwickeln sich ab hier getrennt.
- **Ein Programm für beides:** Entwicklung (`python -m seasonator`) und weitergegebenes Paket
  (`scripts/build.py`) sind dieselbe App (`seasonator.app`). Es gibt keine Weiche mehr zwischen
  „voll“ und „eigenständig“.
- **Daten:** SQLite (SQLAlchemy) für Merkliste und gespeicherte Strategien, Parquet für Kurse.
  Kurse von Yahoo (inoffiziell, Fehler je Ticker abfangen), EUR/USD von FRED.
- **Oberfläche:** FastAPI + Jinja2 + HTMX, Plotly und Lightweight Charts; Gestaltung
  „Private Banking“ aus dem Tradinator (`web/static/style.css`).
- **Konfiguration:** nur der Datenordner (`--daten`, sonst `DATA_DIR`, sonst
  `Dokumente/Seasonator`) und `LOG_LEVEL`.

## 2. Paketstruktur

| Modul | Inhalt |
|---|---|
| `app.py` | FastAPI-App (`create_app`), Kommandozeile (`main`), Vorbelegung, Port-Suche |
| `install.py` | Version, Datenordner, Übernahme alter Daten, Sicherung bei Updates |
| `start.py` | Start des weitergegebenen Pakets (Smart App Control, siehe A.54) |
| `config.py` | `Config` (Datenordner, Log-Level), `load_config` |
| `db/` | Engine, einfache Migration (`add_missing_columns`), Modelle `SeasonalStrategy`, `SeasonalWatch` |
| `providers/` | `yahoo` (Tageskerzen, Name/Währung), `fred` (Zeitreihen) |
| `storage/history_store.py` | Parquet-Ablage und Nachladen veralteter Kurse |
| `seasonal*.py` | Fachlogik (Aufteilung siehe A.42) |
| `web/` | Seiten (`seasonal`, `seasonal_indicators`, `strategy`, `season`, `season_watchlist`), Formularparameter, `render` |

Abhängigkeiten zeigen nur nach unten: `providers` → `storage`/`db` → `seasonal*` → `web` → `app`.

## 3. Daten und Übernahme

- Datenordner: `seasonator.db`, `history/yahoo/*.parquet`, `history/fred/*.parquet`,
  `sicherungen/`, `version.txt`.
- **Übernahme beim ersten Start** (`install.adopt_old_data`): Hat der Datenordner noch keine
  Datenbank, kopiert Seasonator aus einem früheren Datenordner die Tabellen `seasonal_strategy`
  und `seasonal_watch` (Schema und Zeilen) sowie `history/yahoo` und `history/fred`. Quelle ist
  `Dokumente/Tradinator Saison` oder ausdrücklich `--uebernehmen <ordner>` (z. B. der
  Datenordner eines Tradinator oder des Home-Assistant-Add-ons). Der alte Ordner bleibt
  unverändert.
- Sicherung vor dem ersten Start einer neuen Version wie in A.36 (`seasonator_<zeit>_vor_<version>.db`).

## 4. Stand und nächste Schritte

**Stand (15.12.2026, später):** Strategie aus einem eingefügten Link öffnen (B.2).
**Stand (15.12.2026):** Home-Assistant-Add-on gebaut und auf den Mini-PC kopiert (B.1).
**Stand (13.12.2026):** Aus dem Tradinator abgetrennt. Alle Saison-Seiten, Paketbau und
Übernahme der Daten aus „Tradinator Saison“ laufen; Tests aus dem Tradinator übernommen (ohne
die Teile für „Heute“ und Benachrichtigungen).

Offen:
- **Crash-Schutz anzeigen:** Im Tradinator erschienen die Handlungen des Crash-Schutzes
  (verkaufen, wieder kaufen, Kauf aussetzen; `seasonal_upcoming.guard_actions`,
  `web/season.current_guard_actions`) auf „Heute“ und als Nachricht aufs Handy (A.46). In
  Seasonator fehlt die Anzeige noch – naheliegend als Hinweis oben unter „Anstehend“.
- **Add-on auf dem Mini-PC installieren und prüfen** (B.1): kopiert, Installation in Home
  Assistant steht aus.
- **Aufräumen:** `style.css` und `app.js` enthalten noch Regeln für Tradinator-Seiten;
  `seasonal_strategy.simulate` ist eine lange Funktion (A.42).

### B.1 Home-Assistant-Add-on (15.12.2026)

- Lokales Add-on `homeassistant/seasonator` (Ingress auf Port 8099, Seitenleiste „Seasonator“,
  keine offenen Ports, keine Optionen außer `log_level`), zusammengestellt mit
  `scripts/build_addon.py` (Kopie von `src/` und `pyproject.toml`, neue Version nur bei
  geändertem Inhalt). Anleitung: [home-assistant.md](home-assistant.md).
- App: Middleware für das Ingress-Präfix (`X-Ingress-Path`), `--host` (ungleich `127.0.0.1` =
  Dienst mit festem Port ohne Browser), `--vorbelegung <datei>`; Version im Add-on aus
  `SEASONATOR_VERSION` (setzt `run.py` aus `/app/VERSION`).
- Vorbelegung des Add-ons: Merkliste und alle Strategien aus `data/seasonator.db` plus die Links
  aus `data/saison_strategien.txt`. Daten des Tradinator-Add-ons kann Seasonator nicht lesen
  (getrenntes `/data`); Strategien von dort per Link übernehmen.
- Geprüft 15.12.2026: Tests, Probelauf im Dienstmodus auf dem PC (Ingress-Präfix in `<base>`,
  Vorbelegung, Version). Auf den Mini-PC kopiert (Version 2026.12.15.0703); Bau und Start in
  Home Assistant noch nicht geprüft.

### B.2 Strategie aus Link öffnen (15.12.2026)

- **Anlass:** Im Add-on zeigt die Adresszeile nur die Home-Assistant-Adresse; ein kopierter
  Strategie-Link (z. B. aus dem Tradinator-Add-on) ließ sich nirgends einfügen.
- **Fachlogik** (`seasonal_link.parse_link`): nimmt einen ganzen Link mit beliebigem Host und
  Pfad davor (Seasonator, Tradinator, Ingress, Nabu Casa), nur `saison/strategie?…`, nur den
  Teil ab „?“ oder den Query-String selbst; `&amp;` aus HTML wird korrigiert, `#…` ignoriert.
  Hinweis-Parameter (`NOT_PLAN`, jetzt hier statt in `web/strategy_plan`) fallen weg, der Name
  aus `gespeichert`/`vorlage` wird Vorschlag zum Speichern. Verständliche Fehler für leere
  Eingabe, fehlenden Teil nach „?“, Links auf „Werte analysieren“, andere Seiten und Links ohne
  Positionen.
- **Oberfläche:** Karte „Strategie aus Link öffnen“ oben unter „Gespeicherte Strategien“
  (`POST /saison/strategie/aus-link`). Gültig → Weiterleitung auf „Strategie planen“ mit
  `aus_link=1` (Hinweis „Aus einem Link geöffnet … noch nicht gespeichert“, Warnung bei
  vorhandenem gleichem Namen) und `vorlage=<Name>`; ungültig → dieselbe Seite mit Meldung und
  dem eingegebenen Link.
- Geprüft 15.12.2026: Tests, Browser (dunkel/hell, 375 px, Fehlerfall und Ingress-Link).
- Nachgebessert: Der Hinweis „Aus einem Link geöffnet“ enthält das Speicherfeld selbst (Name
  vorbelegt), weil „Strategie speichern“ ganz unten unter allen Ergebnissen kaum zu finden war.
  Rechnet die Strategie nicht, erklärt er, warum Speichern noch nicht geht.

## A. Entwicklung im Tradinator

Abschnitte aus `docs/architektur.md` des Tradinator, inhaltlich unverändert. Modulnamen haben
sich bei der Abtrennung geändert: `tradinator.saison_app` → `seasonator.app`,
`saison_install` → `install`, `saison_start` → `start`, `scripts/build_saison.py` →
`scripts/build.py`, Datenbank `tradinator.db` → `seasonator.db`, Datenordner
`Dokumente/Tradinator Saison` → `Dokumente/Seasonator`. Verweise auf „Heute“, Journal, Watchlist,
Benachrichtigungen und Add-on betreffen den Tradinator.

### A.12 Saisonalität (06.11.2026)

Seite **`/saison`** (`seasonal.py`, `web/seasonal.py`), Auswertungen ähnlich seasonax für einen festen Ein- und Ausstiegstag je Jahr.

- **Werte:** Merkliste `WATCHLIST` in `seasonal.py` (ETFs und ETCs an Xetra als `.DE`, dazu VZLA und BRK.B), seit A.35 ergänzt um eigene Werte, dazu ein freies Feld für jeden Yahoo-Ticker. Kurse über `journal.metrics.ensure_prices` (Yahoo, lokal in `data/history/yahoo/`, höchstens einen Tag alt).
- **Regeln:** dividendenbereinigter Schlusskurs (Gesamtrendite), Einstieg zum Schluss des ersten Handelstags ab dem Einstiegsdatum, Ausstieg zum Schluss des letzten Handelstags bis zum Ausstiegsdatum, keine Kosten. Ausstieg vor dem Einstieg im Kalender → Zeitraum über den Jahreswechsel. 29.02. gilt in Nicht-Schaltjahren als 28.02. Gezählt werden nur Jahre, die die Daten ganz abdecken; das laufende Jahr erscheint als „laufend“, aber nicht in der Statistik. Short spiegelt Rendite, Drawdown und Anstieg.
- **Kennzahlen:** Trefferquote, Ø und Median der Rendite, annualisiert (geometrisches Mittel auf 365 Tage hochgerechnet) im Vergleich zur Ø Rendite der ganzen Kalenderjahre, Ø Gewinn/Verlust, Profit-Faktor, bestes/schlechtestes Jahr, Standardabweichung, max. und Ø Drawdown im Zeitraum, Ø max. Anstieg, kumulierte Rendite.
- **Grafiken:** saisonaler Verlauf (jedes Jahr auf 100 zum Vorjahresschluss normiert und gemittelt, dazu das laufende Jahr gepunktet). Ein mit der Maus aufgezogener Bereich wird als Ein- und Ausstieg übernommen. Außerdem Rendite je Jahr, kumulierte Entwicklung und Monatsstatistik. Unten eine Tabelle aller Werte der Merkliste für denselben Zeitraum, per HTMX nachgeladen.
- **Datenqualität:**
  - SXR8 und SXRV haben bei Yahoo vor dem 01.11.2010 einen unbereinigten Sprung (rund −25 % an einem Tag). Echte Kurse zählen erst ab dann (`Watch.data_from`), davor greift die Nachbildung.
  - PPFD (iShares Physical Silver) hat bei Yahoo keine Xetra-Notiz. Ersatz ist dasselbe ETC aus London in USD (`ISLN.L`); die Währung weicht also ab.
  - Tagesbewegungen über 20 % werden als möglicher Datenfehler angezeigt.

### A.13 Nachbildung vor Auflage und saisonale Strategie (06.11.2026)

- **Nachbildung** (`seasonal.splice`, `web/seasonal.load_series`): Vor dem ersten echten Kurs werden die Renditen eines Vorbilds angehängt, im Niveau an den ersten echten Kurs angepasst. Wahlweise „nur echte Kurse“ (Auswahl „Historie“). Geprüft 06.11.2026 ab November 2010 gegen die echten Kurse (Monatsrenditen):

  | Wert | Vorbild | Korrelation | Ø Jahr ETF / Vorbild | größte Jahresabweichung |
  |---|---|---|---|---|
  | SXR8 | SPY in EUR | 0,97 | 15,7 / 16,1 % | 1,2 %-Punkte |
  | SXRV | QQQ in EUR | 0,98 | 20,9 / 21,2 % | 1,4 %-Punkte |
  | EXS1 | DAX-Index (Performance) | 1,00 | 9,0 / 9,7 % | 1,4 %-Punkte |
  | PPFB, XGDU | Gold-Future in EUR | 0,94–0,96 | 19,2 / 19,3 % | 1,6 %-Punkte |

  - Verworfen: XLK für QDVE (andere Gewichtung, bis 15 %-Punkte Abweichung je Jahr). Für C005 (SDAX-Index erst ab 2013) und EXI1 (SLI bei Yahoo nicht verfügbar) gibt es keine Nachbildung.
  - PPFD (ISLN.L, USD) wird mit dem Silber-Future nachgebildet.
  - Umrechnung USD → EUR mit dem EZB-Referenzkurs von FRED (`DEXUSEU`, ab 1999, lokal in `data/history/fred/`). Damit reichen SXR8/SXRV bis 1999 zurück, Gold und Silber bis Ende 2000.
- **Saisonale Strategie** (`seasonal_strategy.py`, `web/strategy.py`, Seite **`/saison/strategie`**):
  - Positionen: Wert, Einstieg, Ausstieg (TT.MM., jedes Jahr), Anteil des Kontos. Einstellungen: Startkapital, Zins auf freies Geld, Kosten je Kauf/Verkauf (Standard 0,1 %), Jahre, Vergleichswert (kaufen und halten), Historie.
  - Simulation über Werktage in EUR. Der Anteil gilt vom Kontostand am Einstiegstag. Am selben Tag wird erst verkauft, dann gekauft. Kein Hebel: Liegen die Anteile zusammen über 100 %, wird nur das freie Geld investiert und ein Hinweis gezeigt. Beginn frühestens im ersten Jahr, in dem alle Werte Kurse haben.
  - Ergebnis: Endwert, Rendite p. a., Volatilität, Sharpe, max. Drawdown mit Hoch/Tief/Erholung, längste Zeit unter dem Hoch, Calmar, positive Jahre, Ø investiert; Jahresplan, Kontoentwicklung (logarithmisch) und Drawdown gegen den Vergleichswert, Rendite je Jahr, Kennzahlen je Position, alle Einzelpositionen.
  - Die Strategie steht vollständig im Link (Query-String). Speichern unter einem Namen in der Tabelle `seasonal_strategy` (gleicher Name überschreibt).
  - Nur Long. Werte der Merkliste oder freie Yahoo-Ticker mit erkennbarer Währung (EUR-Börse oder US).

### A.14 Stränge: Strategie als Baum (06.11.2026)

- **Anlass:** Bei Anteilen relativ zum ganzen Konto bekam eine neue Position weniger Geld als geplant, sobald eine gleichzeitig laufende Position ihren Anteil verändert hatte (A.13). Die Strategie des Users besteht außerdem aus Hauptsträngen, die sich zeitweise in Unterstränge teilen.
- **Modell** (`seasonal_strategy.Group`, `Leg.parent`):
  - Wurzel ist das Konto. Ein Strang hat einen Anteil am übergeordneten Strang und führt danach sein eigenes Geld; Erlöse seiner Positionen bleiben im Strang. Beliebig tief.
  - Ohne Zeitraum besteht ein Strang dauerhaft (gefüllt zu Beginn, danach kein Umschichten zwischen dauerhaften Strängen). Mit Zeitraum wird er jedes Jahr zu Beginn mit seinem Anteil gefüllt und am Ende aufgelöst, sein Geld fließt zurück. Ein Unterstrang ohne eigenen Zeitraum übernimmt den des nächsten übergeordneten Strangs mit Zeitraum (`effective`).
  - Prüfung (`validate`): eindeutige Namen, keine Kreise, Positionen und Unterstränge innerhalb des Zeitraums ihrer Stränge. Hinweis, wenn die Anteile innerhalb eines Strangs an einem Tag über 100 % liegen; ein Ende am Tag eines anderen Beginns zählt nicht (erst verkaufen, dann kaufen).
  - Reihenfolge an einem Tag: Positionen verkaufen, Stränge auflösen (tiefste zuerst), Stränge füllen (oberste zuerst), Positionen kaufen.
- **Link-Format:** je Baustein gleich lange Listen `k` (g/p), `n`, `p`, `w`, `v`, `b`, `a` in Baumreihenfolge. Alte Links ohne `k` gelten weiter als Positionen direkt im Konto.
- **Oberfläche:** verschachtelter Editor (Hauptstrang, Unterstrang, Position; Werte per Auswahlliste oder freiem Ticker). Jahresplan als Kästen wie in der Übersicht des Users: Stränge umschließen ihre Positionen, Ø-Rendite je Position bzw. je Durchlauf eines Strangs (dauerhafte Stränge: Ø je Kalenderjahr). Tabelle der Stränge mit Anteil am Konto am Ende; Kontoentwicklung je dauerhaftem Hauptstrang.
- **Merkliste:** XPPT (Xtrackers Physical Platinum, Xetra) neu, vor Auflage (04/2020) nachgebildet mit dem Platin-Future in EUR (Monatskorrelation 0,97 ab 2020).
- **Offen:** Ausgleich zwischen dauerhaften Strängen (z. B. jährlich auf die Startanteile). Ohne Ausgleich verschiebt sich der Anteil zum stärkeren Strang.

### A.15 Jahre wählen, Bausteine ohne Kurse (06.11.2026)

- **Zeitraum:** „Jahre ab/bis“ frei zwischen 2000 und heute (Standard ab 2000). Der Beginn wird nicht mehr auf das erste Jahr verschoben, in dem alle Werte Kurse haben.
- **Bausteine ohne Kurse:** Hat eine Position am Einstiegstag noch keinen Kurs, wird sie in diesem Jahr ausgelassen; ihr Anteil bleibt als Geld in ihrem Strang (verzinst mit dem eingestellten Zins). Die übrigen Bausteine laufen normal.
- **Statistik:** Ø-Rendite, Trefferquote und Schlechteste einer Position nur über die Jahre mit Kursen. Ein Strang mit Zeitraum zählt einen Durchlauf nur, wenn alle Positionen darin (auch in Untersträngen) Kurse hatten; dauerhafte Stränge und das Konto entsprechend je Kalenderjahr. Kontostand, Rendite p. a. und Drawdown enthalten alle Jahre (mit den Geldphasen).
- **Anzeige:** Bemerkung im Kasten des Jahresplans („erst ab 2012 (15 von 27 J.)“ bzw. „n von m Jahren“), in der Tabelle der Positionen und Stränge („von m“), unter „Ø Rendite je Kalenderjahr“ und in der Datengrundlage mit dem ersten Kurstag je Wert.
- **Vergleichswert** mit späterem Datenbeginn startet beim damaligen Kontostand.
- Randfall: Beginnen die Kurse erst nach dem Einstiegstag eines Jahres, zählt dieses Jahr für den Baustein noch nicht.

### A.16 Fehlende Kurse mit Ø-Rendite auffüllen (06.11.2026)

- **Einstellung „Fehlende Kurse“** (`fehlend`): „mit Ø-Rendite auffüllen“ (Standard) oder „als Geld liegen lassen“ (Verhalten aus A.15).
- **Auffüllen:** Fehlt einer Position am Einstiegstag der Kurs, wird sie trotzdem eröffnet (`Trade.synthetic`). Als Rendite gilt ihre Ø-Rendite aus den Jahren mit Kursen im gewählten Zeitraum (arithmetisch, wie die angezeigte Ø-Rendite), geometrisch gleichmäßig über den Zeitraum verteilt; Kosten wie bei echten Positionen. Gibt es gar kein Jahr mit Kursen, bleibt der Anteil Geld.
- **Statistik:** Ø-Rendite, Trefferquote und Schlechteste einer Position nur aus echten Kursen. Stränge und Konto zählen aufgefüllte Jahre mit (`filled_years`), weil ihre Werte sonst lückenhaft wären.
- **Hinweise:** Warnkasten „Teilweise angenommene Renditen“ über dem Ergebnis (je Baustein Jahre, angenommene Ø-Rendite und Zahl der Jahre mit Kursen); Markierung „Ø angenommen …“ in den Kästen des Jahresplans, an Endwert und Ø-Rendite je Kalenderjahr, in den Tabellen der Positionen, Stränge und Jahre sowie farbig bei den einzelnen Positionen (Kurse „–“).
- **Grenze:** Die Annahme setzt voraus, dass sich der Baustein in den Jahren ohne Kurse wie im Durchschnitt verhalten hat. Gerade Krisenjahre (2000–2002, 2008) sind dadurch vermutlich zu günstig dargestellt.

### A.17 Stop Loss (06.11.2026)

- **Kerzen statt nur Schlusskurs:** `seasonal.price_frame` liefert bereinigte Kerzen (open, high, low, close; Faktor adj_close/close). Nachbildung (`splice`) und Umrechnung (`to_currency`) arbeiten auf Kerzen; `web/seasonal.Prices.bars`.
- **Regel** (`seasonal.stop_exit`): Stop in % vom Einstiegskurs (Short darüber), geprüft ab dem Tag nach dem Einstieg bis einschließlich Ausstiegstag. Tagestief (Short: Tageshoch) erreicht den Stop → Verkauf zum Stop-Kurs; Eröffnung schon jenseits → zum Eröffnungskurs. Danach bleibt das Geld liegen bis zum geplanten Ausstieg. Drawdown weiter auf Schlusskursbasis.
- **Saisonalität:** Auswahl „Stop Loss“ (ohne, 1–20 %; seit A.19) wirkt auf Kennzahlen und Jahre (Markierung „Stop“). Tabelle und Grafik „Stop Loss im Vergleich“ mit Ø/Median, Trefferquote, Zahl der Stopps, schlechtestem Jahr, Drawdown, annualisierter Rendite und Profit-Faktor je Stufe; Klick auf eine Zeile übernimmt den Stop.
- **Saison-Strategie:** Feld „Stop (%)“ je Position (Link-Feld `s`, leer = ohne). Prüfung im Tagesverlauf vor dem geplanten Verkauf; Erlös bleibt im Strang. Angenommene Ø-Renditen (fehlende Kurse) werden mit demselben Stop berechnet. Anzeige „SL x %“ im Jahresplan, Stop und Zahl der Stopps in der Positionstabelle, „Stop“ bei den Einzelpositionen.
- **Grenzen:** Tageskerzen von Yahoo (bei Nachbildungen die des Vorbilds, umgerechnet mit dem Tageskurs); keine Slippage über die Kosten hinaus. Bei Kurslücken über Nacht kann der Verlust größer sein als der Stop.

### A.18 Von der Strategie zur Saisonalität (06.11.2026)

Kästen der Positionen im Jahresplan, die Positionstabelle und die Liste aller Positionen verlinken auf `/saison` mit Wert, Ein-/Ausstieg, Jahren, Historie und Stop der Position (`web/strategy.seasonal_link`). Die Saisonalität rechnet in Handelswährung, die Strategie in EUR; die Zahlen können deshalb bei USD-Werten abweichen.

### A.19 Stop 1–20 % und Rückweg in die Strategie (06.11.2026)

- **Stop-Vergleich** auf der Saisonalität jetzt für 1 bis 20 % (`seasonal.STOP_LEVELS`), Auswahl entsprechend.
- **Rückweg:** Links aus der Saison-Strategie tragen zusätzlich `zurueck` (Query-String der Strategie, ohne Hinweis-Parameter), `pos` (Nummer der Position wie in `parse_plan`) und `vorlage` (Name, falls die Strategie gespeichert war). Die Saisonalität führt diese Felder beim Auswerten mit und zeigt den Kasten „Aus der Saison-Strategie“:
  - „In Strategie übernehmen und zurück“ → `GET /saison/uebernehmen`: schreibt Wert, Ein-/Ausstieg und Stop in die Position (`web/strategy.apply_position`, auch für alte Links ohne `k`) und leitet zur Strategie mit `uebernommen=…` weiter.
  - „Zurück ohne Änderung“.
- Die Strategie zeigt nach der Übernahme einen Hinweis „noch nicht gespeichert“ und belegt das Namensfeld mit der Vorlage vor; gespeichert wird erst mit „Speichern“. Jahre und Richtung der Saisonalität werden nicht übernommen (die Strategie hat einen gemeinsamen Zeitraum und handelt nur Long).
- **Datenhinweis:** Yahoo führt für BRK-B am 10.10.2008 Eröffnung und Tief bei 60,00 (Schluss 75,60) – vermutlich ein Fehlkurs; ein Stop ab etwa 8 % wird dort zum Eröffnungskurs ausgelöst und ergibt rund −22 %.

### A.20 Tiefster Stand unter dem Einstieg statt Drawdown (06.11.2026)

Auf der Seite Saisonalität (Kachel, Jahre, Stop-Vergleich, alle Werte) steht statt des Drawdowns (Rückgang vom bisherigen Hoch) der **tiefste Stand unter dem Einstiegskurs** (`YearResult.max_adverse_pct`, `Stats.max_adverse`/`avg_adverse`): Tagestief ab dem Tag nach dem Einstieg bis zum Ausstieg, beim Stopp der Verkaufskurs, 0 %, wenn der Kurs nie darunter lag; Short mit dem Tageshoch. Anlass: XPPT 16.12.2025–13.02.2026 mit +51,7 % bis zum Hoch und Rückfall auf +10,4 % (Drawdown −28,65 %, aber nie unter dem Einstieg). Der Drawdown wird weiter berechnet; auf der Saison-Strategie bleibt der Drawdown des Kontos.

### A.35 Eigene Werte in der Saison-Merkliste und eigenständige Saison-Version (12.11.2026)

- **Merkliste** (Reiter „Merkliste“, `/saison/werte`; Fachlogik `seasonal_watchlist.py`, Web `web/season_watchlist.py`): Zu den festen Werten (`seasonal.WATCHLIST`) kommen eigene Werte aus der Tabelle `seasonal_watch` (Yahoo-Ticker, Name, Währung). Beim Hinzufügen werden Name und Währung über die Chart-API nachgeschlagen (`providers/yahoo.fetch_info`) und die ganze Historie geladen; ohne Kurse wird nichts gespeichert. Eigene Werte lassen sich entfernen (Kursdatei bleibt), feste nicht. Auf „Werte analysieren“ bietet ein freier Ticker „Zur Merkliste hinzufügen“ an und springt danach zur Auswertung zurück (`weiter`, nur Ziele unter `saison…`).
- Eigene Werte stehen in den Auswahllisten, in „Alle Werte“ und in der Strategie; `seasonal.watch_for` und `strategy_plan.parse_plan` bekommen dafür die Merkliste übergeben. Werte in anderen Währungen als EUR/USD sind mit „nur Analyse“ markiert (die Strategie rechnet in EUR und kann nur USD umrechnen).
- **Entkopplung für die eigenständige Version:** Kursablage und Nachladen (`HistoryStore`, `ensure_prices`, `ensure_rate`) liegen jetzt in `storage/history_store.py` (ohne Alpaca/Kalender-Abhängigkeit; `storage/history` und `journal/metrics` exportieren weiter), die Kursreihen der Saison in `seasonal_data.py` (vorher in `web/seasonal.py`), Templates/Filter/`render` in `web/render.py`, `season_todos` in `journal/today.py`. Die Saison-Module importieren nichts aus Journal, Broker oder Backtests. Gleichzeitige Downloads derselben Datei sind gesperrt (je Datei ein Lock).
- **Eigenständige Version** (`saison_app.py`, `python -m tradinator.saison_app --daten <ordner>`): nur die fünf Saison-Reiter, Kopfleiste „Tradinator Saison“ ohne übrige Bereiche (Template-Global `standalone`). Konfiguration ohne Umgebungsvariablen; Datenbank, Kurse und Strategien im Datenordner. Beim Start lädt ein Hintergrund-Thread (`seasonal_data.Preloader`) alle Kurse samt Vorbildern und EUR/USD; ein Hinweis oben zeigt den Fortschritt. Port 8765 (sonst die nächsten freien); läuft dort schon eine Instanz (`/kennung`), öffnet ein zweiter Start nur den Browser.
- **Paket** (`scripts/build_saison.py` → `dist/Tradinator-Saison.zip`, rund 90 KB): nur die Saison-Module, Templates, `requirements.txt` (FastAPI, Uvicorn, Jinja2, pandas, pyarrow, requests, SQLAlchemy, python-dotenv), Startskripte aus `standalone/saison/` (Windows `.bat`, macOS `.command`, Linux `starten.sh`) und `LIESMICH.txt`. Die Startskripte legen beim ersten Start `.venv` an und installieren die Bibliotheken (erneut nur bei geänderter `requirements.txt`). Voraussetzung beim Empfänger: Python ≥ 3.11 und Internet. Vorbelegung `vorbelegung.json`: eigene Werte aus `--db` (Standard `data/tradinator.db`), gespeicherte Strategien nur mit `--mit-strategien` oder einzeln als Link der Seite „Strategie planen“ (je Zeile in `data/saison_strategien.txt`, lokal; Name aus `gespeichert`, gilt als verfolgt); gilt nur bei neuer Datenbank. Kurse werden nicht mitgegeben. `.venv` und `daten` eines Probelaufs bleiben beim erneuten Bau erhalten und kommen nie ins Zip.
- Geprüft 12.11.2026: Paket in eigener virtueller Umgebung nur mit den Paket-Abhängigkeiten, Start über die `.bat`, Erstladen, Wert hinzufügen (SAP.DE, AAPL), Strategie mit eigenem USD-Wert. Nicht geprüft: macOS/Linux-Startskript auf echtem Gerät.

### A.36 Updates der eigenständigen Saison-Version (12.11.2026)

Weg mit dem User abgestimmt: Updates als neues Zip, das der User persönlich weitergibt (kein Download-Server, keine Update-Prüfung im Programm). Damit dabei keine Daten verloren gehen:
- **Version:** `scripts/build_saison.py` schreibt `app/VERSION` (Datum und Uhrzeit des Baus); die Seiten zeigen sie in einer Fußzeile mit dem Datenordner (`saison_install.read_version`).
- **Datenordner fest im Benutzerordner:** `Dokumente/Tradinator Saison` (`saison_install.default_data_dir`), unabhängig davon, wohin das Programm entpackt wird. Die Startskripte geben nur noch `--alte-daten <programm>/daten` mit: Daten der ersten Version werden einmalig dorthin umgezogen, im alten Ordner bleibt `DATEN-VERSCHOBEN.txt`. Liegt am neuen Ort schon eine Datenbank, wird nichts überschrieben. `--daten` setzt den Ordner weiter ausdrücklich.
- **Sicherung:** Startet eine andere Version als beim letzten Mal (`version.txt` im Datenordner), wird die Datenbank vorher über die SQLite-Sicherung nach `sicherungen/` kopiert; die letzten fünf bleiben.
- Datenbankänderungen bleiben additiv (`add_missing_columns`), die Vorbelegung gilt nur für eine neue Datenbank – ein Update überschreibt also keine Änderungen des Empfängers.
- **Update beim Empfänger** (LIESMICH): Programm beenden, neues Zip an dieselbe Stelle entpacken und ersetzen lassen, starten. Bei der ersten Version muss es dieselbe Stelle sein, damit der Umzug die alten Daten findet.
- Geprüft 12.11.2026: Version 1 (Commit 09cc443) gestartet, eigener Wert hinzugefügt, Version 2 darübergelegt und über die `.bat` gestartet → Daten umgezogen, Sicherung angelegt, eigener Wert und Strategie vorhanden.

### A.38 Saison: Ausstiege im Vergleich – Take-Profit, Trailing Stop, Break-even-Stop (15.11.2026)

- Neben dem festen Stop Loss kennt die Saison-Auswertung drei weitere Ausstiegsregeln: Take-Profit (Gewinnziel ab Einstieg), Trailing Stop (Abstand zum Hoch seit Einstieg) und Break-even-Stop (ab einem Gewinn von X % Stop auf Einstand). Alle vier lassen sich im Formular kombinieren (Query-Parameter `stop`, `tp`, `trailing`, `breakeven`).
- Rechenregeln in `seasonal_exits` (`ExitRule`, `find_exit`): geprüft wird ab dem Tag nach dem Einstieg mit Tageskerzen; es gilt der engste Stop; Trailing und Break-even werden erst zum nächsten Tag nachgezogen; bei Kurslücken wird zum Eröffnungskurs verkauft. Treffen Stop und Take-Profit auf denselben Tag, wird vorsichtig der Stop gerechnet und das Jahr als „angenommen“ markiert (Reihenfolge im Tag ist aus Tageskerzen nicht bekannt).
- Karte „Ausstiege im Vergleich“ ersetzt „Stop Loss im Vergleich“: Umschalter für die verglichene Regel (`vergleich`), die übrigen gewählten Regeln gelten in jeder Zeile mit. Je Stufe zusätzlich: Unterschied der Ø Rendite zur Zeile „ohne“, wie oft die Regel ausgelöst hat, Jahre besser/schlechter als ohne die Regel (vermiedener Verlust bzw. verschenkter Gewinn) und Ø Haltedauer. Klick auf eine Zeile übernimmt die Stufe (`seasonal_compare.exit_comparison`).
- `seasonal.py` dabei verkleinert: Ausstiegslogik und Vergleich liegen in `seasonal_exits` und `seasonal_compare` (beide im Saison-Paket, `scripts/build_saison.py`).
- Stufe 2 siehe A.39.

### A.39 Saison: Zeit-Stop und verschobener Ausstiegstag (15.11.2026)

- Zeit-Stop als fünfte Ausstiegsregel (`ExitRule.time_stop_days`, Query-Parameter `zeit`): Liegt der Schlusskurs N Handelstage nach dem Einstieg nicht im Plus, wird zu diesem Schlusskurs verkauft. Ein Stop oder Take-Profit am selben Tag geht vor. Im Vergleich der Ausstiege als eigener Umschalter (Stufen 3–40 Handelstage).
- Karte „Ausstiegstag verschieben“: derselbe Zeitraum mit einem um 3 bis 15 Kalendertage früheren oder späteren Ausstieg (`seasonal_compare.exit_date_comparison`), Einstieg und gewählte Ausstiegsregeln bleiben gleich. Gerechnet wird nur mit Jahren, die bei jeder Verschiebung abgeschlossen sind; Verschiebungen, die den Zeitraum unter einen Tag kürzen oder über ein Jahr dehnen, entfallen. Klick auf eine Zeile übernimmt den Ausstiegstag.
- Übernahme in die Saison-Strategie siehe A.40.

### A.40 Saison-Strategie: alle Ausstiegsregeln je Position (15.11.2026)

- Eine Position der Saison-Strategie kann neben dem Stop Loss auch Take-Profit, Trailing Stop, Break-even-Stop und Zeit-Stop haben (`Leg.take_profit`, `trailing`, `breakeven`, `time_stop`; zusammen `Leg.rule`). Gerechnet wird mit denselben Regeln wie in der Einzelauswertung (`seasonal_exits.find_exit`): Der Ausstieg steht beim Kauf aus den Kerzen des Zeitraums fest, das Geld bleibt danach bis zum geplanten Ausstieg im Strang. Angenommene Ø-Renditen (fehlende Kurse) verwenden dieselben Regeln.
- Query-String der Strategie: neue Felder je Baustein `t` (Take-Profit %), `r` (Trailing %), `e` (Break-even %), `z` (Zeit-Stop in Handelstagen) neben `s`. Ältere Links und gespeicherte Strategien ohne diese Felder bleiben gültig. Zuordnung Feld ↔ `Leg` ↔ Parameter der Seite Saisonalität in `web/strategy_plan.LEG_EXITS`.
- Oberfläche: Eingabefelder je Position, Kürzel im Jahresplan (SL, TP, TS, BE, ZS), Spalte „Ausstiegsregeln“ in der Positionstabelle (mit Zahl der vorzeitigen Verkäufe), Grund des Verkaufs je Trade; „In Strategie übernehmen“ aus der Saisonalität schreibt alle Regeln zurück; Saison › Anstehend zeigt die Regeln je Kauf.
- Stufe 3 siehe A.41. Aufteilung von `seasonal_strategy.py` siehe A.42.

### A.41 Saison: Trendbruch, Saisonziel und Teilverkauf (15.11.2026)

- Drei weitere Ausstiegsregeln in der Saison-Auswertung (`seasonal_exits`), jeweils mit eigenem Umschalter im Vergleich der Ausstiege:
  - **Trendbruch** (`trend_days`, Parameter `trend`): Verkauf zum Schlusskurs unter dem gleitenden Durchschnitt der letzten N Schlusskurse, aber erst, nachdem der Kurs seit dem Einstieg einmal darüber geschlossen hat. Der Durchschnitt nutzt die Schlusskurse vor dem Einstieg.
  - **Saisonziel** (`season_target_pct`, Parameter `saisonziel`): Take-Profit beim gewählten Anteil am Median der Rendite desselben Zeitraums in den Vorjahren. Das Ziel eines Jahres stammt nur aus früheren, abgeschlossenen Jahren (`seasonal.season_medians`, mindestens 5 Vorjahre, kein Ziel bei Median ≤ 0) – kein Blick in die Zukunft. Mit festem Take-Profit gilt das nähere Ziel.
  - **Teilverkauf** (`partial_pct`, Parameter `teil`): Beim gewählten Gewinn wird die Hälfte verkauft, der Rest läuft nach den übrigen Regeln weiter; die Rendite des Jahres ist das Mittel beider Hälften. Teilverkauf und Stop am selben Tag: vorsichtig nur der Stop.
- Diese drei Regeln gibt es nur in der Einzelauswertung; die Saison-Strategie kennt sie nicht (Hinweis bei „In Strategie übernehmen“). Aufteilung von `seasonal.py` siehe A.42.

### A.42 Saison-Module aufgeteilt (15.11.2026)

Reiner Umbau ohne geändertes Verhalten: `seasonal.py` (579 Zeilen) und `seasonal_strategy.py` (rund 890 Zeilen) sind nach der 400-Zeilen-Regel aufgeteilt. Abhängigkeiten zeigen nur nach unten:

| Modul | Inhalt |
|---|---|
| `seasonal_base` | Merkliste (`Watch`, `WATCHLIST`), Tagesangaben (`parse_day`, `format_day`, `on_year`), Kursreihen (`price_series`, `price_frame`, `to_currency`, `splice`) |
| `seasonal_exits` | Ausstiegsregeln (`ExitRule`, `find_exit`) |
| `seasonal_years` | Ergebnis je Jahr (`year_result`, `year_results`, `season_medians`) und Kennzahlen (`Stats`, `summarize`) |
| `seasonal` | Einstieg der Einzelauswertung: `analyze`, saisonaler Verlauf, Monate; stellt die Namen aus `seasonal_base` und `seasonal_years` weiter unter `seasonal.…` bereit |
| `seasonal_compare` | Vergleich der Ausstiege und verschobener Ausstiegstag |
| `seasonal_plan` | Aufbau der Strategie (`Group`, `Leg`), Prüfung, Überschneidungen, Termine der Simulation |
| `seasonal_results` | Ergebnis der Simulation: Datenstrukturen, Kennzahlen, Kennzahlen je Strang |
| `seasonal_notes` | Hinweistexte (fehlende Kurse, aufgefüllte Jahre, zu wenig Geld) |
| `seasonal_strategy` | Einstieg der Strategie: `simulate`; stellt die Namen aus `seasonal_plan`, `seasonal_results` und `seasonal_notes` weiter unter `seasonal_strategy.…` bereit |

Alle neuen Module gehören zum Saison-Paket (`scripts/build_saison.py`). Offen: `simulate` ist weiterhin eine einzelne lange Funktion (rund 250 Zeilen).

### A.43 Neues Erscheinungsbild „Private Banking“ (15.11.2026)

- Ganze Oberfläche neu gestaltet (nur `web/static/style.css`, `app.js` und wenige Diagramm-Zeilen in Templates): tiefes Marineblau mit Champagner-Gold, Serifen-Überschriften (Systemschriften Palatino/Iowan/Georgia, keine Webfonts), Bezeichnungen von Feldern, Tabellenköpfen, Kennzahlen und Navigation in gesperrten Versalien, große Serifen-Ziffern in den Kennzahlen mit Goldkante, feine Goldlinie an Karten und Seitenkopf, Marine-Kopfleiste mit Rautenzeichen.
- Dunkel ist die Hauptvariante; die helle Variante führt dieselbe Linie auf Elfenbein mit Marine-Kopfleiste. Die Kopfleiste setzt ihre Farben über lokal überschriebene Tokens (`--chrome*`), alle Bausteine darin funktionieren unverändert.
- Diagramme: `plotLayout()` gibt allen Achsen einen gemeinsamen Grundstil (feines Gitter `--chart-grid`, gedämpfte Beschriftung), Tooltips im Kartenstil mit Goldrahmen; Reihenfarben aus `--series-1` … `--series-12` (`c.series`, auch Jahresplan und Stränge). Saisonaler Verlauf und kumulierte Entwicklung mit Goldlinie und Goldverlauf zur Basis 100, Zeitfenster gepunktet umrandet. Deutsche Monatsnamen in Plotly-Achsen (Sprachdatei `plotly-locale-de`).
- Ab 960 px Breite bleibt die Kopfleiste oben stehen, darunter scrollt sie mit (sonst nähme sie auf dem Handy zu viel Platz weg). Inhalte blenden beim Laden kurz ein (nicht bei „Bewegung reduzieren“).
- Eigenständige Saison-Version mit allem Stand vom 15.11. neu gebaut (`dist/Tradinator-Saison.zip`, Version 2026.11.15.1655, Vorbelegung: eine verfolgte Strategie aus `data/saison_strategien.txt`). Geprüft aus dem Paket selbst (`tradinator-saison`, frischer Datenordner): Erstladen aller Kurse, Saisonalität mit allen acht Ausstiegsregeln und verschobenem Ausstiegstag, Anstehend, gespeicherte Strategie im alten Linkformat (ohne die neuen Felder) öffnet und rechnet. Dabei behoben: lange Namen ohne Leerzeichen in Überschriften schoben die Seite über den Rand (`overflow-wrap`).

### A.44 Untersuchung: Crash-Indikatoren als Schutz für Saison-Strategien (20.11.2026)

Reine Untersuchung, noch nichts in Tradinator umgesetzt. Frage: Welche Frühindikatoren schützen saisonale Positionen vor großen Abschwüngen, ohne in normalen Phasen Rendite zu kosten?

- **Daten:** S&P 500 (`^GSPC`, Tagesschluss ab 1970, Preisindex + angenommene Dividende 2,5 % p. a.), Nasdaq 100 (ab 1985), DAX (ab 1988), Gold-Future (ab 2000), VIX; FRED: `DGS10`−`DTB3` (Zinskurve), `BAA10Y` (Kreditspread; `BAMLH0A0HYM2` gibt FRED nur noch für 3 Jahre heraus), `UNRATE`, `NFCI`. Freies Geld mit dem 3-Monats-Zins verzinst, keine Kosten und Steuern.
- **Regeln ohne Blick in die Zukunft:** Signal zum Schluss von Tag t, Handel zum Schluss t+1; Veröffentlichungsverzug berücksichtigt (Arbeitslosenquote 36 Tage, NFCI 7 Tage, Zinsen/Spreads 1 Tag). Nicht berücksichtigt: spätere Revisionen von `UNRATE` und besonders `NFCI` (wird rückwirkend neu geschätzt, Ergebnisse dafür zu günstig).
- **Indikatoren:** Trend (Schluss unter SMA 200, mit ±2 %-Band und Hysterese; Monatsschluss unter 10-Monats-SMA nach Faber), Zinskurve invertiert in den letzten 12 Monaten, Kreditspread über Ø 1 Jahr + 0,5 Pp, Sahm-Regel, Arbeitslosenquote über Ø 12 Monate, NFCI > 0, VIX > 30 sowie Kombinationen „Trend UND Konjunktur bestätigt“. Nicht getestet, weil laut Literatur ohne Zeitpunkt (CAPE, Buffett-Indikator: warnen oft Jahre zu früh) oder mit hoher Fehlerquote (Hindenburg-Omen, rund 3 von 4 Signalen falsch).

**Dauerhaft im S&P 500, 1971–2026** (Kaufen und halten: 10,8 % p. a., max. Drawdown −55 %; zehn Abschwünge ≥ 19 %):

| Schutz | Rendite p. a. | max. DD | investiert | Bemerkung |
|---|---|---|---|---|
| SMA 200 ±2 % | 10,6 % | −19 % | 72 % | jeder Abschwung auf −3 … −16 % begrenzt; robust für SMA 150–250 und Band 1–3 % |
| Faber 10 Monate | 10,2 % | −33 % | 72 % | träger (1987: −23 %) |
| Zinskurve allein | 9,9 % | −47 % | 70 % | warnt 1–2 Jahre zu früh, 2008 trotzdem −45 % |
| Kreditspread, Sahm, VIX > 30 allein | 8,7–10,1 % | −34 … −56 % | 78–95 % | kommen zu spät, oft erst am Tief |
| **Faber UND Arbeitslosigkeit steigt** | **11,2 %** | −34 % | 86 % | 2000–02: −8 % statt −46 %, 2008: −4 % statt −55 % |
| **SMA 200 ±2 % UND (Spread oder Kurve)** | **11,2 %** | −36 % | 86 % | ähnlich, schneller bei Spread-Anstieg |

Schnelle Crashs ohne Konjunkturabschwung (1987, 1998, 2018, 2020) erkennt kein Indikator rechtzeitig; die Kombinationen lassen sie bewusst durch, weil sich der Markt jeweils schnell erholte. 1999–2026 allein: Kaufen und halten 9,2 % / −55 %, SMA 200 ±2 % 8,2 % / −19 %, Faber UND Arbeitslosigkeit 10,8 % / −34 %.

**Saisonale Fenster** (Einstieg an jedem Monatsbeginn 1988–2025, Haltedauer 1, 3, 6 Monate; Schutz sperrt den Einstieg und verkauft bei Warnung, Rückkauf ohne Warnung). Beispiel 6 Monate, Ø Rendite / Ø der schlechtesten 5 % der Fenster:

| Schutz | S&P 500 | Nasdaq 100 | DAX |
|---|---|---|---|
| ohne | 6,2 % / −20,5 % | 9,5 % / −34,1 % | 6,6 % / −28,4 % |
| Trend ±2 % (eigener Kurs) | 5,2 % / −2,1 % | 7,7 % / −2,9 % | 6,4 % / −2,2 % |
| Faber UND Arbeitslosigkeit | 6,0 % / −3,9 % | 8,7 % / −12,4 % | 7,2 % / −5,5 % |
| Trend UND (Spread oder Kurve) | 5,9 % / −8,5 % | 9,1 % / −12,2 % | 6,6 % / −19,1 % |
| nur Einstieg sperren | 6,1 % / −10,4 % | 9,7 % / −15,0 % | 6,5 % / −19,7 % |
| halbe Position bei Warnung | 5,7 % / −11,3 % | 8,6 % / −18,9 % | 6,5 % / −15,6 % |

Bei 1 und 3 Monaten dasselbe Bild in kleiner. Halloween-Fenster S&P 500 (01.11.–30.04.) ist selbst schon ein Teilschutz: schlechtestes Jahr −12 %, weil die Crashphasen 2008 und 2022 großteils im Sommerhalbjahr lagen; jeder Filter kostet dort 0,4–2 Pp Ø-Rendite.

**Ergebnis:**
- Der reine Trendfilter auf den eigenen Kurs schneidet die Verlustjahre am stärksten ab, kostet aber in Aufwärtsphasen 10–20 % der Ø-Rendite (verspäteter Wiedereinstieg, Fehlsignale).
- Die Kombination „Trend bricht UND Konjunktur kippt“ (Faber-Signal und Arbeitslosenquote über ihrem 12-Monats-Schnitt) ist der beste Kompromiss: Ø-Rendite fast unverändert (DAX sogar höher), die schlimmsten Fenster werden auf rund ein Viertel reduziert, nur etwa 14 % der Zeit Warnung. Sie schützt vor langen Bärenmärkten (1973/74, 2000–02, 2008), nicht vor kurzen Crashs.
- „Nur Einstieg sperren“ und „halbe Position“ schützen deutlich schlechter.
- Für Gold, Silber, Platin passen Aktien-Warnungen nicht (Gold steigt oft in Krisen); dort hilft nur der eigene Trend (3-Monats-Fenster 2001–2025: schlechteste 5 % −11,1 % → −4,0 %, Ø 3,7 % → 2,8 %).
- Stand 20.11.2026: S&P 500 rund 4 % unter SMA 200 (Trend-Warnung aktiv), Zinskurve normal, Spread unter Ø, Arbeitslosenquote unter Ø 12 Monate, NFCI −0,48 → die Kombinationen warnen nicht.
- Umsetzung siehe A.45.

### A.45 Crash-Schutz je Position der Saison-Strategie (21.11.2026)

- Neues Modul `seasonal_guard` (Saison-Paket): Signale `trend_warning` (SMA 200 ±2 % mit Hysterese auf den Kurs des Werts in EUR) und `market_warning` (S&P 500 `^GSPC` Monatsschluss unter 10-Monats-SMA UND `UNRATE` über 12-Monats-Schnitt, 36 Tage Veröffentlichungsverzug; nur abgeschlossene Monate). Laden über `seasonal_data.load_market_warning` (Yahoo + FRED, wie die übrigen Kurse höchstens einen Tag alt).
- Position: `Leg.guard` (`trend`, `markt` oder leer), im Link-Format Feld `h` je Baustein (ältere Links ohne `h` bleiben gültig). Editor: Auswahl „Crash-Schutz“ je Position mit Hilfetext; Kürzel „SC Trend“/„SC Konj.“ im Jahresplan.
- Simulation (`seasonal_guard.plan_segments`): Warnung zum Schluss von Tag t → Verkauf zum Schluss t+1 (Grund `guard`, „Crash-Schutz“); kein Kauf, solange am Vortag gewarnt wird; nach Entwarnung Rückkauf im selben Zeitraum mit dem Anteil vom dann aktuellen Wert des Strangs (Kosten je Kauf/Verkauf). Hat eine Ausstiegsregel (Stop, Ziel …) ausgelöst, ist das Jahr für die Position beendet. Angenommene Ø-Renditen (fehlende Kurse) laufen ohne Schutz.
- Kennzahlen je Position: Rendite je Jahr aus allen Käufen des Jahres verkettet, Jahre ganz unter Warnung zählen mit 0 %; Positionstabelle zeigt „Schutz: n× verkauft, m J. ausgesetzt“.
- Saison › Anstehend: Spalte „Crash-Schutz“ bei Käufen und Hinweis bei laufenden Positionen (Warnung seit …, „laut Regel nicht kaufen/verkaufen“, Stand im Tooltip).
- Kontrolle SXR8/SXRV/EXS1, 2000–2026, Zins 2 %, Kosten 0,1 % (Rendite p. a. / max. Drawdown):

  | Position | ohne | Trend | Trend + Konjunktur |
  |---|---|---|---|
  | SXR8 01.11.–30.04. | 4,0 % / −43,5 % | 5,0 % / −17,5 % | 4,6 % / −33,8 % |
  | SXRV 01.11.–30.04. | 2,1 % / −70,3 % | 2,4 % / −41,3 % | 2,8 % / −49,5 % |
  | EXS1 01.11.–30.04. | 6,2 % / −38,7 % | 6,2 % / −15,9 % | 6,2 % / −38,7 % |
  | SXR8 ganzjährig | 7,1 % / −64,6 % | 7,9 % / −24,7 % | 10,0 % / −33,8 % |

  Bei EXS1 im Winterhalbjahr verschlechtert „Trend + Konjunktur“ das schlechteste Jahr (−20,1 statt −16,4 %, Verkauf und Rückkauf im Abschwung); der Schutz ist je Wert zu prüfen.
- Offen: eigenständige Saison-Version noch nicht neu gebaut (`seasonal_guard.py` ist in `scripts/build_saison.py` eingetragen). Hinweis auf „Heute“ und Benachrichtigung siehe A.46.

### A.46 Crash-Schutz: Hinweis auf „Heute“ und Benachrichtigung (21.11.2026)

- `seasonal_upcoming.guard_actions`: Für die verfolgten Strategien ergibt sich aus dem aktuellen Stand des Schutzes (`seasonal_data.guard_statuses`) je Position eine Handlung:
  - **verkaufen:** Position läuft laut Plan, Warnung begann nach dem Kauftag;
  - **wieder kaufen:** Position läuft laut Plan, Entwarnung nach dem Kauftag (davor bestand im Zeitraum eine Warnung);
  - **Kauf aussetzen:** Kauf in den nächsten 4 Tagen (oder schon geplant gekauft) bei Warnung, die vor dem Kauftag begann.
  Tradinator weiß nicht, ob tatsächlich gekauft oder verkauft wurde; die Handlung folgt nur dem Plan.
- **Heute:** Aufgabe der Stufe „Heute“ mit Titel „Crash-Schutz: SXR8 verkaufen“ usw., Text mit Beginn der Warnung, Plan-Ende, Anteil vom Konto und Strategie; Knopf „Anstehend ansehen“.
- **Benachrichtigung** (`notify.alerts.guard_alert`): im stündlichen Hintergrundlauf (`web/watchlist_eval.py`) mit Kursen höchstens 1 h alt (Yahoo, Arbeitslosenquote höchstens 1 Tag). Je Position, Handlung und Beginn der Phase einmal (Tabelle `alert_sent`, Art `guard`, Schlüssel Wert | Handlung | Beginn | Kurzprüfsumme der Position); Tag auf dem Handy je Wert, eine neue Nachricht ersetzt die ältere. Fehler beim Laden der Saison-Daten verhindern die übrigen Nachrichten nicht.
- Gemeinsame Hilfsfunktion `web/season.current_guard_actions` für „Heute“ und Benachrichtigung; `seasonal_data.load_prices`/`load_series`/`load_market_warning`/`guard_statuses` haben dafür ein wählbares Höchstalter der Kurse.

### A.47 Saisonalität: Crash-Indikatoren im Verlauf (22.11.2026)

- Neue Karte **„Crash-Indikatoren im Verlauf“** auf `/saison` (per HTMX aus `/saison/indikatoren`, `web/seasonal_indicators.py`), für jeden Wert der Merkliste und jeden freien Ticker.
- Indikatoren (`seasonal_indicators.build`, Regeln wie in A.44, Warnung je Handelstag ab Bekanntgabe): Trend des Werts und Trend + Konjunktur (die beiden Stufen des Crash-Schutzes), S&P-500-Monatstrend, Arbeitslosigkeit über 12-Monats-Schnitt, Sahm-Regel, Zinskurve 10 J. − 3 M. invertiert (wirkt 12 Monate), Kreditspread `BAA10Y` 0,5 Pp über Jahresschnitt, NFCI > 0, VIX > 30. Daten: `^GSPC`, `^VIX` (Yahoo), `UNRATE`, `DGS10`, `DTB3`, `BAA10Y`, `NFCI` (FRED) über `seasonal_data.load_indicator_inputs`; fehlt eine Quelle, entfällt nur ihr Indikator (Hinweis in der Karte).
- Ansicht je Jahr (`year_view`): Kurs (Handelswährung der Seite) mit 200-Tage-Schnitt von 90 Tagen vor dem Einstieg bis 30 Tage nach dem Ausstieg, Zeitraum gepunktet umrandet; darunter je Indikator ein Streifen mit den Warntagen (Plotly, gemeinsame Zeitachse). Kernaussage oben: Rendite des Jahres, welche Indikatoren beim Einstieg warnten und welche im Zeitraum dazukamen. Tabelle je Indikator: Warnung beim Einstieg, Anteil der Tage mit Warnung, erste Warnung, Regel als Erklärung.
- Jahr wählen über Auswahl oder ‹ ›; das Jahr steht in der URL (`ind_jahr`), Wechsel lädt nur die Karte neu.
- **Alle Jahre im Überblick** (`overview`): je Jahr Rendite und je Indikator ● (Warnung beim Einstieg) bzw. ○ (erst im Zeitraum); Klick auf ein Jahr zeigt seinen Verlauf. Renditen mit den Ausstiegsregeln der Seite.
- Gehört zum Saison-Paket (`scripts/build_saison.py`).

### A.48 Untersuchung: Indikator-Kombinationen je Saisonposition optimieren (23.11.2026)

Reine Untersuchung (Skripte nicht im Repository), Ergebnis für die Saison-Strategie des Users; Positionen und Zahlen bleiben lokal.

- **Suchraum je Position:** 38 Einzelregeln mit Parametern (Trend des Werts SMA 50/100/150/200 mit Band 0–3 %, Wert 10/15/20 % unter dem Jahreshoch, S&P-500-Monatstrend 6/10/12 Monate, S&P unter SMA 200 ±0/2 %, Arbeitslosigkeit über Ø 6/12 Monate, Sahm-Regel, Zinskurve invertiert aktuell/6/12 Monate, Kreditspread +0,3/0,5/1,0 Pp, VIX > 25/30/40, NFCI > −0,3/0), dazu alle Paare aus verschiedenen Familien mit UND bzw. ODER, je als „verkaufen und nach Entwarnung wieder kaufen“ oder „nur Einstieg aussetzen“: 2.313 Regeln. Ziel: verkettete Rendite der Position 2001–2025 in EUR, Kosten 0,1 % je Kauf/Verkauf.
- **Rückblick:** Für jede Position findet sich eine Regel, die besser ist als ohne Schutz – meist eine exotische Kombination, die nur 1–3 Jahre verändert (z. B. „VIX > 30 UND NFCI > 0“). Das ist Überanpassung: Bei 2.313 Versuchen und 10–25 Jahren ist ein zufälliger Treffer sicher.
- **Walk-forward** (Regel nur aus den Jahren davor gewählt, ab dem 11. Jahr am Folgejahr geprüft): Die optimierte Regel war nur bei 2 von 13 Positionen besser als ohne Schutz, im Mittel deutlich schlechter. Gemeinsame Regel für alle Positionen bzw. je Anlageklasse (Aktien, Edelmetalle): ebenfalls nicht besser als ohne.
- **Feste Regeln aus A.44:** „Trend des Werts“ kostet bei kurzen Saisonfenstern fast überall viel Rendite (Fehlsignale, Wiedereinstieg zu spät). „Trend + Konjunktur“ ist meist neutral bis leicht negativ; deutlich positiv (Rendite und schlechtestes Jahr) nur bei einem Aktien-Sommerfenster, das in die Bärenmärkte 2001/02, 2008 und 2022 fiel – auch in den Jahren 2011–2025 nicht schlechter als ohne.
- **Gesamte Strategie** (Simulation mit allen Strängen): Schutz nur bei diesem Fenster verbessert das schlechteste Jahr deutlich und die Rendite leicht; Schutz für alle Aktienpositionen kostet rund 3 Pp Rendite p. a.; „Trend des Werts“ überall halbiert die Rendite.
- **Folgerung:** Saisonfenster von 1–5 Monaten meiden die meisten Crashphasen schon durch ihre Lage; Indikatoren kommen für so kurze Zeiträume zu spät oder zu häufig. Keine Optimierung der Indikatoren je Wert; Crash-Schutz nur dort, wo ein Fenster typischerweise in lange Bärenmärkte fällt, und dann mit der festen Regel „Trend + Konjunktur“.

### A.50 Saisonalität: Jahre nach US-Wahlzyklus auswählen (29.11.2026)

- **Fachlogik** (`seasonal_cycle.py`): vier Phasen nach Jahr mod 4 – Wahljahr (2024), Nachwahljahr (2025), Midterm-Jahr (2026), Vorwahljahr (2027). Maßgeblich ist das Jahr des Einstiegs; ein Zeitraum über den Jahreswechsel zählt zum Einstiegsjahr. Auswahl als Menge von Schlüsseln, `None` = alle Jahre (auch wenn alle vier oder keine gewählt sind).
- **Auswertung:** `seasonal.analyze(…, phases=…)` rechnet Kennzahlen, Jahre, saisonalen Verlauf, Monate und die Ø-Rendite ganzer Jahre nur mit den gewählten Phasen; ebenso der Vergleich der Ausstiegsregeln und des Ausstiegstags (`seasonal_compare`, Parameter `phases`), die Crash-Indikatoren-Karte und „Alle Werte“. `phase_comparison` liefert Kennzahlen je Phase und für alle Jahre.
- **Seite:** Schalter „Wahlzyklus“ im Formular (Query-Parameter `zyklus`, wiederholbar: `wahl`, `nachwahl`, `midterm`, `vorwahl`; ohne Angabe alle angehakt), Spalte „Wahlzyklus“ in „Einzelne Jahre“, Karte „Wahlzyklus im Vergleich“ (Klick auf eine Zeile wertet nur diese Phase aus). Die Auswahl läuft in allen Links und nachgeladenen Karten mit.
- **Aufräumen:** Formular-Parameter (Ausstiegsregeln, Historie, Wahlzyklus) aus `web/seasonal.py` nach `web/seasonal_params.py` (400-Zeilen-Regel); die Namen bleiben über `web.seasonal` erreichbar. `seasonal_cycle.py` und `web/seasonal_params.py` sind im Saison-Paket (`scripts/build_saison.py`) eingetragen; eigenständige Saison-Version neu gebaut am 29.11.2026 (Version 2026.11.29.1040, mit A.50–A.52).
- Für die Saison-Strategie siehe A.51 (Wahlzyklus je Position).

### A.51 Saison-Strategie: Wahlzyklus je Position (29.11.2026)

- **Modell:** `Leg.cycle` (Menge der Phasen, `None` = alle Jahre), `Leg.trades_in(jahr)`. In Jahren außerhalb der Auswahl (Jahr des Einstiegs) wird die Position nicht gekauft; ihr Anteil bleibt Geld im Strang. Diese Jahre zählen nicht zu den Jahren der Position (keine „fehlenden Kurse“), die angenommene Ø-Rendite für Jahre ohne Kurse rechnet nur mit Jahren der Auswahl.
- **Link-Format:** neues Feld `c` je Baustein, z. B. `midterm,vorwahl` (leer = alle Jahre; `seasonal_cycle.to_field`/`from_field`). Alte Links ohne `c` gelten unverändert.
- **Editor:** vier Schalter „Wahlzyklus“ je Position; das Skript schreibt beim Absenden die Auswahl in das Feld `c` (alle oder keine = leer). Jahresplan „nur Midterm/Vorwahl“, Positionstabelle „nur Midterm-Jahr, Vorwahljahr“.
- **Übernahme:** Der Link zur Saisonalität trägt die Auswahl als `zyklus=…`; „In Strategie übernehmen und zurück“ schreibt die dort gewählte Auswahl in `c`.
- **Anstehend/Heute:** Kauf- und Verkaufstermine sowie gehaltene Positionen nur in Jahren der Auswahl (`seasonal_upcoming._runs`).

### A.52 Untersuchung: Folgen sehr starker bzw. schwacher Jahre (29.11.2026)

Reine Untersuchung (Skripte nicht im Repository); Werte der Standard-Merkliste mit Nachbildung vor Auflage, Handelswährung, Jahre bis 2025, Rangkorrelation (Spearman) mit Permutationstest.

- **Kalenderjahr → Folgejahr** (11 Werte, je 9–26 Jahrespaare): kein belastbares Muster. Einzig EXI1 (SLI) mit deutlicher Umkehr (ρ −0,63, p 0,01), nach Korrektur für 11 Tests aber nicht signifikant; Platin schwach umkehrend (ρ −0,36, p 0,08), Gold und Silber eher Fortsetzung (ρ +0,2, nicht signifikant).
- **Vorlauf 12 Monate vor dem Einstieg → Rendite im Saisonfenster** (16 Fenster der Saison-Strategie): Edelmetalle zeigen keinen Zusammenhang (gepoolt ρ +0,03; Platin und Silber im Fenster ab 16.12. ρ −0,08 bzw. +0,08, Vorzeichen wechselt zwischen 2000–2012 und 2013–2025). Auch nach Vorläufen über +40 % gab es keine Regel (Silber Dez.–Feb.: −12,6 / +6,2 / +9,6 / +12,5 / +23,0 %).
- **Aktienfenster:** durchgehend leichte Umkehr (gepoolt 221 Fenster-Jahre ρ −0,26; auch ohne die Krisen- und Erholungsjahre 2002/03, 2008/09, 2020 ρ −0,27; in beiden Jahrzehnten gleiches Vorzeichen). Nach starkem Vorlauf (oberes Drittel) lag die Fensterrendite im Mittel rund 0,2 Standardabweichungen unter dem Durchschnitt, nach schwachem rund 0,25 darüber; am deutlichsten bei DAX Okt.–Nov., SDAX Jan.–Juni, SLI März–April und Berkshire Juli–Nov. (ρ −0,45 bis −0,66). Die Trefferquote blieb auch nach starkem Vorlauf meist bei rund zwei Dritteln – das Muster bedeutet kleinere Gewinne, keine Verluste. Einschränkung: Die Fenster sind über gemeinsame Marktjahre voneinander abhängig, die wirksame Fallzahl ist deutlich kleiner als 221.
- **Allgemein, je Quartal** (Vorlauf 12 Monate → nächste 3 Monate): nur EXI1 deutlich umkehrend (ρ −0,42), übrige Werte nahe null.
- **Folgerung:** Kein Grund, Edelmetall-Positionen nach starken Jahren auszusetzen. Bei Aktienfenstern ist ein starker Vorlauf ein schwacher Hinweis auf eine unterdurchschnittliche, aber meist noch positive Saison – als Regel zum Aussetzen zu schwach, allenfalls für die Gewichtung.

### A.53 Saisonalität: Vorjahr im saisonalen Verlauf einblenden (29.11.2026)

- `seasonal.analyze` liefert zusätzlich `previous`/`previous_year`: den Kursverlauf des Vorjahres (heute − 1 Jahr) auf derselben Achse wie Ø und laufendes Jahr, normiert auf 100 zum Schluss des Jahres davor; unabhängig von „Jahre ab/bis“ und Wahlzyklus. Enden die Kurse im Vorjahr, endet die Linie am letzten Kurs.
- Seite: Schalter „Vorjahr … einblenden“ über dem Diagramm blendet die Linie ohne Neuladen ein und aus (Farbe `--series-3`, in hell und dunkel deutlich vom Gold des Ø abgesetzt). Zustand in der Adresse (`vorjahr=1`), auch beim Auswerten und in den Umschaltern des Vergleichs.
- Eigenständige Saison-Version neu gebaut.

### A.54 Saison-Version und Windows Smart App Control (29.11.2026)

- **Befund beim Empfänger:** (1) Die Startdatei `.bat` aus dem heruntergeladenen Zip wird blockiert: Smart App Control öffnet bestimmte Dateitypen mit „Mark of the Web“ (u. a. `.bat`, `.cmd`, `.ps1`) grundsätzlich nicht, ohne Ausnahme per Klick. Abhilfe ohne Abschalten: Zip vor dem Entpacken freigeben (Eigenschaften › „Zulassen“); steht jetzt in der LIESMICH. Eine `.bat` lässt sich nicht signieren. (2) Danach blockierte Smart App Control die unsignierten Cython-Beschleuniger von SQLAlchemy 2.1 (`_collections_cy…pyd`, „Eine Anwendungssteuerungsrichtlinie hat diese Datei blockiert“). `pydantic_core` (über FastAPI) wurde vorher geladen.
- **Lösung:** Startmodul `saison_start.py` (statt direkt `saison_app`): löscht die kompilierten SQLAlchemy-Module `*_cy.*.pyd`, sofern die reine Python-Fassung `*_cy.py` daneben liegt (SQLAlchemy läuft offiziell auch unkompiliert; geprüft mit Kopie ohne `.pyd`: alle Saison-Seiten funktionieren), und lädt danach numpy, pandas, pyarrow, pydantic_core und SQLAlchemy einzeln. Blockiert Windows eine davon, erscheint eine verständliche Meldung mit Dateinamen (Rückgabewert 3, die `.bat` zeigt dann nicht den Hinweis auf die Internetverbindung).
- **Grenze:** Für numpy, pandas und pyarrow gibt es keine Python-Fassung. Werden sie blockiert, bliebe nur eine Signatur mit Zertifikat aus dem Microsoft Trusted Root Program für alle Bibliotheken oder ein anderer Weg (z. B. Zugriff auf eine laufende Instanz).

### A.55 Saison-Strategie: bis zu drei Vergleichswerte (06.12.2026)

- **Fachlogik:** `seasonal_results.Comparison` und `compare_to` (Kurse auf die Werktage der Strategie gelegt, Start beim Kontostand des ersten Kurstags; beginnt ein Wert später, beim damaligen Kontostand). `simulate(…, benchmarks={Symbol: Kurse})` füllt `Result.comparisons`; der erste Vergleichswert belegt weiter `benchmark`, `benchmark_metrics` und `benchmark_yearly`.
- **Seite:** Auswahl „Vergleich 1–3“ (Parameter `vergleich`, `vergleich2`, `vergleich3`; Standard SXR8 / ohne / ohne, doppelte und leere werden ignoriert, alte Links unverändert). Alle Vergleichswerte in Kontoentwicklung und Drawdown (gedeckte Farben, je eigene Strichart), in „Kennzahlen im Vergleich“ (eine Spalte je Wert), „Rendite je Jahr“ (eigene Markierung je Wert) und „Jahre im Einzelnen“ (Differenz zum ersten Vergleichswert).
- `seasonal_strategy.py` hat damit 400 Zeilen: vor der nächsten Erweiterung dort etwas auslagern.

### A.56 Werte analysieren: Vergleichswerte im saisonalen Verlauf (06.12.2026)

- **Fachlogik:** `seasonal.seasonal_path(kurse, jahre)` mittelt die Jahrespfade (Vorjahresschluss = 100) eines weiteren Werts über **dieselben Jahre** wie der analysierte Wert (Jahresauswahl und Wahlzyklus gelten mit). Fehlen dem Vergleichswert Jahre, wird aus den übrigen gemittelt und unter dem Diagramm darauf hingewiesen.
- **Seite:** Über dem Diagramm „Saisonaler Verlauf“ drei Auswahlen „Vergleich 1–3“ (Parameter `vgl`, `vgl2`, `vgl3`, `vergleich` ist auf dieser Seite schon der Ausstiegsvergleich). Eine Änderung wertet sofort neu aus; leere, doppelte und der analysierte Wert selbst entfallen. Linien mit eigener Farbe und Strichart, Legende nur mit Vergleichswerten. Die Umschalter der Seite (Ausstiege, Wahlzyklus) behalten die Auswahl.
