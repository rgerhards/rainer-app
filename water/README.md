# Wasserverbrauch

Unter „Wasserzähler“ stehen die Geräte mit Wechselzeitpunkt, offiziellen
Ständen und privaten Belegfotos. Die Ablesungen behalten ihre eigene Genauigkeit.
Ab dem Einbauzeitpunkt gehört eine Ablesung zum neuen Gerät. Beim Wechsel
beginnt eine neue Messreihe. Über diese Grenze wird keine Differenz gebildet.

Zur Ersteinrichtung liest `python manage.py set_water_meters` JSON von stdin.
`account` nennt das Konto, `meters` enthält je Gerät `number`, optional
`manufacturer`, `model`, `installed_at`, `removed_at` (ISO mit UTC-Offset),
`initial_value`, `final_value`, `source`, `note` und `photo_jpeg_base64`.
Erst `--apply` speichert Stammdaten und ordnet passende Bestandsablesungen zu.
Bei weiteren Geräten die Zeiträume vorab abstimmen. Abweichende bestehende
Stammdaten werden nicht überschrieben.

„Verbrauchsspitzen kappen“ ist standardmäßig eingeschaltet. Der Browser
merkt sich die Auswahl je Konto über Zeitraumwechsel und Neustarts hinweg.
Bei gesperrtem Browserspeicher gilt die Auswahl nur für die aktuelle Seite.
Die Kappung begrenzt nur die Grafik auf das Doppelte des
unteren Medians positiver Balken, auf volle Liter aufgerundet. Ein Dreieck
kennzeichnet gekappte Balken. Die Detailanzeige behält den vollen Wert.

## Vergleichsstand ab Android 0.7.11

Vor der Aufnahme, in der integrierten Kamera und beim Prüfen des Fotos
steht die letzte Ablesung des lokalen Vortags für denselben Zähler.
Die externe Systemkamera hat eine eigene Oberfläche. Der reguläre Abgleich,
der Aufruf der Ablesung und das Bestätigen aktualisieren einen einzelnen
verschlüsselt gespeicherten Stand. Offline wird dieser mit Datum angezeigt.
Nur ein Wert von gestern heißt „Vortag“. Fotoerkennung und Bestätigung
benötigen weiterhin Heimnetz oder VPN.

## Ablesefotos ab Android 0.7.9

Zuerst den Server mit der Migration `water.0003_waterphoto` aktualisieren.
Unter **Wasserzähler ablesen → Einstellungen** lässt sich das Fotolicht
voreinstellen. Die App schaltet es standardmäßig ein, sofern verfügbar.
Eine gespeicherte Auswahl bleibt auf diesem Gerät erhalten.
In der Vorschau lässt sich das Licht auch für einzelne Aufnahmen
umschalten. Die Systemkamera dient bei Kamerafehlern als Ersatz.

Den ganzen Zähler möglichst gerade aus etwa 50 cm fotografieren. Die App
sendet das JPEG über Heimnetz oder VPN an den eigenen Server. Bis 8 MiB
bleibt das Kamerabild unverändert, größere Dateien werden verkleinert.
Nach einem Übertragungsfehler die Ansicht offen lassen und erneut senden.
Die Aufnahme-ID verhindert doppelte Ablage bei wiederholtem Senden.

Die Erkennung sucht ein iPERL-Display mit sechs großen und drei kleinen
Stellen und drei führenden Nullen. Die App zeigt einen Vorschlag oder
ein leeres Eingabefeld. Den Stand in m³ prüfen, bei Bedarf korrigieren
und ausdrücklich speichern. Die Bestätigung in der App gilt 24 Stunden.
Als Zeitpunkt zählt der erste Eingang des Fotos auf dem Server.

Unter **Wasserverbrauch → Ablesefotos** sind auch nicht erkannte Aufnahmen
abrufbar. Die Eingabe lässt sich dort später abschließen. Fotos bleiben
bis zur Löschung in der Datenbank und gehen in die Datensicherung ein.
Das Löschen eines Fotos erhält die Ablesung. Das Löschen einer Ablesung
lässt ihr Foto wieder offen.

