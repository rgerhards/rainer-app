# Betrieb der persönlichen Assistenz-App

## Containerbetrieb

Das Dockerfile im Repository-Stamm erstellt das Linux-Image für den Compose-Dienst `app`. Es sammelt statische Dateien beim Build. Zur Laufzeit liefert WhiteNoise sie aus. Gunicorn lauscht innerhalb des Containers auf Port 8137 und läuft mit UID und GID 10001. Der Reverse Proxy übernimmt HTTPS und ist der einzige Zugang zum Webdienst.

Die Compose-Konfiguration auf dem Zielhost lädt die Laufzeitwerte aus `/etc/rainerapp/app.env`. Die Tabelle unten beschreibt die verwendeten Einstellungen. `APP_ORIGIN` muss dem festen HTTPS-Namen entsprechen. Unter `WEBAUTHN_YUBIKEY_ROOTS` stehen die Pfade innerhalb des Containers. Die schreibgeschützt eingebundenen PEM-Dateien müssen für UID 10001 lesbar sein. PostgreSQL benötigt einen eigenen persistenten Speicher.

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
| WEBAUTHN_YUBIKEY_AAGUIDS | Explizit freigegebene AAGUIDs der eigenen Modelle, per Leerzeichen getrennt |
| WEBAUTHN_YUBIKEY_ROOTS | Absolute Pfade zu verifizierten Yubico-Attestierungswurzeln im PEM-Format, per Leerzeichen getrennt |
| PGDATABASE, PGHOST, PGPORT, PGUSER, PGPASSWORD | Libpq-Verbindungsparameter nach Bedarf |
| APP_MODULES | Aktivierte Django-Apps mit Modulregistrierung. Standard ist purchases. |
| STATIC_ROOT | Ziel für collectstatic (Standard staticfiles im Checkout) |

Passende Vertrauensanker und Modellkennungen müssen anhand der Herstellerangaben zu den tatsächlich verwendeten YubiKeys ausgewählt werden. Die Ersteinrichtung lehnt eine fehlende Vertrauenskonfiguration ab. APP_DEV=1 und APP_SQLITE sind nur für eine getrennte Entwicklungsumgebung bestimmt.

### Gmail und Import aus dem Chat

Für den [direkten Gmail-Abruf](../purchases/README.md) liegt ein stündlicher systemd-Timer bei. Der Fernet-Schlüssel RAINER_GMAIL_ENCRYPTION_KEY gehört in /etc/rainer-app/gmail.env und nur in den Importdienst. Nach OAuth-Freigabe beide Vorlagendateien installieren und rainer-gmail@BENUTZER.timer für das verbundene Konto aktivieren.

Für den Einstieg können die Netto-Anhänge auch hier im Chat gelesen werden. Das Austauschformat netto-chat-v1 enthält pro Beleg die Gmail-Nachrichtenkennung, den tatsächlichen Anhangnamen und den extrahierten Bontext mit Zeilenumbrüchen. Der Import erwartet die vollständigen Artikelzeilen, Mengen, Beträge, Summe und den Bonfuß. Eine KI-Zusammenfassung allein reicht für den Abgleich nicht aus.

    {"format":"netto-chat-v1","belege":[{"message_id":"…","filename":"Netto_Kassenbon_….pdf","text":"…"}]}

Mit manage.py import_assisted BENUTZER /privater/pfad/belege.json importieren. Ausgaben enthalten nur Zähler. Der Empfänger ist ein explizit gewähltes aktives persönliches Konto. Wiederholungen derselben Quelle werden erkannt. Der Bontext bleibt zur Prüfung erhalten. Der Chat-Import legt keine laufende KI-Verbindung an. Private Austauschdateien gehören außerhalb des Repositories.

Bei mehreren gleichnamigen Anhängen einer Nachricht gehört die jeweilige Gmail-MIME-Teilkennung in das optionale Feld part_id. Bei eindeutigen Anhangnamen bleibt dieses Feld weg.
