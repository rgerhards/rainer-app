# Betrieb der persönlichen Assistenz-App

Für laufende Releases auf grfcloud gilt die [Anleitung für lokale Testbench, Merge und Deployment](RELEASE.md).
Die folgenden manuellen Angaben beschreiben die Einrichtung.

## Containerbetrieb

Das Dockerfile im Repository-Stamm erstellt das Linux-Image für den Compose-Dienst `app`. Es sammelt statische Dateien beim Build. Zur Laufzeit liefert WhiteNoise sie aus. Gunicorn lauscht innerhalb des Containers auf Port 8137 und läuft mit UID und GID 10001. Der Reverse Proxy übernimmt HTTPS und ist der einzige Zugang zum Webdienst.

Die Compose-Konfiguration auf dem Zielhost lädt die Laufzeitwerte aus `/etc/rainerapp/app.env`. Die Tabelle unten beschreibt die verwendeten Einstellungen. `APP_ORIGIN` muss dem festen HTTPS-Namen entsprechen. PostgreSQL benötigt einen eigenen persistenten Speicher.

Nachdem PostgreSQL läuft, im Verzeichnis der Compose-Konfiguration die Migrationen und den Deployment-Check mit dem Anwendungsimage ausführen. Anschließend den Webdienst starten und die HTTPS-Anmeldeseite über seinen regulären Namen prüfen.

```sh
docker compose run --rm app python manage.py migrate --noinput
docker compose run --rm app python manage.py check --deploy
docker compose up -d app
```

Zur Ersteinrichtung `BENUTZER` durch die persönliche User-ID ersetzen und beide Befehle in einer geschützten Konsole ausführen.

```sh
docker compose run --rm app python manage.py bootstrap_account BENUTZER
docker compose run --rm app python manage.py bootstrap_account not-admin
```

Aus Gmail im Chat extrahierte Belege lassen sich als `netto-chat-v1` über die Standardeingabe importieren. Das Format ist im Abschnitt „Gmail und Import aus dem Chat“ beschrieben.

```sh
docker compose run --rm -T app python manage.py import_assisted BENUTZER /dev/stdin < /privater/pfad/belege.json
```

Der Textimport funktioniert ohne PDF-Konverter. PDF-Uploads und der direkte Gmail-Abruf benötigen zusätzlich funktionierende, verschachtelte Namespaces für den vorhandenen bubblewrap-Sandboxaufruf. Die Compose-Konfiguration lässt die üblichen Container-Beschränkungen dafür bestehen. Das Image bringt die Werkzeuge mit. Direkte PDF-Verarbeitung und Gmail-Abruf benötigen vor Freigabe einen vollständigen PDF-Test unter dem vorgesehenen Containerprofil.

PostgreSQL-Daten und Laufzeitgeheimnisse gemeinsam sicherbar und getrennt vom Image aufbewahren. Für Wiederherstellungen gelten die Hinweise im nächsten Abschnitt.

### Urlaubshistorie importieren

Nach der Migration kann eine UTF-8-Urlaubschronik für ein persönliches Konto eingelesen werden. Die Vorschau gibt Prüfsumme, Bytezahl, abgedeckte Quellzeilen und Zahl der Vorschläge aus. Mit `--apply` werden der vollständige Originaltext und die zugeordneten Vorschläge gemeinsam gespeichert. Ein erneuter Import derselben Datei legt keine weiteren Einträge an und erhält manuelle Korrekturen.

```sh
docker compose run --rm -T app python manage.py import_vacation_history BENUTZER - < /privater/pfad/urlaubschronik.txt
docker compose run --rm -T app python manage.py import_vacation_history BENUTZER - --apply < /privater/pfad/urlaubschronik.txt
```

Unter „Urlaubshistorie“ öffnet ein Klick auf einen Vorschlag seine Reiseangaben und den zugehörigen Quellabschnitt. Dort lassen sich die Angaben korrigieren und als bestätigt, Dublette oder reine Notiz speichern. Enthält der Abschnitt mehrere Reisen, kann man weitere Einträge mit demselben Quellbezug erfassen. Die vollständige Quelldatei bleibt im persönlichen Konto abrufbar. Private Quelldateien außerhalb des Repositories ablegen.

