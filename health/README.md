# Gesundheit

Das optionale Django-Modul „Gesundheit“ archiviert Körpergewicht, Schlafsitzungen und Schlafdauer, tägliche und stündliche Schritte, Herzfrequenz und Ruhepuls, Aktivitäten und Strecke sowie verfügbare HRV- und VO₂max-Werte. Die Daten sind nur im zugeordneten persönlichen Rainer-Konto sichtbar. Abrufe lassen sich über „Messwerte abrufen“ und über einen auf ein persönliches Konto begrenzten Management-Befehl starten.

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
   | `GOOGLE_HEALTH_ARCHIVE_START` | Optionales ältestes Archivdatum im Format `JJJJ-MM-TT`. Standard ist `2009-01-01`. Ein Datum nahe der ersten Nutzung verkürzt den historischen Abruf. |
   | `GOOGLE_HEALTH_LEGACY_CLIENT_ID` und `GOOGLE_HEALTH_LEGACY_CLIENT_SECRET` | Beim Wechsel zu Personal die bisherigen Zugangsdaten zusätzlich eintragen, solange die alte Nur-Gewicht-Freigabe in Betrieb bleiben soll. Beide Werte gemeinsam setzen. |

4. Im Modul „Gesundheit“ die Hinweise zur Datennutzung lesen, Google Health verbinden und den ersten Abruf auslösen.

