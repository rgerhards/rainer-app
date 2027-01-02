# Regen

Erfassung von Regenmenge und Schnee je Konto, von Hand gemessen, in der
Datenbank der App. Die Übertragung zur Wetterseite ist vorbereitet und
ausgeschaltet.

- Gespeichert werden Zeitpunkt der Messung, Menge in mm (0 bis 500, bis zu zwei
  Nachkommastellen), Schneehöhe in cm, „Schnee liegt“ und eine Bemerkung mit bis
  zu 2000 Zeichen. 0 mm ist ein gültiger Wert. Eine Schneehöhe über 0 setzt
  „Schnee liegt“.
- Die Menge zählt für den Tag vor der Messung. Dieser Tag wird aus dem
  Messzeitpunkt berechnet (`Measurement.rain_day`) und nicht gespeichert.
  Schneehöhe und Schneedecke zählen für den Tag der Messung. Die Wetterseite
  ordnet beides genauso zu.
- Die Balken zeigen die letzten sieben abgeschlossenen Kalendertage. Mehrere
  Messungen für denselben Regentag werden addiert. Ein Strich bedeutet, dass
  keine Messung vorliegt.
- Auf **Heute** stehen die Tagesmengen im Bewegungskalender unter der Strecke.
  Am Wochenanfang erscheinen Werte für gestern und vorgestern aus der
  Vorwoche in einer zusätzlichen Zeile.
- Neuschnee gibt es nur in Altdaten vor Juli 2023. Das Feld erscheint nur bei
  Messungen, die einen solchen Wert haben.

## Aktivierung

Bei explizitem `APP_MODULES` die Liste um `rain` ergänzen und die Migrationen
anwenden. Bestehende Konten schalten das Modul danach unter
**Einstellungen → Meine Module** ein. Der Schnellzugriff **Regen erfassen**
lässt sich in der Startseitenanpassung auswählen.

## Alte Messungen importieren

`import_rain` liest einen mysqldump von `wetter.regen_manuell`, ohne SQL
auszuführen. Ohne `--apply` nennt es nur Anzahlen, Zeitraum und mögliche
Überschneidungen. Der Dump ist privat und gehört nicht ins Repository.

```sh
docker compose run --rm -T app python manage.py import_rain BENUTZER - < /privater/pfad/regen.sql
docker compose run --rm -T app python manage.py import_rain BENUTZER - --apply < /privater/pfad/regen.sql
```

- Bis Juni 2023 stand in `schnee_cm` der Neuschnee und in `liegt_schnee` die
  Schneehöhe, ab Juli 2023 die Schneehöhe und ein Kennzeichen. Der Import
  übersetzt beides.
- Ein neuerer Dump lässt sich erneut einlesen. Korrigierte Werte aus phpMyAdmin
  kommen mit. In der App geänderte oder gelöschte Messungen behalten ihren Stand.
  Zuordnung ist `zeit_messung`: Eine dort geänderte Uhrzeit ergibt eine zweite
  Messung. Die Vorschau nennt solche Tage, die alte Messung dann in der App löschen.
- Nicht lesbare Zeilen oder eine eigene Messung zum selben Zeitpunkt brechen den
  Import ohne Änderung ab. Im neuen Dump fehlende Zeilen werden nur gezählt.

## Übertragung zur Wetterseite

Schnittstelle: `apps/wetter/deploy/annahme.md` in `rgerhards/rainer-gerhards.de`.
Der Dienst `refresh_energy --watch` sendet nach jedem Durchlauf, also etwa alle
fünf Minuten. Von Hand geht es mit `python manage.py sync_rain`.

| Variable | Bedeutung |
| --- | --- |
| `RAIN_SYNC_ENABLED` | Nur `1` schaltet die Übertragung ein. Standard: aus |
| `RAIN_SYNC_USER` | Anmeldename des einen Kontos, das sendet |
| `RAIN_SYNC_URL` | HTTPS-Adresse der Annahmestelle einschließlich `/v1/regen` |
| `RAIN_SYNC_TOKEN` | Schlüssel des Absenders |
| `RAIN_SYNC_CERT`, `RAIN_SYNC_KEY` | Pfade zu Client-Zertifikat und Schlüssel im Container, lesbar für Benutzer 10001 |

Alle Variablen im Webdienst und im Dienst `refresh_energy` setzen. Der Webdienst
zeigt damit den Stand unter **Regen** an. Der sendende Dienst braucht zusätzlich
die Zertifikatsdateien und Zugang ins Internet.

Ist die Übertragung ein, werden auch die Bemerkungen gesendet.

- Jede Messung hat eine feste Kennung und eine Version, die bei jeder Änderung
  steigt. Nach dem Löschen bleibt eine Löschmarke ohne Bemerkung, bis der Server
  sie bestätigt. Nie gesendete eigene Messungen verschwinden sofort.
- Importierte Messungen gehen erst nach einer Änderung oder Löschung an den
  Server. Ihre Löschmarke bleibt dauerhaft, damit ein erneuter Import sie nicht
  zurückholt.
- Verbindungsfehler und vorübergehende Antworten wiederholt der nächste
  Durchlauf. Abgelehnte Messungen und ein verweigerter Zugang stehen unter
  **Regen** und werden nicht wiederholt. Nach behobener Ursache
  `python manage.py sync_rain --retry` ausführen.
- Für Messungen vor dem 1.7.2023 sendet die App die Schneefelder in der alten
  Bedeutung aus `regen_manuell`, so liest sie auch die Wetterseite. „Schnee
  liegt“ ohne Höhe gibt es dort nicht, das Formular verlangt dann eine Höhe.

### Umstellung

1. Server laut `annahme.md` einrichten, Variablen setzen, Übertragung testen.
   Ohne Stichtag zeigt die Wetterseite weiter nur `regen_manuell`.
2. Nach dem letzten Eintrag in phpMyAdmin frischen Dump ziehen und importieren.
3. `WETTER_REGEN_APP_AB` auf einen Tag nach der letzten importierten Messung
   setzen. Importierte Messungen ab dem Stichtag fehlen sonst auf der
   Wetterseite, weil die App sie unverändert nicht sendet.
   Umgekehrt zeigt die Wetterseite keine neuen App-Messungen von vor dem Stichtag.
