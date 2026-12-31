# Private Aufgaben und Benachrichtigungen

## Im Alltag

Unter **Aufgaben** reicht ein Titel und die Eingabetaste. Ohne Fälligkeit oder
Wiedervorlage steht die Aufgabe unter **Ungeplant**, auch mit Erinnerung.
**Heute** zeigt die drei neuesten ungeplanten Aufgaben unter der Tagesliste.
Überfällige Aufgaben stehen separat unter **Überfällig**.

Beispiel für einen Bibliotheksbesuch

* **Fällig am** ist die Rückgabefrist für das Buch. Wer das Buch bis zu
  einer bestimmten Uhrzeit abgeben muss, kann sie zusätzlich eintragen.
  Mit Uhrzeit ist die Frist ab der angegebenen Minute überschritten.
  Ohne Uhrzeit läuft die Frist erst mit dem Fälligkeitstag ab.
* **Wiedervorlegen am** bestimmt, ab wann die Aufgabe auf der Tagesliste
  erscheint. Mit Uhrzeit erscheint sie ab der angegebenen Minute,
  ohne Uhrzeit ab Tagesbeginn. Bis dahin steht sie unter **Demnächst**,
  auch bei alter Frist. Für beide Uhrzeiten gilt Europe/Berlin.
* In der Web-App ist **Bei Fälligkeit** voreingestellt. Mit Uhrzeit kommt
  die Erinnerung zum Fälligkeitstermin, bei reinem Datum um 09:00 Uhr.
  Liegt der Zeitpunkt schon zurück, wähle **Anderer Zeitpunkt** oder
  **Keine Erinnerung**. Ohne Fälligkeit entsteht keine automatische Meldung.
  Bestehende Fristen ohne Erinnerung bleiben beim Bearbeiten ohne Erinnerung.
* **Später erinnern** in Aufgaben und Benachrichtigungen verschiebt
  Wiedervorlage und Erinnerung um 15 Minuten, eine oder drei Stunden ab
  jetzt oder auf morgen um 09:00 Uhr. Die Fälligkeit bleibt bestehen.
  Unter **Weitere Optionen** kannst du die Wiedervorlage und Wiederholung
  auch direkt festlegen.
* **Auf morgen** in der APK lässt die Frist stehen und verschiebt Wiedervorlage und
  Erinnerung auf morgen. Die Aufgabe erscheint ab Tagesbeginn wieder.
  Für die Erinnerung gilt die bisherige Erinnerungszeit oder 09:00 Uhr.
* **Wiederholen** erzeugt erst beim Erledigen den nächsten Eintrag.
  Der Abstand in Tagen zählt vom Fälligkeitstag, ersatzweise von Wiedervorlage,
  Erinnerung oder heute. Bei Verspätung zählt der Erledigungstag.
  Die übrigen Termine verschieben sich um dieselbe Zahl von Tagen.
  Die Uhrzeiten für Fälligkeit und Wiedervorlage bleiben erhalten.

Unter **Benachrichtigungen** findest du aktuelle Meldungen, auch solche ohne Aufgabe.
Bei aktivem Aufgabenmodul zeigt jede angemeldete Web-Seite oben den neuesten
fälligen, ungelesenen Hinweis und bei mehreren deren Anzahl. Antippen öffnet
den Posteingang. Die sichtbare Seite prüft alle 30 Sekunden und bei Rückkehr
in den Tab auf Änderungen. Das erfordert JavaScript und eine Verbindung.
Bei geschlossenem Browser gibt es keine Web-Benachrichtigung.
Lesen lässt die Aufgabe offen. Beim Erledigen entfällt ihre Erinnerung.
Bei Änderungen ersetzt die neue Erinnerung die alte. Erledigte Aufgaben
bleiben unter **Erledigt** sichtbar.

## Auf dem Telefon

