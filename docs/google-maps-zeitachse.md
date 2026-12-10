# Google-Maps-Zeitachse

Die Zeitachse soll die verfügbaren Standortdaten vollständig übernehmen und
einen persönlichen Bereich für die Suche nach Tagen, Aufenthalten und Wegen
bieten. Die Quelldaten bleiben eigenständig. Zeitlich passende Aufenthalte
und Wege können später auch auf Urlaubskarten erscheinen.

## Export prüfen

Unter Android führt der Weg über Einstellungen → Standort → Standortdienste →
Zeitachse → Zeitachsendaten exportieren. Google dokumentiert den Exportvorgang.
[Google Maps-Hilfe](https://support.google.com/maps/answer/6258979?co=GENIE.Platform%3DAndroid#export)

Öffentlich dokumentierte Android-Exporte enthalten eine `semanticSegments`-Liste mit
Aufenthalten, Aktivitäten, Wegpunkten und teilweise Erinnerungen. Je nach Export
kommen Rohsignale und das Standortprofil hinzu. Koordinaten und Zeitfelder in
dieser Struktur sind Beispiele aus beobachteten Exporten. Abweichungen sind bei
der tatsächlichen Datei zu prüfen.
[GPSBabel-Quellcode](https://github.com/GPSBabel/gpsbabel/blob/master/googletimeline.cc),
[Feldübersicht beobachteter Exporte](https://timelinemap.app/whats-in-the-file)

```powershell
python -m timeline.inspect_google "C:\privat\Timeline.json"
python -m unittest timeline.test_inspect_google
```

Die Vorschau gibt Prüfsumme, Dateigröße, Anzahl der Datensätze, Zeitabdeckung
und Prüfhinweise aus. Sie lässt die Datei unangetastet und arbeitet offline.
Koordinaten, Ortskennungen, Profilinhalte und Signalwerte bleiben in der Datei.
Die Vorschau lädt UTF-8-JSON bis zu 128 MiB im Arbeitsspeicher. Bei größeren
Dateien ist vor der Prüfung ein Lesen in Abschnitten vorzusehen. Ein Bericht
ohne Prüfhinweise bestätigt die geprüften Strukturen und Felder. Ob der Android-
Export die erwartete Historie abdeckt, lässt sich an der Zeitabdeckung prüfen.

## Vollständiger Import und erneute Exporte

In einer bestehenden Installation mit expliziter Modulliste `timeline` in
`APP_MODULES` ergänzen und mit dem neuen Image `python manage.py migrate --noinput`
ausführen. Im Compose-Verzeichnis läuft die Vorschau auf dem Server über
Standardeingabe. Die Quelldatei bleibt außerhalb des Repositorys.

```sh
docker compose run --rm -T app python manage.py import_google_timeline BENUTZER - < /privater/pfad/Zeitachse.json
docker compose run --rm -T app python manage.py import_google_timeline BENUTZER - --apply SHA256_AUS_DER_VORSCHAU < /privater/pfad/Zeitachse.json
```

Proxy- und Web-Uploadgrenzen spielen für diesen Aufruf keine Rolle. Das
Kommando meldet alle 10.000 verarbeiteten Quellpositionen Fortschritt und gibt
nach Abschluss einen JSON-Bericht aus. Der vollständige Originalexport wird
zusammen mit den normalisierten Daten in einer PostgreSQL-Transaktion
gespeichert. Die Vorschau liest die Datei und ihren JSON-Baum vollständig
in den Arbeitsspeicher. Datenbank, WAL und Sicherungen brauchen Platz für
Original, Indizes und Auswertungen. Beim Wiederherstellungstest das
gespeicherte Original per SHA-256 prüfen.

Für den getesteten Export mit rund 65 MB reichte das reguläre Limit von
512 MiB weder für den Importprozess noch für den PostgreSQL-Backendprozess.
Der erfolgreiche Produktivlauf nutzte einen kurzlebigen Compose-App-Container
mit 2 GiB Speicherlimit und ausgeschaltetem Traefik-Routing sowie 1,5 GiB
für den Datenbankcontainer. Auch die Sicherung benötigte mehr als 512 MiB;
deshalb wurde das Datenbanklimit dauerhaft auf 1,5 GiB RAM und 2 GiB inklusive
Swap gesetzt. Vor einem erneuten Import verfügbare Ressourcen und Backup
prüfen; insbesondere größere Dateien können andere Grenzen benötigen.

Der vorliegende Export enthält keine eindeutige Kennung für einzelne
Zeitachsenereignisse. `placeId` identifiziert einen Ort, an dem mehrere
Aufenthalte möglich sind. Der Import erkennt daher identische Inhalte
kontenbezogen über einen Hash des vollständigen kanonischen JSON-Datensatzes.
Jedes Vorkommen behält die Position in seiner Originaldatei. Dasselbe
Original wird nur einmal archiviert. Ein späterer Export ergänzt Quellen
und Datensätze und bewahrt frühere Einträge. Inhaltliche Änderungen bleiben als
weitere Fassung mit Herkunft erhalten. Einträge derselben Art mit gleichem
Zeitintervall sind in der Detailansicht untereinander verlinkt.

Der Bereich `/zeitachse/` zeigt die Daten des angemeldeten Kontos.
Die Suche unterstützt Kalenderdaten, Koordinaten, Google-Ortslabels und
Ortskennungen. Kalenderdaten verwenden den expliziten lokalen Offset des
Exports, soweit vorhanden. Der Zeitstempel im Original bleibt nachvollziehbar.
Zu den Standortpunkten gehören aufgezeichnete Pfadpunkte, Aufenthalte,
Aktivitätsendpunkte, Parkpositionen und Rohpositionen. Die Detailkarte
zeichnet aufgezeichnete Pfade als Linie und übrige Standorte als Punkte.
Bei mehr als 2.000 Punkten folgt die Karte der aktuellen Tabellenseite.
Der Browser lädt beim Öffnen der Karte Kacheln des sichtbaren Ausschnitts
von OpenStreetMap. Der Hintergrund lässt sich auf der Karte ausschalten.
Die interne Abfrage
`timeline.queries.locations_for_period(owner, first_day, last_day)` stellt
Aufenthalte und Wege für einen bekannten Zeitraum mit kompletten Punkten in
Quellreihenfolge bereit.

## Späterer Upload in der App

Für einen Upload durch den Kontoinhaber braucht der Zeitachsenbereich einen
privaten temporären Dateibereich und eine Übertragung in Teilstücken unterhalb
der Proxygrenze. Ein Hintergrundprozess kann nach Abschluss die Prüfsumme und
Importvorschau ermitteln. Die App zeigt die Vorschau und startet erst nach
Bestätigung den Import für genau diese Datei und dieses Konto. Fortschritt und
Abschluss lassen sich unabhängig vom Upload abrufen. Bis dahin läuft auch der
wiederholte Import über das serverseitige Kommando.
