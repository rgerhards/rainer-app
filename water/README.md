# Wasserverbrauch

Ablesungen des Wasserzählers je Konto, Tagesverbrauch und Tagesmitteltemperatur.
Ersetzt die Tabelle `rainerdb.wasser` und die Auswertung `tools/wasser.php`.

## Rechenweg

- Der Verbrauch wird nicht gespeichert, sondern aus den Zählerständen berechnet
  (`stats.py`). Die Differenz zur vorigen Ablesung zählt am Tag der Ablesung.
- Fehlen dazwischen Tage, verteilt sich die Differenz gleichmäßig auf alle Tage
  seit der vorigen Ablesung. Diese Balken sind heller. `wasser.php` rechnete alles
  dem Tag der späteren Ablesung zu.
- Fällt der Zählerstand, bleibt der Verbrauch dieser Tage unbekannt und die Linie
  ist unterbrochen. `wasser.php` nahm den neuen Stand als Verbrauch.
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

## Temperaturen

`sync_daily_temperatures` holt Tagesmittel aus der öffentlichen Wetter-API, zuerst
ab der ersten Ablesung (oder `--from JJJJ-MM-TT`), danach ab dem letzten gespeicherten
Tag mit sieben Tagen Überlappung. Nach dem Import älterer Ablesungen lädt der
nächste Lauf auch die Temperaturen davor. Der laufende Tag fehlt, bis er abgeschlossen ist.

Für den täglichen Abruf die beiden `deploy/rainerapp-temperatures.*` nach
`/etc/systemd/system/` installieren, dann `systemctl daemon-reload` und
`systemctl enable --now rainerapp-temperatures.timer`. Vor einem Rollback auf
Versionen ohne dieses Modul den Timer mit
`systemctl disable --now rainerapp-temperatures.timer` anhalten.

Ersatzweise liest `import_daily_temperatures` einen Dump von `wetter.std_daily`:

```sh
docker compose run --rm -T app python manage.py import_daily_temperatures - --apply < /privater/pfad/std_daily.sql
```

## Aktivierung

Bei explizitem `APP_MODULES` die Liste um `water` ergänzen und die Migration
`water.0001_initial` anwenden. Bevor die App einziger Ort der Ablesungen wird,
muss ihre Datenbank regelmäßig gesichert werden. Die Dumps beim Ausliefern liegen
auf demselben Host und entstehen nur bei einem Release.
