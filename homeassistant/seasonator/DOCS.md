# Seasonator

Saisonale Auswertungen von Aktien, ETFs und Rohstoffen: fester Ein- und Ausstiegstag in jedem
Jahr, Ausstiegsregeln im Vergleich, Crash-Indikatoren, Wahlzyklus und Strategien aus mehreren
saisonalen Positionen.

## Bedienung

- Öffnen über **Seasonator** in der Seitenleiste (auch von unterwegs über Nabu Casa).
- **Anstehend:** Käufe und Verkäufe der verfolgten Strategien in den nächsten 60 Tagen.
- **Werte analysieren**, **Strategie planen**, **Gespeicherte Strategien**, **Merkliste** wie in
  der Version für den PC.

Beim ersten Start lädt das Add-on die Kurse aller Werte (etwa eine Minute); ein Hinweis oben
zeigt den Fortschritt.

## Daten

Datenbank (Merkliste, gespeicherte Strategien) und Kurse liegen im Add-on-Datenordner (`/data`)
und sind in den Home-Assistant-Backups enthalten. Vor dem ersten Start einer neuen Version legt
das Add-on eine Sicherung der Datenbank unter `/data/sicherungen` an. Beim allerersten Start
übernimmt es Merkliste und Strategien aus der Vorbelegung, die beim Zusammenstellen beigelegt
wurde.

## Optionen

- `log_level`: Ausführlichkeit des Protokolls.
