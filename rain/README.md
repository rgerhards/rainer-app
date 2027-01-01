# Regen

Erfassung der von Hand gemessenen Regenmenge je Konto in der Datenbank der App.
Die Tabelle `wetter.regen_manuell` und ihre Pflege über phpMyAdmin bleiben
davon unberührt. Es gibt weder Import noch Abgleich.

- Gespeichert werden Zeitpunkt der Messung, Menge in mm (0 bis 500, bis zu zwei
  Nachkommastellen) und eine Bemerkung. 0 mm ist ein gültiger Wert.
- Die Menge zählt für den Tag vor der Messung. Dieser Tag wird aus dem
  Messzeitpunkt berechnet (`Measurement.rain_day`) und nicht gespeichert.
- Schnee wird nicht erfasst.

## Aktivierung

Bei explizitem `APP_MODULES` die Liste um `rain` ergänzen und die Migration
`rain.0001_initial` anwenden. Bestehende Konten schalten das Modul danach unter
**Einstellungen → Meine Module** ein. Der Schnellzugriff **Regen erfassen**
lässt sich in der Startseitenanpassung auswählen.