Ablesungen des Wasserzählers je Konto und Tagesverbrauch.
Ersetzt die Tabelle `rainerdb.wasser` und die Auswertung `tools/wasser.php`.

## Rechenweg

- Der Verbrauch wird nicht gespeichert, sondern aus den Zählerständen berechnet
  (`stats.py`). Die Differenz zur vorigen Ablesung zählt am Tag der Ablesung.
- Fehlen dazwischen Tage, verteilt sich die Differenz gleichmäßig auf alle Tage
  seit der vorigen Ablesung. Diese Balken sind heller. `wasser.php` rechnete alles
  dem Tag der späteren Ablesung zu.
- Fällt der Zählerstand, bleibt der Verbrauch dieser Tage unbekannt und die Linie
  ist unterbrochen. `wasser.php` nahm den neuen Stand als Verbrauch.
- Pool, Zisterne und Gießen sind Schalter für Zusatzverbraucher, die am Tag der
  Ablesung oder am Vortag aktiv waren. Sie erklären hohe Werte und gehen nicht in
  die Berechnung ein.
- Der Zählerstand gilt als m³. Die Linie zeigt den Zählerstand selbst.
- Standard sind 180 Tage bis zur letzten Ablesung.

Bei der Eingabe fragt die App nach, wenn der Stand nicht zwischen die benachbarten
Ablesungen passt.

## Ablesungen importieren

`import_water` liest einen mysqldump, ohne SQL auszuführen. Ohne `--apply` nennt
es nur Zeilenzahl, Zeitraum, neue und abweichende Zeilen sowie Rückgänge des
Zählerstands. Ortszeiten gelten als Europe/Berlin. Derselbe Dump lässt sich erneut
einlesen. Weichen vorhandene Ablesungen ab, bricht der Import ohne Änderung ab;
`--overwrite` übernimmt dann die Werte aus dem Dump. Der Dump ist privat und
gehört nicht ins Repository.

```sh
docker compose run --rm -T app python manage.py import_water BENUTZER - < /privater/pfad/wasser.sql
docker compose run --rm -T app python manage.py import_water BENUTZER - --apply < /privater/pfad/wasser.sql
```

Vor der Umstellung einen frischen Dump ziehen und die Zeilenzahl mit
`SELECT COUNT(*) FROM wasser` vergleichen.

## Aktivierung

Bei explizitem `APP_MODULES` die Liste um `water` ergänzen und die Migration
`water.0001_initial` anwenden.

## Fotos und Zusatzverbrauch ab 0.7.10

Vor dem Speichern lassen sich Pool, Zisterne und Gießen gemeinsam markieren und
eine Bemerkung mit bis zu 2000 Zeichen eintragen. Markierungen erklären die
Abweichung, lassen Verbrauch und Belegschutz jedoch unverändert.

Der bestehende Dienst `refresh_energy --watch` prüft am ersten Durchlauf jedes
Ortsdatums und bei Neustart die Fotos. Vorschau ohne Löschung über
`python manage.py cleanup_water_photos`, manuell anwenden mit `--apply`.
Die Regeln gelten je Konto und nutzen das lokale Aufnahmedatum.

- Offene Aufnahmen 30 Tage, bestätigte 90 Tage.
- Letztes bestätigtes Foto je Monat und Zähler sowie auffällige Tage fünf Jahre.
  Ab sieben Vergleichstagen gilt mindestens das Dreifache des Medians der
  vorherigen 30 Kalendertage und mindestens 500 Liter darüber als auffällig.
- Bestätigte Fotos am Ein- oder Ausbautag und geschützte Beweisfotos bleiben.
  Unter Ablesefotos lässt sich der Schutz setzen oder aufheben.
- Bis zu 100 weitere Originale dienen höchstens zwei Jahre als lokaler
  Trainingscache. Die Auswahl bevorzugt verschiedene Tage, Korrekturen und
  fehlgeschlagene Erkennungen. Unbestätigte Vorschläge sind keine Zielwerte.
  Kein Export, keine Bildkopien und kein automatisches Anlernen.
- Ablesungen und Zählerstammdaten bleiben erhalten. Frühere Sicherungen
  folgen ihrem eigenen Aufbewahrungszyklus.
