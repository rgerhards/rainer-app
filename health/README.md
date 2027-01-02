# Gesundheit

Das optionale Django-Modul „Gesundheit“ archiviert Körpergewicht, Schlafsitzungen und Schlafdauer, tägliche und stündliche Schritte, Herzfrequenz und Ruhepuls, Aktivitäten und Strecke sowie verfügbare HRV- und VO₂max-Werte. Die Daten sind nur im zugeordneten persönlichen Rainer-Konto sichtbar. Abrufe lassen sich über „Messwerte abrufen“ und über einen auf ein persönliches Konto begrenzten Management-Befehl starten.

## Gewicht erfassen

Im Web unter „Gesundheit“ und auf der Android-Startseite „Gewicht erfassen“ wählen. Die Waage auf kg stellen und die ganze Waage im Stehen oder das Display aus der Nähe möglichst gerade fotografieren. Spiegelungen vermeiden. Bei Bedarf den Ausschnitt vergrößern. Vor dem Speichern Ziffern und Komma mit dem Foto vergleichen. Eine Abweichung ab 3 kg wird hervorgehoben. Die Eingabe von Hand funktioniert auch ohne Foto.

Der persönliche Abzug für Handy und Schlafanzug beträgt anfangs 100 g. Er lässt sich in der Gewichtserfassung ändern oder mit 0 g deaktivieren. Bei einer Anzeige von 82,4 kg werden mit dem Standardabzug 82,3 kg gespeichert und gegebenenfalls an Google übertragen. Für offline bestätigte Messungen gilt der bei der Bestätigung angezeigte Abzug. Importierte und bereits gespeicherte Werte bleiben unverändert.

Die Siebensegment-Erkennung läuft auf dem Gerät. Die App sendet auch unbestätigte Waagenfotos zur Analyse an den eigenen Server. Unter „Gesundheit“ → „Waagenfotos“ lassen sich Aufnahmen prüfen, markieren und löschen. Unverändert bestätigte Treffer bleiben drei Tage, Fehlversuche, Korrekturen und unbestätigte Aufnahmen 30 Tage. Markierte Beispiele bleiben bis zur Freigabe aufbewahrt. Google erhält keine Bilder. Die Diagnose verwendet den Waagenwert vor Abzug der Tara. Android hält das letzte Gewicht und noch nicht abgeglichene Messungen verschlüsselt vor. Der Abgleich läuft über Heimnetz oder VPN. Die Web-Erfassung braucht eine Verbindung zum Server.

Für den Export unter „Gesundheit“ den Google-Zugang erneuern, „Neu erfasste Gewichte an Google Health übertragen“ auswählen und bei Google bestätigen. Dazu wird zusätzlich `health_metrics_and_measurements.writeonly` benötigt. Die Freigabe am Server beim ersten Speichern entscheidet auch bei nachträglich synchronisierten Android-Messungen. Frühere, bereits lokal gespeicherte Messungen bleiben lokal. Das Entfernen der Google-Verbindung löscht selbst erfasste Gewichte nicht. Für die Speicherung wird auch ohne Google-Verbindung `GOOGLE_HEALTH_FERNET_KEYS` benötigt.

Der Messverlauf zeigt den Übertragungsstand. Bei unklarer Antwort auf einen Schreibversuch sucht der nächste fällige Abgleich die eindeutige Kennung in den Google-Notizen. Fehlt die Notiz, prüft die App nur ihre eigenen Google-Einträge auf exakt denselben Zeitpunkt und dasselbe Gewicht. Dazu müssen die Abfrage vollständig und die Zuordnung auf beiden Seiten eindeutig sein. Eine bereits vergebene Google-ID bleibt bei der bisherigen Messung. Bei Unklarheit bleibt die Übertragung unbestätigt. Die App sendet den Wert dann nicht automatisch erneut. Eindeutig abgewiesene Anfragen etwa wegen eines Anfragekontingents können beim späteren Abgleich erneut gesendet werden.

Die synthetischen Erkennungstests laufen mit `node --test health/tests_weight_ocr.cjs`. Für den ersten Praxistest den erkannten Vorschlag vor der Korrektur festhalten und nach dem nächsten Google-Abruf prüfen, dass der Wert im Messverlauf nur einmal erscheint.

## Impfungen

Unter „Gesundheit“ → „Impfungen“ lässt sich jede erhaltene Impfung mit Datum und Impfziel eintragen, bearbeiten und löschen. Für eine Kombinationsimpfung können mehrere Impfziele im selben Feld stehen. Impfstoff, Chargennummer, Praxis und Notiz sind optional.