Für die Freigabe muss das gewählte Google-Konto bereits in der Google-Health-App verknüpft sein. Google nimmt „Personal“ von der siebentägigen Testfrist aus. Die Einwilligung ist auf das Konto beschränkt, das die Anwendung erstellt hat. Für die Umstellung eines externen Projekts ist ein neues Personal-Projekt mit eigenen Client-Zugangsdaten erforderlich. Beim erneuten Verbinden mit derselben Google-Health-Konto-ID bleiben die bisherigen Daten erhalten. Eine bestehende Nur-Gewicht-Freigabe verwendet bis zur erfolgreichen Archiveinwilligung den bisherigen Client. [Google-Health-Konto verknüpfen](https://developers.google.com/health/setup) · [Google Auth Platform Personal mode](https://support.google.com/cloud/answer/15544987?hl=en)

Die Anwendung verschlüsselt Messzeit, Quelle, Messwert, Google-Health-ID, Refresh-Token und Google-Seitencursor in PostgreSQL. Kontozuordnung, Abfragefenster, Abrufzeitpunkte, Zähler, Reihenfolge und technische Such- und Deduplizierungsschlüssel bleiben als Verwaltungsdaten gespeichert. Die neue Archivsuche verwendet einen eigenen zufälligen Index-Schlüssel pro Verbindung. Er wird verschlüsselt mit der Datenbank gesichert und bleibt bei einem Wechsel des Django-Geheimschlüssels stabil. Konfigurationsdateien und Schlüssel gehören in den geschützten Geheimnisspeicher. Alte Fernet-Schlüssel müssen verfügbar bleiben, solange ältere verschlüsselte Daten oder aufzubewahrende Backups sie benötigen. Zugriffstokens bleiben im Arbeitsspeicher. Query-Parameter des Moduls in Proxy-, Server- und Analyseprotokollen auslassen, insbesondere beim OAuth-Rückkehrpfad. [Google Health API Developer and User Data Policy](https://developers.google.com/health/policies/health-api-developer-user-data-policy)

## Aktivierung mit Compose

1. Das freigegebene Anwendungsimage auf einer separaten Test-VM mit eigener PostgreSQL-Datenbank und aktivem Modul prüfen. Den Testlauf mit den simulierten Google-Antworten und einen HTTPS-Aufruf des Moduls mit einem Testkonto durchführen.
2. Vor dem Update PostgreSQL sichern und die bisherige Image-Version und Laufzeitkonfiguration für einen Rückwechsel festhalten. Im Compose-Verzeichnis das getestete Image für `app` konfigurieren. Die Module und Google-Einstellungen in der geschützten `/etc/rainerapp/app.env` setzen. Der Container benötigt ausgehenden HTTPS-Zugriff auf `oauth2.googleapis.com` und `health.googleapis.com`.
3. Migration und Deployment-Check mit dem aktualisierten Image ausführen und danach `app` neu erstellen. Anschließend die Anmeldung und den Einstieg „Gesundheit“ über den regulären HTTPS-Namen prüfen. [Betriebsanleitung](../deploy/README.md)
4. Nach Einwilligung den ersten Abruf im Modul auslösen. Nach einem erfolgreichen Wiederholungsabruf kann der tägliche Abruf eingerichtet werden.

## Abgleich und Löschung

Der Archivabruf beginnt mit neueren Daten und arbeitet sich je Datentyp bis zum Startdatum zurück. Jede validierte Seite wird zusammen mit dem Fortschritt gespeichert. Nach einem Abbruch setzt der nächste Lauf an der letzten gespeicherten Seite an. Bei wiederholt ungültigen Google-Seitencursorn oder sehr vielen Seiten wird das betroffene Zeitfenster verkleinert. Neuere Zeitfenster werden überlappend aktualisiert. Der Abrufstand beschreibt abgefragte Zeitfenster. Verfügbarkeit und Historie hängen von Google, Gerät und Datenquelle ab. [Google Health List API](https://developers.google.com/health/reference/rest/v4/users.dataTypes.dataPoints/list), [Google Health Datenabgleich](https://developers.google.com/health/data-management)

Die gleiche Google-Ressourcen-ID aktualisiert den gespeicherten Wert. Ohne ID werden gleiche Zeit-, Quellen- und Messangaben dedupliziert. Google-Schritt- und Distanzsummen aktualisieren jeweils ihr Zeitfenster. Messwerte bleiben lokal erhalten, wenn sie bei Google fehlen oder die Freigabe endet. Das gilt auch für das Gewicht aus einer früheren Nur-Gewicht-Freigabe.

Schritte werden als separate Google-Summen pro Ortsdatum und UTC-Stunde gespeichert. Ein leeres Google-Aggregat bleibt eine Datenlücke, ein explizit gemeldeter Nullwert wird gespeichert. Schlafdauer stammt aus `minutesAsleep`, sofern geliefert. Ein Sitzungszeitraum allein ergibt keine ausgewiesene Schlafdauer. HRV und VO₂max bleiben nach Messverfahren und Auflösung getrennt. Von Google als Schätzung markierte Werte werden entsprechend gekennzeichnet. Die App ruft keine GPS-Routen ab. [Google-Aggregationen](https://developers.google.com/health/aggregate-data), [Google-Messdatentypen](https://developers.google.com/health/reference/rest/v4/users.dataTypes.dataPoints)

Über „Verbindung und Daten entfernen“ lassen sich der lokale Zugang und alle dazu gespeicherten Messwerte löschen. Originale bei Google bleiben erhalten. Die Google-Freigabe kann zusätzlich unter den [Drittanbieter-Verbindungen des Google-Kontos](https://myaccount.google.com/connections) widerrufen werden. Bei einem Wechsel des Google-Kontos muss die bestehende Zuordnung zuerst über diesen Löschdialog entfernt werden.

## Regelmäßiger Abruf

Nach erfolgreichem ersten Abruf kann der Betreiber den folgenden Befehl für genau die angegebene User-ID regelmäßig ausführen. Er verwendet die bereits erteilte Freigabe und schreibt nur einen technischen Status. Jeder Lauf ist begrenzt. Mehrjährige Historien können viele Läufe benötigen, vor allem bei der Herzfrequenz. Ein Fehler erzeugt einen von null verschiedenen Exitcode. Zugangsdaten kommen aus der geschützten Laufzeitkonfiguration.

```sh
docker compose run --rm -T app python manage.py sync_google_health BENUTZER
```

Wiederholt abgebrochene Eintagesfenster bleiben mit sichtbarem Fehler stehen. Andere Datentypen laufen weiter. „Messwerte abrufen“ oder ein einmaliger Aufruf mit `--retry-blocked` startet einen erneuten Versuch für blockierte Fenster.

In einer Installation mit systemd kann eine `Type=oneshot`-Unit unter dem bestehenden, unprivilegierten Anwendungsbenutzer laufen. Sie verwendet dieselbe geschützte Umgebung und dasselbe Arbeitsverzeichnis wie die Web-App. Als `ExecStart` den vollständigen Pfad zum Python der Anwendung mit `manage.py sync_google_health BENUTZER` eintragen. Im zugehörigen Timer `OnCalendar=daily` und `Persistent=true` setzen. Bei einer Compose-Installation den gezeigten Befehl über die vorhandene Docker-Betriebsidentität im Compose-Verzeichnis planen. Den Timer erst nach Prüfung des manuellen Ablaufs und für das dafür freigegebene Konto einschalten.

## Prüfung

In einer getrennten Linux-Test-VM mit aktivem `APP_MODULES="purchases health"` und einer eigens dafür vorgesehenen PostgreSQL-Testkonfiguration ausführen:

```sh
python manage.py makemigrations --check --dry-run
python manage.py test health
```

Die Tests verwenden simulierte Google-Antworten. Die reale Einwilligung, Verfügbarkeit der eigenen Daten und korrekte TLS-Rückkehr sind gesonderte Abnahmeschritte.