Ab APK 0.7.3 zeigt **Aufgaben & Hinweise** alle offenen Aufgaben des
gekoppelten Kontos, auch ohne Erinnerung. Fälligkeit und Wiedervorlage
erscheinen mit der jeweils eingetragenen Uhrzeit (Europe/Berlin).
Die Liste bleibt offline verfügbar und wird beim nächsten Abgleich ersetzt.
Erledigte Aufgaben verschwinden dabei. Bei Aufgaben mit Erinnerung kannst
du wie bisher „Erledigt“ oder „Auf morgen verschieben“ wählen. Aufgaben
ohne Erinnerung bearbeitest du in der Web-App.

Nur Erinnerungen und Hinweise können einen Alarm auslösen. Ab APK 0.7.19
sind Gerätebenachrichtigungen voreingestellt. Wer sie ausdrücklich ausgeschaltet
hat, behält diese Einstellung. Startseite und **Aufgaben & Hinweise** zeigen,
wenn die Funktion ausgeschaltet ist, Android Meldungen blockiert oder der
Abgleich fehlt, fehlgeschlagen oder mindestens zwei Stunden alt ist.
Von 22 bis 7 Uhr (Gerätezeit) pausieren nur die Warnungen zum Abgleich.
Der Abgleich selbst und fällige Erinnerungen bleiben aktiv.
Unter **Aufgaben & Hinweise** kannst du die Android-Freigabe erteilen,
die Benachrichtigungseinstellungen öffnen oder den Abgleich erneut anstoßen.
Die vollständige Aufgabenverwaltung bleibt in der Web-App. Deren private
Aufgabenseiten sind vom Offline-Seitencache ausgeschlossen.

Beim bestehenden Abgleich im bestätigten Heimnetz oder VPN ruft die APK
GET /tasks/mobile/?tasks=1 auf. Ohne den Parameter liefert der Server wie
bisher nur Benachrichtigungen. Der verschlüsselte Gerätespeicher enthält den
letzten Stand und ausstehende Aktionen. Android plant lokale, ungenaue
Alarme. Energiespareinstellungen und Standortintervalle bleiben unverändert.
Eine neue oder geänderte Meldung erreicht das Telefon erst beim Abgleich.
Auch zurückgezogene Termine können offline noch erscheinen.

POST an denselben Pfad sendet id, version und action (read, done, tomorrow).
Veraltete Aktionen ändern keine neuere Fassung. Der Server liefert den
aktuellen Stand zurück. Bei offline gewähltem „Auf morgen“ zählt der Tag
der Verarbeitung auf dem Server. Ohne Abgleich ist kein neuer Termin bestätigt.

## Andere Absender

Im Servercode legt tasks.services.notify(owner, title, at=None,
source="manual", area="private", expires=None) eine unabhängige Meldung an.
Die bestehende Agentenschnittstelle bietet zwei getrennte Schreibrechte.
Das Konto wird aus dem Agentenzugang bestimmt. Keine Zugangsdaten ins Repo
oder in Aufgaben schreiben. POST als application/json mit Bearer-Token.

| Pfad | Recht | Beispiel |
| --- | --- | --- |
| /tasks/agent/tasks/ | tasks.create | {"title":"Buch zurückgeben","due":"2027-01-15","due_time":"16:30","revisit":"2027-01-12","revisit_time":"14:00","remind_at":"2027-01-14T09:00:00+01:00","repeat_days":0} |
| /tasks/agent/notifications/ | tasks.notify | {"title":"Auswertung fertig","at":"2027-01-12T08:30:00+01:00","expires":"2027-01-13T08:30:00+01:00"} |

Nur title ist erforderlich. due_time und revisit_time sind optionale
Ortszeiten in Europe/Berlin im Format HH:MM. Sie setzen jeweils ein Datum
in due bzw. revisit voraus. Erfolg liefert HTTP 201 mit id. Jeder Aufruf
legt einen Eintrag an. Bei unklarer Antwort vor Wiederholung im Konto prüfen.
Es findet kein automatischer Zugriff auf andere Systeme statt.

