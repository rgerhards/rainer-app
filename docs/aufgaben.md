# Private Aufgaben und gemeinsamer Posteingang

## Im Alltag

Unter **Aufgaben** reicht ein Titel und die Eingabetaste. Ohne Fälligkeit oder
Wiedervorlage landet der Eintrag im **Eingang**. Zur Tagesplanung auch
**Überfällig** und **Eingang** prüfen. **Heute** enthält nur die für heute
fälligen oder bereits wieder vorgelegten, noch nicht überfälligen Aufgaben.

Beispiel für einen Bibliotheksbesuch

* **Fällig am** ist die Rückgabefrist für das Buch.
* **Wiedervorlegen am** bestimmt, ab wann die Aufgabe auf der Tagesliste
  erscheint. Bis dahin steht sie unter **Demnächst**, auch bei alter Frist.
* **Erinnern am** ist optional und erzeugt eine Meldung mit Uhrzeit.
  Die Frist allein löst keinen Alarm aus.
* **Auf morgen** lässt die Frist stehen und verschiebt Wiedervorlage und
  Erinnerung auf morgen. Ohne bisherige Uhrzeit wird 09:00 Uhr verwendet.
  Für die Planung gilt Europe/Berlin.
* **Wiederholen** erzeugt erst beim Erledigen den nächsten Eintrag.
  Der Abstand in Tagen zählt vom Fälligkeitstag, ersatzweise von Wiedervorlage,
  Erinnerung oder heute. Bei Verspätung zählt der Erledigungstag.
  Die übrigen Termine verschieben sich um dieselbe Zahl von Tagen.

Der **Posteingang** enthält aktuelle Meldungen, auch solche ohne Aufgabe.
Lesen lässt die Aufgabe offen. Beim Erledigen entfällt ihre Erinnerung.
Bei Änderungen ersetzt die neue Erinnerung die alte. Erledigte Aufgaben
bleiben unter **Erledigt** sichtbar.

## Auf dem Telefon

Das gekoppelte Android-Gerät lädt unter **Aufgaben & Hinweise** die
Benachrichtigungen einschließlich künftiger Termine. Gerätebenachrichtigungen
dort einschalten und bei Bedarf die Android-Berechtigung erteilen.
Die vollständige Aufgabenverwaltung bleibt in der Web-App. Deren private
Aufgabenseiten sind vom Offline-Seitencache ausgeschlossen.

Beim bestehenden Abgleich im bestätigten Heimnetz oder VPN ruft die APK
GET /tasks/mobile/ auf. Der verschlüsselte Gerätespeicher enthält den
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
| /tasks/agent/tasks/ | tasks.create | {"title":"Buch zurückgeben","due":"2027-01-15","revisit":"2027-01-12","remind_at":"2027-01-14T09:00:00+01:00","repeat_days":0} |
| /tasks/agent/notifications/ | tasks.notify | {"title":"Auswertung fertig","at":"2027-01-12T08:30:00+01:00","expires":"2027-01-13T08:30:00+01:00"} |

Nur title ist erforderlich. Erfolg liefert HTTP 201 mit id. Jeder Aufruf
legt einen Eintrag an. Bei unklarer Antwort vor Wiederholung im Konto prüfen.
Es findet kein automatischer Zugriff auf andere Systeme statt.

## Einführung und nächste Iteration

Bei expliziter APP_MODULES-Liste tasks ergänzen. Für mobile Kopplung muss
auch lunch aktiv sein. Vor Freischaltung unter der Releasesperre die bisherige
Modulliste sichern, mit erweitertem Modulbestand die beiden neuen Tabellen
migrieren und die APK erst nach erfolgreicher Prüfung des Servers anbieten.
Beim Rückwechsel die ursprüngliche Modulliste und APK wiederherstellen.
Die zusätzlichen Tabellen können bestehen bleiben.

Zuerst privat eine Woche lang beobachten, was im Eingang liegen bleibt
und welche Erinnerungen überflüssig sind. Danach den größten Störfaktor
ändern und erneut vergleichen. Vor einer geschäftlichen Anbindung sind
Quellkennung, Abgleich externer IDs, Urlaubsruhe je Bereich und eine
Zusammenfassung noch offener Meldungen bei Rückkehr zu ergänzen.