Die Einträge gehören direkt zum persönlichen Konto. Sie verwenden für die Verschlüsselung `GOOGLE_HEALTH_FERNET_KEYS`, benötigen keine Google-Verbindung und bleiben beim Entfernen des Google-Archivs erhalten. Bei der Schlüsselrotation müssen auch diese Einträge weiterhin lesbar bleiben.

## Einrichten

1. In Google Cloud die [Google Health API](https://developers.google.com/health/setup) aktivieren und einen OAuth-Client vom Typ „Webanwendung“ konfigurieren. Für den Einzelbetrieb ein Projekt mit Zielgruppe „Personal“ anlegen. Die App fordert gebündelt die drei Leseberechtigungen `health_metrics_and_measurements.readonly`, `activity_and_fitness.readonly` und `sleep.readonly` mit dem Präfix `https://www.googleapis.com/auth/googlehealth.` an. [Google-Health-Berechtigungen](https://developers.google.com/health/filters#identify-required-oauth-scopes)
2. Als autorisierte Redirect-URI den genauen Wert aus `APP_ORIGIN` mit dem Pfad `/gesundheit/google/rueckkehr/` eintragen. Der Browser muss diese Adresse mit vertrauenswürdigem TLS erreichen können. Google verlangt ein anerkanntes öffentliches Domain-Suffix. Ein eigener Hostname mit rein interner DNS-Auflösung ist möglich, wenn der Browser ihn auflösen kann und Google die URI akzeptiert. Eine reine `.home.arpa`-Adresse ist für den Web-OAuth-Client ungeeignet. Vor einem Wechsel eines bestehenden App-Origins die Auswirkungen auf registrierte WebAuthn-Schlüssel prüfen. [Google-Regeln für Redirect-URIs](https://developers.google.com/identity/protocols/oauth2/web-server#uri-validation)
3. Die folgenden Werte in der geschützten Laufzeitkonfiguration setzen und das Anwendungsimage aktualisieren. Die Django-Migrationen mit derselben Konfiguration anwenden.

   | Einstellung | Wert |
   | --- | --- |
   | `APP_MODULES` | `purchases health`, wenn das Einkaufsmodul aktiv ist |
   | `GOOGLE_HEALTH_CLIENT_ID` | Client-ID der Webanwendung |
   | `GOOGLE_HEALTH_CLIENT_SECRET` | Zugehöriges OAuth-Clientgeheimnis |
   | `GOOGLE_HEALTH_FERNET_KEYS` | Eigene mit `cryptography.fernet.Fernet.generate_key()` erzeugte Schlüssel, bei Rotation aktueller zuerst |
| `GOOGLE_HEALTH_ARCHIVE_START` | Optionales ältestes Archivdatum im Format `JJJJ-MM-TT`. Standard und frühestes unterstütztes Datum ist `2009-01-01`. |
   | `GOOGLE_HEALTH_LEGACY_CLIENT_ID` und `GOOGLE_HEALTH_LEGACY_CLIENT_SECRET` | Beim Wechsel zu Personal die bisherigen Zugangsdaten zusätzlich eintragen, solange die alte Nur-Gewicht-Freigabe in Betrieb bleiben soll. Beide Werte gemeinsam setzen. |

4. Im Modul „Gesundheit“ die Hinweise zur Datennutzung lesen, Google Health verbinden und den ersten Abruf auslösen.

### Trainings und GPS-Tracks

Trainings sind bereits Teil der Aktivitätsfreigabe. Für Strecken im Google-Projekt zusätzlich `https://www.googleapis.com/auth/googlehealth.location.readonly` als Lesezugriff vorsehen. Unter „Gesundheit“ → „Trainings und GPS-Tracks“ → „GPS-Tracks freigeben“ beide Einwilligungen auswählen und den Zugriff bei Google bestätigen. Die bisherige Verbindung bleibt bei abgebrochener oder unvollständiger Zustimmung erhalten. Ohne GPS-Freigabe funktioniert das bisherige Archiv weiter.

Nach erstmaliger GPS-Freigabe liest der nächste Abruf die Trainingsfenster erneut, weil ältere Zusammenfassungen keine abrufbaren Google-IDs enthalten. Die App behält vorhandene Messwerte und den Fortschritt aller anderen Datentypen. Für Trainings mit `exerciseMetadata.hasGps` und Ressourcen-ID ruft der Worker den [TCX-Export](https://developers.google.com/health/reference/rest/v4/users.dataTypes.dataPoints/exportExerciseTcx) ab. Nach den aktuellen Messungen sind pro Paket bis zu vier Exporte innerhalb des gemeinsamen Zeit- und Anfragebudgets möglich. Neuere Trainingsversionen werden erneut geprüft. Bei einem fehlgeschlagenen Export bleibt die letzte erfolgreiche Datei erhalten. Einzelne fehlerhafte Exporte werden am Folgetag oder auf manuelle Anforderung erneut versucht.

Das Gesundheitsarchiv speichert die Google-ID des Trainings und die originale TCX-Datei verschlüsselt. Diese Datei kann zusätzlich Zeitstempel, Puls und weitere Trainingsdaten enthalten. Die Streckenskizze wird lokal ohne externe Karten berechnet. „Tracks“ verlinkt auf die private Trainingsansicht. Die GPX-Sammlung und die Urlaubszuordnungen bleiben getrennt. Erneutes Verbinden ohne die GPS-Option beendet neue Abrufe und erhält lokale Kopien. „Verbindung und Daten entfernen“ löscht auch die archivierten Trainings und GPS-Tracks.

Für die Freigabe muss das gewählte Google-Konto bereits in der Google-Health-App verknüpft sein. Google nimmt „Personal“ von der siebentägigen Testfrist aus. Die Einwilligung ist auf das Konto beschränkt, das die Anwendung erstellt hat. Für die Umstellung eines externen Projekts ist ein neues Personal-Projekt mit eigenen Client-Zugangsdaten erforderlich. Beim erneuten Verbinden mit derselben Google-Health-Konto-ID bleiben die bisherigen Daten erhalten. Eine bestehende Nur-Gewicht-Freigabe verwendet bis zur erfolgreichen Archiveinwilligung den bisherigen Client. [Google-Health-Konto verknüpfen](https://developers.google.com/health/setup) · [Google Auth Platform Personal mode](https://support.google.com/cloud/answer/15544987?hl=en)

Die Anwendung verschlüsselt Messzeit, Quelle, Messwert, Google-Health-ID, Refresh-Token und Google-Seitencursor in PostgreSQL. Kontozuordnung, Abfragefenster, Abrufzeitpunkte, Zähler, Reihenfolge und technische Such- und Deduplizierungsschlüssel bleiben als Verwaltungsdaten gespeichert. Die neue Archivsuche verwendet einen eigenen zufälligen Index-Schlüssel pro Verbindung. Er wird verschlüsselt mit der Datenbank gesichert und bleibt bei einem Wechsel des Django-Geheimschlüssels stabil. Konfigurationsdateien und Schlüssel gehören in den geschützten Geheimnisspeicher. Alte Fernet-Schlüssel müssen verfügbar bleiben, solange ältere verschlüsselte Daten oder aufzubewahrende Backups sie benötigen. Zugriffstokens bleiben im Arbeitsspeicher. Query-Parameter des Moduls in Proxy-, Server- und Analyseprotokollen auslassen, insbesondere beim OAuth-Rückkehrpfad. [Google Health API Developer and User Data Policy](https://developers.google.com/health/policies/health-api-developer-user-data-policy)

## Aktivierung mit Compose

1. Das freigegebene Anwendungsimage auf einer separaten Test-VM mit eigener PostgreSQL-Datenbank und aktivem Modul prüfen. Den Testlauf mit den simulierten Google-Antworten und einen HTTPS-Aufruf des Moduls mit einem Testkonto durchführen.
2. Vor dem Update PostgreSQL sichern und die bisherige Image-Version und Laufzeitkonfiguration für einen Rückwechsel festhalten. Im Compose-Verzeichnis das getestete Image für `app` konfigurieren. Die Module und Google-Einstellungen in der geschützten `/etc/rainerapp/app.env` setzen. Der Container benötigt ausgehenden HTTPS-Zugriff auf `oauth2.googleapis.com` und `health.googleapis.com`.
3. Migration und Deployment-Check mit dem aktualisierten Image ausführen und danach `app` neu erstellen. Anschließend die Anmeldung und den Einstieg „Gesundheit“ über den regulären HTTPS-Namen prüfen. [Betriebsanleitung](../deploy/README.md)
4. Nach Einwilligung den ersten Abruf im Modul auslösen. Nach einem erfolgreichen Wiederholungsabruf kann der regelmäßige Abruf eingerichtet werden.

## Abgleich und Löschung

Der Archivabruf beginnt mit neueren Daten und arbeitet sich je Datentyp bis zum Startdatum zurück. Jede validierte Seite wird zusammen mit dem Fortschritt gespeichert. Nach einem Abbruch setzt der nächste Lauf an der letzten gespeicherten Seite an. Bei wiederholt ungültigen Google-Seitencursorn oder sehr vielen Seiten wird das betroffene Zeitfenster verkleinert. Neuere Zeitfenster werden überlappend aktualisiert. Der Abrufstand beschreibt abgefragte Zeitfenster. Verfügbarkeit und Historie hängen von Google, Gerät und Datenquelle ab. [Google Health List API](https://developers.google.com/health/reference/rest/v4/users.dataTypes.dataPoints/list), [Google Health Datenabgleich](https://developers.google.com/health/data-management)

Die gleiche Google-Ressourcen-ID aktualisiert den gespeicherten Wert. Ohne ID werden gleiche Zeit-, Quellen- und Messangaben dedupliziert. Google-Schritt- und Distanzsummen aktualisieren jeweils ihr Zeitfenster. Messwerte bleiben lokal erhalten, wenn sie bei Google fehlen oder die Freigabe endet. Das gilt auch für das Gewicht aus einer früheren Nur-Gewicht-Freigabe.

Schritte werden als separate Google-Summen pro Ortsdatum und UTC-Stunde gespeichert. Ein leeres Google-Aggregat bleibt eine Datenlücke, ein explizit gemeldeter Nullwert wird gespeichert. Schlafdauer stammt aus `minutesAsleep`, sofern geliefert. Ein Sitzungszeitraum allein ergibt keine ausgewiesene Schlafdauer. HRV und VO₂max bleiben nach Messverfahren und Auflösung getrennt. Von Google als Schätzung markierte Werte werden entsprechend gekennzeichnet. GPS-Tracks erfordern eine separate Freigabe. [Google-Aggregationen](https://developers.google.com/health/aggregate-data), [Google-Messdatentypen](https://developers.google.com/health/reference/rest/v4/users.dataTypes.dataPoints)

Über „Verbindung und Daten entfernen“ lassen sich der lokale Zugang und alle dazu gespeicherten Messwerte löschen. Originale bei Google bleiben erhalten. Die Google-Freigabe kann zusätzlich unter den [Drittanbieter-Verbindungen des Google-Kontos](https://myaccount.google.com/connections) widerrufen werden. Bei einem Wechsel des Google-Kontos muss die bestehende Zuordnung zuerst über diesen Löschdialog entfernt werden.

## Regelmäßiger Abruf mit Compose

Für grfcloud liegen [Service](../deploy/rainer-google-health.service) und [Timer](../deploy/rainer-google-health.timer) bei. In `/etc/rainerapp/google-health-sync.env` die Zeile `RAINER_HEALTH_USERNAME=BENUTZER` mit der persönlichen Rainer-User-ID hinterlegen und die Datei auf root und Modus 0600 beschränken. Die Unit benötigt Zugriff auf Docker und verwendet die bestehende Konfiguration im laufenden App-Container. OAuth-Zugangsdaten bleiben in der geschützten App-Umgebung. Auf anderen Compose-Installationen das Arbeitsverzeichnis und bei Bedarf den Lockpfad an die Deployment-Konfiguration anpassen.

Der Importpfad besteht aus systemd, Docker Compose, dem Django-Befehl `sync_google_health`, der Google-OAuth- und Health-API sowie PostgreSQL. Feste Programmregeln bestimmen Datentypen, Zeitfenster und Wiederanlauf. Der Dienst arbeitet ohne KI, Codex oder Sprachmodell.

Nach bestätigter Archivfreigabe, angewandten Migrationen und erfolgreichem manuellem Wiederholungsabruf beide Dateien nach `/etc/systemd/system/` installieren, `systemctl daemon-reload` ausführen und `systemctl enable --now rainer-google-health.timer` aufrufen. Der Timer startet zur vollen und halben Stunde in UTC. Die App plant die Aktualisierung täglich stündlich von 08:00 bis einschließlich 22:00 Uhr und zusätzlich montags bis freitags um 07:30 Uhr, jeweils in `Europe/Berlin`. Der Termin bestimmt den Start des Abrufs. Wann Google die aktuellen Daten liefert, hängt von Google und den Geräten ab. Nach ausgeschaltetem Host holt systemd einen verpassten Termin einmal nach. Der Dienst hält während des Abrufs eine geteilte Sperre auf derselben Datei, die Deployments exklusiv verwenden. Ist die Datei exklusiv gesperrt, wartet der Abruf bis zum nächsten Termin. systemd startet dieselbe Unit nicht parallel. Die Anwendung schützt dieselbe Verbindung zusätzlich gegen einen gleichzeitigen manuellen Abruf.

Status ohne Google-Anfrage im Compose-Verzeichnis abrufen. Für einen außerplanmäßigen Abruf den Service starten, damit auch dieser Lauf die Deployment-Sperre verwendet.

```sh
docker compose exec -T app python manage.py google_health_sync_status -- BENUTZER
systemctl start rainer-google-health.service
```

Ein Paket verarbeitet höchstens 26 Seiten innerhalb eines Abrufbudgets von 35 Sekunden. Jede abgeschlossene Seite und ihr Cursor werden gemeinsam gespeichert. Falls ein erfolgreiches Paket frische Fenster teilweise vorangebracht hat, setzt der Dienst einmal sofort mit einem zweiten begrenzten Paket fort. Ein Fehler in der aktuellen Phase hält die historische Phase für diesen Termin geschlossen. Bei einem Google-Ratenlimit endet das Paket unmittelbar. Weitere Pakete folgen im festen Halbstundentakt.

Die App zieht zuerst alle zum jüngsten Aktualisierungstermin fälligen Fenster nach. Dazu zählen auch offene Seiten aus einem früheren Lauf. Erst wenn die Checkpoints aller Datentypen vollständig aktuell sind, setzt die App historische Fenster fort. Die geschützten historischen Cursor bleiben beim Wechsel zur aktuellen Phase gespeichert. Sobald für beide Phasen keine Arbeit ansteht, endet der halbstündliche Dienstlauf ohne OAuth- oder Health-API-Aufruf. Bei einem Google-Ratenlimit speichert die App einen Wiederanlaufzeitpunkt zwischen einer Minute und einer Stunde. Termine in dieser Pause starten keine weitere Google-Anfrage. Bei vorübergehenden Fehlern setzt der nächste berechtigte Termin am gespeicherten Stand fort. Die Dauer der Aufholung hängt vor allem von der Anzahl verfügbarer Pulsseiten, der Antwortzeit und den Google-Limits ab.

Wiederholt abgebrochene Eintagesfenster bleiben blockiert. Andere Datentypen laufen weiter. Nach Prüfung des Status kann „Messwerte abrufen“ ein blockiertes Fenster einmal erneut versuchen. Für einen manuellen CLI-Versuch im Compose-Verzeichnis unter der geteilten Deployment-Sperre `docker compose exec -T app python manage.py sync_google_health --archive-only --retry-blocked -- BENUTZER` ausführen. Der Timer setzt diese Blockaden nicht zurück. Der Dienst protokolliert nur den systemd-Laufstatus. Ein Fehler des Befehls führt zu einem fehlgeschlagenen Lauf. Der Dienst unterdrückt die Befehlsausgabe einschließlich möglicher Tracebacks.

Der Statusbefehl liefert JSON mit Startdatum, Abrufzeitpunkten, Fehlercodes und Abfragefenstern pro Datentyp. Zugangsdaten, Seitencursor und Messwerte fehlen in der Ausgabe. `history_complete` ist wahr, wenn jeder unterstützte Datentyp ein erstes aktuelles Fenster abgeschlossen hat, seine historische Abdeckung das konfigurierte Startdatum erreicht und kein historisches Fenster oder freigegebener GPS-Abruf offen ist. `routes_authorized`, `pending_routes` und `failed_routes` zeigen die Freigabe sowie offene und zuletzt fehlgeschlagene Exporte. `any_blocked`, die Fehlercodes und `any_refresh_due` zeigen getrennt, ob ein Fenster blockiert ist und ob neuere Daten zur Aktualisierung anstehen. Ein pausiertes historisches Fenster erscheint unter `paused_backfill`. Fensterenden sind exklusiv. Google-Zeitstempelreihen verwenden UTC, während Google für lokale Tagesreihen und Sitzungen lokale Kalendertage liefert.

Die Abdeckung beginnt standardmäßig am 1. Januar 2009 und beschreibt die bei Google abgefragten Fenster. Google und die Geräte bestimmen, welche älteren Messwerte verfügbar sind. Der Folgeabruf erfasst späte Korrekturen innerhalb der je nach Datentyp bis zu sieben Tage zurückreichenden Überlappung. Änderungen in älteren, bereits abgeschlossenen Fenstern benötigen einen gesonderten Abgleich.

## Prüfung

In einer getrennten Linux-Test-VM mit aktivem `APP_MODULES="purchases health"` und einer eigens dafür vorgesehenen PostgreSQL-Testkonfiguration ausführen:

```sh
python manage.py makemigrations --check --dry-run
python manage.py test health
```

Die Tests verwenden simulierte Google-Antworten. Die reale Einwilligung, Verfügbarkeit der eigenen Daten und korrekte TLS-Rückkehr sind gesonderte Abnahmeschritte.