## Einführung und nächste Iteration

Bei expliziter APP_MODULES-Liste tasks ergänzen. Für mobile Kopplung muss
auch lunch aktiv sein. Vor Freischaltung unter der Releasesperre die bisherige
Modulliste sichern, mit erweitertem Modulbestand die beiden neuen Tabellen
migrieren und die APK erst nach erfolgreicher Prüfung des Servers anbieten.
Beim Rückwechsel die ursprüngliche Modulliste und APK wiederherstellen.
Die zusätzlichen Tabellen können bestehen bleiben.

Zuerst privat eine Woche lang beobachten, was ungeplant bleibt
und welche Erinnerungen überflüssig sind. Danach den größten Störfaktor
ändern und erneut vergleichen. Vor einer geschäftlichen Anbindung sind
Quellkennung, Abgleich externer IDs, Urlaubsruhe je Bereich und eine
Zusammenfassung noch offener Meldungen bei Rückkehr zu ergänzen.

## Sprachtest

Unter Aufgaben öffnet „Aufgabe per Sprache“ eine Vorschau ohne Speichern.
Die Auswertung erfolgt erst nach dem Absenden. Das Mikrofon wird nur auf
dieser Seite zugelassen. Aufnahme oder korrigierter Text gehen über die
angemeldete Django-Sitzung und HTTPS an rg-ws. Vorschläge können Fehler
enthalten, insbesondere bei mehreren Terminen.

Der Pilot auf rg-ws läuft unabhängig vom grfcloud-Release. Das Arbeitsverzeichnis
ist ~/rainer-voice-pilot mit deploy/voice_pilot.py als voice_v4.py,
Qwen2.5-3B-Instruct Q4_K_M als three.gguf, Systran/faster-whisper-small
unter small/ und den Python-3.11-Paketen llama-cpp-python und faster-whisper
unter lib/. Der private Schlüssel voice.key bleibt dort. Der öffentliche
Vertrauensanker voice.pem entspricht tasks/voice.pem und ist bis 30.03.2027
gültig. Bei Erneuerung beide Seiten zusammen aktualisieren. Nur Anfragen
von grfcloud (172.19.2.2) werden bearbeitet, jeweils eine zur Zeit.

Der Container hat keinen Autostart. Nach einem Neustart auf rg-ws mit
`docker start rainer-voice-pilot` starten. Mit `docker stop rainer-voice-pilot`
anhalten. Bei Ausfall bleibt die normale Aufgabenerfassung unabhängig.
Whisper nutzt vier Threads, Qwen anschließend sechs. Der Dienst lädt
jedes Modell erst bei Bedarf. Eine Textanfrage lädt nur Qwen. Im Versuch mit
`VOICE_KEEP_LOADED=1` bleiben die Modelle bis zum Prozessende initialisiert.
Linux kann ihre Speicherseiten bei Bedarf verwerfen oder auslagern. Im
Container ist die Swappiness 80, auf der VM bleibt sie bei 60. Das
RAM-Limit von 3400 MiB begrenzt auf diesem Host nicht den Swapverbrauch.
Ohne die Variable gibt der Dienst jedes Modell separat nach zehn Minuten
ohne Verwendung zwischen zwei Anfragen frei.

Start nach Bereitstellung der Dateien

```sh
cd ~/rainer-voice-pilot && docker run -d --name rainer-voice-pilot --cpus=6 --memory=3400m --memory-swappiness=80 -e VOICE_KEEP_LOADED=1 --pids-limit 128 --security-opt no-new-privileges --cap-drop ALL --read-only -u "$(id -u):$(id -g)" -v "$PWD:/pilot:ro" -w /pilot -p 172.19.2.4:18473:18473 -e PYTHONPATH=/pilot/lib -e OPENBLAS_NUM_THREADS=1 -e OMP_NUM_THREADS=4 python:3.11-slim-bookworm nice -n 15 python -Bu voice_v4.py
```
