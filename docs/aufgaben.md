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
Mit **Erledigt** verschiebst du einen einzelnen Hinweis ins **Archiv**.
**Alle gelesenen Hinweise erledigen** erfasst nur bereits fällige, gelesene
Hinweise ohne Aufgabe. Aufgabenerinnerungen bleiben davon unberührt.
Archivierte Hinweise bleiben ab dem Erledigen 90 Tage einsehbar, auch wenn
die ursprüngliche Meldung früher abgelaufen wäre. Bei Offline-Aktionen
beginnt die Frist mit der Verarbeitung auf dem Server.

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
GET /tasks/mobile/?tasks=1&archive=1 auf. Nur mit archive=1 enthält die Antwort
auch archivierte Hinweise (archived_at und expires in Unix-Sekunden)
und archive_supported=true. Ohne tasks=1 fehlen die Aufgabendetails.
Der verschlüsselte Gerätespeicher enthält den
letzten Stand und ausstehende Aktionen. Android plant lokale, ungenaue
Alarme. Energiespareinstellungen und Standortintervalle bleiben unverändert.
Eine neue oder geänderte Meldung erreicht das Telefon erst beim Abgleich.
Auch zurückgezogene Termine können offline noch erscheinen.

POST an denselben Pfad sendet id, version und action (read, archive, done, tomorrow oder eine Verschiebeaktion).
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

## Aufgabe per Sprache

Unter Aufgaben öffnet „Aufgabe per Sprache“ eine bearbeitbare Vorschau.
Erst „Aufgabe speichern“ legt eine Aufgabe mit optionaler Fälligkeit und
Erinnerung an. Es entsteht kein separater Kalendereintrag.
Im Eingabefeld kannst du schreiben und diktieren. Das Mikrofon startet
eine Aufnahme. Beim manuellen Stopp ergänzt Whisper den vorhandenen Text,
wenn der Dienst erreichbar ist. Du kannst den Text korrigieren. Erst der
Pfeil fordert einen Aufgabenvorschlag von Qwen an. Während der Aufnahme
beendet der Pfeil das Diktat und fordert direkt den Vorschlag an.
Während der Aufnahme zeigt eine Uhr die verstrichene Zeit. „Verwerfen“
bricht das Diktat ohne Upload ab. Der getippte Text bleibt erhalten.
Im Web zeigt ein Pegel das Mikrofonsignal an, wenn der Browser es unterstützt.
Eine erfolgreiche Transkription gibt die Aufnahme im Browser frei. Nach
einem Fehler oder am Zeitlimit kann man sie erneut senden oder verwerfen.
„Datei entfernen“ hebt nur die Auswahl einer eigenen Audiodatei auf.
Das Mikrofon wird im Web nur auf
dieser Seite zugelassen. Aufnahme oder korrigierter Text gehen über die
angemeldete Django-Sitzung und HTTPS an rg-ws. Vorschläge können Fehler
enthalten, insbesondere bei mehreren Terminen.

In Android unter „Aufgaben & Hinweise“ bis zu 20 Sekunden aufnehmen.
Ohne Verbindung bleibt das Diktat auf dem Gerät.
Die verschlüsselte Aufnahme bleibt lokal, auch wenn wieder Netz verfügbar ist.
Einzeln löschen, in den Text übernehmen oder „Zur Auswertung senden“ wählen. Vor dem Speichern
Titel, Datum, Uhrzeit und Erinnerung prüfen. Nach erfolgreichem Speichern
wird die Aufnahme entfernt. Wiederholte Speicheranfragen derselben Aufnahme
werden pro Konto anhand einer UUID erkannt.

Für „morgen“ zählt der Aufnahmetag in Europe/Berlin. Bei einer Datei im Web
das Aufnahmedatum selbst einstellen. Eine Erinnerung ohne erkannte Uhrzeit
schlägt 09:00 Uhr vor. Wochentage meinen das nächste Vorkommen.

Für „jeden Abend um 18.45 Uhr“ schlägt die App die nächste Erinnerung
um 18:45 Uhr und eine tägliche Wiederholung vor. Wie bei manuell
erfassten Aufgaben entsteht die Folgeaufgabe erst beim Erledigen.

Der [Sprachdienst auf rg-ws](../deploy/voice-service/README.md) läuft getrennt von grfcloud. Dort stehen Host, Container, Modellversionen, Wiederanlauf und Deployment.