Die App speichert die statische Urlaubsweltkarte pro Konto in PostgreSQL. Die Übersicht
ersetzt das Bild, sobald sich ihre Datengrundlage beim nächsten Aufruf geändert hat.
Beim Ausrollen oder nach einem größeren Datenimport lässt sich die Karte gezielt
vorab erzeugen. Die Ausgabe enthält nur Anzahlen.

```sh
docker compose run --rm -T app python manage.py refresh_vacation_world_map BENUTZER
```

### Aufgaben und Erinnerungen aktivieren

Bei explizitem `APP_MODULES` die bestehende Liste um `tasks` ergänzen.
Die Android-Kopplung verwendet zusätzlich `lunch`. Die Migration
`tasks.0001_initial` legt zwei Tabellen an. Für die Aktivierung den
[Modulwechsel](../docs/aufgaben.md#einführung-und-nächste-iteration)
und [Releaseablauf](RELEASE.md) beachten.

Der [Sprachdienst auf rg-ws](voice-service/README.md) läuft auf 172.19.2.4 im Container `rainer-voice-pilot`. Für ihn gilt ein eigener Build- und Releaseablauf.

### Wasserverbrauch aktivieren

Import der bisherigen Ablesungen und Aktivierung stehen in der
[Modulbeschreibung](../water/README.md).

### Regenerfassung aktivieren

Umfang und Aktivierung stehen in der [Modulbeschreibung](../rain/README.md).

### Outdooractive-Tracks importieren

Für den Produktivbetrieb `tracks` zur bestehenden Liste in `APP_MODULES` hinzufügen und darauf achten, dass auch `vacations` enthalten ist. Anschließend die Migrationen anwenden. Das Importkommando prüft ein Verzeichnis oder ein unkomprimiertes TAR mit `manifest.json` und allen `<id>.gpx` direkt auf der obersten Ebene. Das JSON enthält `count` und eine Liste `tracks` mit `id`, `sha256`, `bytes` und `trackpoints` pro Datei.

```sh
docker compose run --rm -T app python manage.py import_outdooractive_tracks BENUTZER - < /privater/pfad/outdooractive.tar
docker compose run --rm -T app python manage.py import_outdooractive_tracks BENUTZER - --apply < /privater/pfad/outdooractive.tar
```

Die Vorschau prüft die vollständige Zuordnung, Dateigrößen, Prüfsummen, Punktzahlen und Konflikte mit vorhandenen Quellen. `--apply` speichert einen kompletten Import in einer Transaktion. Derselbe Export lässt sich erneut einlesen und erhält vorhandene Daten und Urlaubszuordnungen. Eine geänderte Datei unter einer bestehenden Quell-ID bricht den Import mit einem Konflikt ab.

Nach einem Track- oder Reiseimport kann ein Datumsabgleich für das Konto ausgeführt werden. Die Vorschau zählt die geplanten Änderungen. `--apply` speichert eindeutige Treffer als vorläufige Zuordnungen. Ist nur der Reisebeginn bekannt, berücksichtigt der Abgleich diesen Kalendertag. Die Aufzeichnungen erscheinen einzeln unter „Reise prüfen“. Dort lässt sich ihre Zuordnung bestätigen oder ändern. Bei erneutem Abgleich haben manuelle Entscheidungen Vorrang.

```sh
docker compose run --rm -T app python manage.py assign_track_vacations BENUTZER
docker compose run --rm -T app python manage.py assign_track_vacations BENUTZER --apply
```

Die PostgreSQL-Datenbank enthält die GPX-Originale und die abgeleiteten Koordinaten und Kennzahlen. Für Import und Sicherungen den privaten Charakter der Bewegungsdaten berücksichtigen. Beim ersten Bestand von rund 150 MB GPX kommen Auswertungen und PostgreSQL-Transaktionsprotokolle hinzu. Für TAR über Standardeingabe benötigt der Container zudem temporären Speicher in TAR-Größe. Datenbank und verschlüsselte Sicherungen entsprechend dimensionieren und den Wiederherstellungstest um den Download eines GPX-Originals mit Prüfsummenvergleich ergänzen.

Die Karten für Tracks, Urlaubsorte und Zeitachsenpunkte verwenden lokal ausgeliefertes Leaflet. Der Browser lädt beim Öffnen die Kacheln des sichtbaren Ausschnitts von OpenStreetMap. Dabei gehen die IP-Adresse und das sichtbare Kartengebiet an OpenStreetMap. Auf jeder Karte lässt sich der Hintergrund für die geöffnete Seite ausschalten. Strecken und Punkte bleiben dabei sichtbar. [Leaflet 1.9.4](https://leafletjs.com/download.html), [OpenStreetMap-Kachelrichtlinie](https://operations.osmfoundation.org/policies/tiles/)

## Betrieb mit systemd auf einer Linux-VM

Die Anwendung erwartet einen festen internen HTTPS-Namen, eine PostgreSQL-Datenbank und einen Reverse Proxy. Der Proxy muss X-Forwarded-Proto selbst setzen, den Hostnamen weitergeben, die Uploadgröße begrenzen (z. B. 11 MiB) und ausschließlich auf den lokalen Webprozess weiterleiten. Alle Browser müssen der Zertifizierungsstelle vertrauen. Ein späterer Wechsel des WebAuthn-Domainnamens erfordert die erneute Registrierung der Schlüssel.

1. Anwendung nach /opt/rainer-app legen und dort mit Python 3.12 eine venv unter .venv erstellen. Abhängigkeiten mit .venv/bin/pip install -r requirements.txt installieren. Für den PDF-Parser benötigt die VM poppler-utils, util-linux und bubblewrap mit nutzbaren unprivilegierten Benutzer-Namespaces.
2. Eigenen Betriebssystembenutzer und PostgreSQL-Rolle rainer-app mit Zugriff auf die eigene Datenbank anlegen. Der Datenbanknutzer benötigt für Migrationen DDL-Rechte in seinem Anwendungsschema. Unter dem Standardnamen rainer_app lässt sich die Datenbank über den lokalen Unix-Socket mit Peer-Authentifizierung betreiben.
3. Konfiguration unter /etc/rainer-app/app.env für den Dienst bereitstellen. Geheimnisse und OAuth-Clientdateien getrennt vom Checkout mit beschränkten Zugriffsrechten verwahren.
4. Mit derselben Konfiguration manage.py migrate, manage.py collectstatic --noinput und manage.py check --deploy ausführen. Zum Starten ist eine systemd-Unit beigefügt. Gunicorn bindet sich ausschließlich an den Loopback-Adapter. Der Proxy terminiert HTTPS.
5. Über die vertrauenswürdige VM-Konsole `manage.py bootstrap_account <user-id>` und `manage.py bootstrap_account not-admin` getrennt ausführen. Das ausgegebene Initialpasswort bei der Erstanmeldung über HTTPS in das Passwortfeld eingeben und das Feld für den App-Code leer lassen. Den Not-Admin mit zwei unabhängig gelagerten Geräten einrichten. Erneutes Bootstrap eines bereits eingerichteten Kontos sperrt dessen laufenden Zugang. Verwende den neuen Einmalcode in diesem Fall unter „Konto einrichten“.
6. Zuerst PDF-Import und Wiederherstellung an einem Testkonto prüfen, dann die Gmail-Verbindung für den persönlichen Benutzer autorisieren und den wiederkehrenden Abruf einrichten. Datenbank, Fernet-Schlüssel und OAuth-Konfiguration gemeinsam sichern. Eine Rücksicherung enthält frühere Sitzungen und Faktoren. Vor erneuter Freigabe Sitzungen löschen und zwischenzeitlich gesperrte Faktoren und Konten erneut sperren.

| Konfiguration | Wert |
| --- | --- |
| APP_ORIGIN | Fester HTTPS-Origin, beispielsweise https://assistenz.home.arpa |
| APP_TRUST_PROXY | 1 für den exklusiven, korrekt konfigurierten lokalen Reverse Proxy |
| DJANGO_SECRET_KEY | Eigenes kryptografisch zufälliges Geheimnis, mindestens 50 Zeichen |
| AUTH_FERNET_KEYS | Mit cryptography.fernet.Fernet.generate_key() erzeugte Schlüssel, bei Rotation aktueller zuerst, per Leerzeichen getrennt |
| PGDATABASE, PGHOST, PGPORT, PGUSER, PGPASSWORD | Libpq-Verbindungsparameter nach Bedarf |
| APP_MODULES | Aktivierte Django-Apps mit Modulregistrierung. Standard ist `purchases lunch vacations tracks timeline investments tasks water rain`. Bei einer expliziten Liste `timeline` für die [Google-Maps-Zeitachse](../docs/google-maps-zeitachse.md) und `investments` für die [Geldanlagen](../investments/README.md) hinzufügen. `tracks` setzt `vacations` voraus. |
| RAIN_SYNC_* | Übertragung von Regen und Schnee zur Wetterseite, standardmäßig aus. Siehe [Regen](../rain/README.md#übertragung-zur-wetterseite). |
| ENTSOE_API_TOKEN | Optionales REST-API-Token für die Stromtabelle auf der Startseite. |
| STATIC_ROOT | Ziel für collectstatic (Standard staticfiles im Checkout) |

Der optionale Esri-API-Schlüssel für hochauflösende Luftbilder ist keine Umgebungsvariable. Er wird in der App unter „Einstellungen“ eingetragen und unverschlüsselt in der Datenbank (`core_appconfiguration`) gespeichert, weil er ohnehin in den Kachel-Adressen im Browser steht. Ohne Schlüssel zeigt die Checkbox „Luftbild“ das freie Sentinel-2-Bild von EOX.

Persönliche Konten können die Ersteinrichtung mit Passwort, bestätigtem TOTP und gesicherten Wiederherstellungscodes abschließen. Externe FIDO2-Schlüssel mit Benutzerverifikation und gerätegebundenen Passkeys lassen sich auch später hinzufügen. APP_DEV=1 und APP_SQLITE sind nur für eine getrennte Entwicklungsumgebung bestimmt.

### Lokale Esri-Schätzung

Bei aktivem Schlüssel zählt die App die von Leaflet gestarteten Esri-Kacheln
einschließlich Cachetreffern und abgebrochenen Abrufen. Sie meldet nur gebündelte
Anzahlen und speichert je Berliner Kalendertag eine Summe für die gesamte App.
Beim Verlassen der Seite können Meldungen verloren gehen. Es gibt keinen
rückwirkenden Import. Der Schlüsselwechsel setzt die Summe nicht zurück.
Für dieses Konto gelten der 23. als Periodenbeginn und laut
[Esri-Preisliste](https://location.arcgis.com/pricing/#mapping) zwei Millionen
freie Kacheln (Konstanten in `core/esri.py`). Die Hinweise bei 80 und 95 Prozent
erscheinen in den Einstellungen. Maßgeblich ist die [Esri-Statistik](https://location.arcgis.com/usage/#basemap-tiles).
Beim Schlüsselwechsel das Ablaufdatum in den Einstellungen nachführen.

### Stromdaten von ENTSO-E

Die Webprozesse lesen ausschließlich die gespeicherten Energiesnapshots. Nach `manage.py migrate` muss ein separater Dienst mit derselben Anwendung und Datenbankverbindung `python manage.py refresh_energy --watch` ausführen; er aktualisiert Strom und Gas im Hintergrund. Für die Erstbefüllung kann `python manage.py refresh_energy` einmalig ausgeführt werden. Ohne laufenden Dienst erscheinen zunächst keine Werte und vorhandene Werte altern. Der Dienst benötigt Zugriff auf die Datenbank und HTTPS ins Internet; er benötigt weder eingehende Ports noch Proxy-Routen. Beispiel für den zusätzlichen Compose-Dienst auf grfcloud:

```yaml
energy-refresh:
  image: local/rainer-app:${RAINER_APP_VERSION:?Set RAINER_APP_VERSION}
  command: [python, manage.py, refresh_energy, --watch]
  restart: unless-stopped
  env_file: [/etc/rainerapp/app.env]
  environment: {PGHOST: db}
  depends_on:
    db: {condition: service_healthy}
  networks: [database, edge_proxy]
  labels:
    traefik.enable: "false"
```

Die Stromtabelle zeigt die zuletzt veröffentlichte Netzlast und Erzeugung je Energieträger für Deutschland in MW. Der für das aktuelle Lieferintervall geltende Day-ahead-Preis bezieht sich auf die gemeinsame Gebotszone Deutschland–Luxemburg und wird in €/MWh angezeigt. Die Tabelle nennt den Zeitraum jeder Kennzahl. Last- und Erzeugungswerte können nach Veröffentlichung korrigiert werden.

Für den Abruf den [REST-API-Zugang bei ENTSO-E freischalten](https://transparencyplatform.zendesk.com/hc/en-us/articles/12845911031188-How-to-get-security-token) und das Token als `ENTSOE_API_TOKEN` in der geschützten Laufzeitumgebung des Webdiensts hinterlegen. Der HTTP-Abruf erfolgt serverseitig über HTTPS zu `web-api.tp.entsoe.eu`. Nach Änderung der Laufzeitumgebung den Dienst mit der neuen Konfiguration starten.

### Gasspeicherfüllstand

Für den direkten Datenabruf einen kostenlosen [GIE-AGSI-API-Schlüssel](https://agsi.gie.eu/account) registrieren und im geschützten Laufzeitprofil des Webdienstes als `AGSI_API_KEY` setzen. Der Dienst benötigt HTTPS-Zugang zu `agsi.gie.eu` und `www.bundesnetzagentur.de`. Die Startseite zieht frische Werte von GIE AGSI vor. Ohne Schlüssel oder bei fehlenden direkten Daten greift die App auf den öffentlichen Export der Bundesnetzagentur zurück. Datum und Quelle stehen am Messwert.

### Gmail und Import aus dem Chat

Für den [direkten Gmail-Abruf](../purchases/README.md) liegt ein stündlicher systemd-Timer bei. Der Fernet-Schlüssel RAINER_GMAIL_ENCRYPTION_KEY gehört in /etc/rainer-app/gmail.env und nur in den Importdienst. Nach OAuth-Freigabe beide Vorlagendateien installieren und rainer-gmail@BENUTZER.timer für das verbundene Konto aktivieren.

Für den Einstieg können die Netto-Anhänge auch hier im Chat gelesen werden. Das Austauschformat netto-chat-v1 enthält pro Beleg die Gmail-Nachrichtenkennung, den tatsächlichen Anhangnamen und den extrahierten Bontext mit Zeilenumbrüchen. Der Import erwartet die vollständigen Artikelzeilen, Mengen, Beträge, Summe und den Bonfuß. Eine KI-Zusammenfassung allein reicht für den Abgleich nicht aus.

    {"format":"netto-chat-v1","belege":[{"message_id":"…","filename":"Netto_Kassenbon_….pdf","text":"…"}]}

Mit manage.py import_assisted BENUTZER /privater/pfad/belege.json importieren. Ausgaben enthalten nur Zähler. Der Empfänger ist ein explizit gewähltes aktives persönliches Konto. Wiederholungen derselben Quelle werden erkannt. Der Bontext bleibt zur Prüfung erhalten. Der Chat-Import legt keine laufende KI-Verbindung an. Private Austauschdateien gehören außerhalb des Repositories.

Bei mehreren gleichnamigen Anhängen einer Nachricht gehört die jeweilige Gmail-MIME-Teilkennung in das optionale Feld part_id. Bei eindeutigen Anhangnamen bleibt dieses Feld weg.

PAYBACK-Meldungen separat als `payback-chat-v1` über denselben Chat-Import oder `import_assisted` einlesen. Nur die beiden Tabellenzellen mit dem Endstand aus dem HTML-Teil übernehmen. Die Empfangszeit stammt aus Gmail (`internalDate`, in ISO 8601 mit Zeitzone umwandeln). Absender und Nachrichtenkennung direkt im Postfach prüfen. Das JSON selbst belegt die Herkunft nicht.

    {"format":"payback-chat-v1","meldungen":[{"message_id":"abc123","gmail_from":"service@payback.de","received_at":"2026-12-29T10:08:11Z","html":"<td>Dein °Punktestand beträgt jetzt:</td><td>10&nbsp;°P</td>"}]}

Pro Konto und Nachrichtenkennung bleiben nur Empfangszeit, Punktestand und Kennung gespeichert. Identische Wiederholungen sind möglich. Bei widersprüchlichen Daten dieselbe Nachricht im Postfach prüfen. Unter „Einkäufe“ gilt der jüngste Stand aus Chat und direktem Gmail-Abruf. Bei gleicher Zeit hat Gmail Vorrang.

## Archiv für Hinweise

Nach der Migration von tasks mit dem ersten Archiv-Release
`deploy/rainer-notification-archive.service` und `deploy/rainer-notification-archive.timer`
unter `/etc/systemd/system/` installieren, `systemctl daemon-reload` und
`systemctl enable --now rainer-notification-archive.timer` ausführen.
Mit `systemctl list-timers rainer-notification-archive.timer` prüfen.
Der Timer löscht stündlich mit `manage.py purge_notification_archive`
ausschließlich seit mindestens 90 Tagen archivierte Hinweise ohne Aufgabe.
Während einer Auslieferung entfällt der jeweilige Lauf. Die Anzeige endet
unabhängig vom Timer nach 90 Tagen.
