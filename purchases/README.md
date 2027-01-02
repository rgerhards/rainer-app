# Kassenbons betreiben

## PDF-Verarbeitung

Auf der Linux-VM benötigt der Import `poppler-utils`, `util-linux` und `bubblewrap` mit verfügbaren unprivilegierten Benutzer-Namespaces. Der Prozess erhält das PDF über stdin, mountet nur das Systemverzeichnis `/usr` lesbar und startet ohne Netzwerk, Zugangsdaten und Benutzerverzeichnisse. Regeln begrenzen PDF-Größe, Textausgabe, Adressraum, CPU- und Laufzeit. Scheitert die Isolation, erhält der Beleg einen Prüfstatus. Ein erneuter Lauf kann ihn nach der Korrektur auswerten. PostgreSQL speichert Original-PDF, extrahierten Bontext und Auswertungen als private Anwendungsdaten. Die Datenbanksicherung enthält damit auch die Originale.

## Belegeingang verarbeiten

Unter „Einkäufe“ den Belegeingang öffnen. Pro Einkauf einen Scan anlegen.
Bei langen Bons die Seiten von oben nach unten mit etwas Überlappung aufnehmen.
Vor dem Wegwerfen des Bons Lesbarkeit, Vollständigkeit und Eingang im Web prüfen.
Die kompakten Seiten bleiben beim Einkauf verfügbar. Es gibt keine automatische OCR.

Neue Fotos aus Android und Web werden serverseitig in Graustufen verarbeitet.
Der Zuschnitt erfordert zwei gegenüberliegende, über mehrere Bildabschnitte
erkennbare Kanten. Bei Unsicherheit bleibt die jeweilige Achse vollständig.
Der lokale Helligkeitsausgleich reduziert Schatten. Die dauerhafte Ablage in
PostgreSQL nutzt AVIF (Pillow-Qualität 40, am Beispielbon rund 70 kB).
Die Größe variiert mit Motiv und Auflösung. Falls die AVIF-Kodierung scheitert
oder das Seitenlimit überschreitet, wird ein kompaktes JPEG versucht.
Vorhandene JPEGs bleiben erhalten. Für App, Web und Export entstehen JPEGs
bei Bedarf im Arbeitsspeicher. Es gibt keine automatische Löschfrist.

Auf „Verarbeite die neuen Bons“ im Webcontainer ohne TTY für das persönliche Konto
arbeiten. Die folgenden Befehle zeigen die Schritte für Scan 42. Nur in einem
privaten temporären Verzeichnis arbeiten, Bildausgabe direkt in Dateien leiten
und nach der Prüfung temporäre Kopien entfernen.

```sh
umask 077
python manage.py scan_inbox BENUTZER list
python manage.py scan_inbox BENUTZER page 42 1 | base64 -d > seite-1.jpg
python manage.py scan_inbox BENUTZER complete 42 < bon.txt
```

Die Liste enthält Scan-ID, Eingang und Seitenzahl. Jede Seite ab 1 einzeln
abrufen. Überlappende Zeilen anhand der benachbarten Artikel nur einmal übernehmen.
Bei fehlenden oder unlesbaren Angaben den Scan offen lassen und nachfragen.
Vor dem Abschluss die Transkription wie unten prüfen. Der Abschluss verknüpft den
Einkauf und meldet seinen Prüfstatus. „Zu prüfen“ gesondert berichten.
Ein identischer Wiederholungsversuch erzeugt keinen weiteren Einkauf. Sind
dieselben Bilddateien in derselben Seitenreihenfolge bereits im Konto vorhanden,
führt der erneute Upload auch mit einer anderen Aufnahme-ID zum vorhandenen
Scan. Verworfene Scans werden bei diesem Vergleich übersprungen.
Erkennt der Abschluss anhand der Bonmerkmale einen vorhandenen bestätigten
Beleg, meldet er „Bereits vorhanden“ und verknüpft die neue Aufnahme mit diesem
Beleg. Die Fotos bleiben am Scan verfügbar und die Ausgabe wird nur einmal
erfasst.

## Papierbon erfassen

Für die unterstützten Papierbonlayouts von EDEKA E-Center, Netto Marken-Discount, REWE, ALDI SÜD, MPREIS, Ristorante Colosseo und Sport Wöll den Scan vollständig ablesen und den erfassten Text am Original prüfen. Kopf mit Markt und Adresse, Zeilenumbrüche, Stückzahlen, Beträge mit Vorzeichen, Endsumme und Bonfuß müssen aus dem Bon übernommen werden. Die geprüfte Transkription als UTF-8 außerhalb des Checkouts sichern.

Bei MPREIS den Firmenkopf, die Zeile „Filiale MPREIS“ mit Filialnummer, die Anschrift, den Verkaufsbon mit Steuerkennzeichen, ENDSUMME, Zahlung, Steuerblock und FIL/KAS/BON mit Datum und Uhrzeit übernehmen. Bereits erfasste Scans mit vollständigem Text lassen sich über „Neu auswerten“ zuordnen.

Beim Ristorante Colosseo die beiden Namenszeilen, Adresse, Tischzeile mit Datum, Rechnungs- und Steuernummernzeile, Menge, Einzel- und Zeilenpreis jeder Position, Netto-/Mehrwertsteuerzeilen und `Summe Eur` übernehmen. Einzel- und Zeilenpreise stehen in dieser Reihenfolge nebeneinander. Preisangaben mit Dezimalpunkt oder Dezimalkomma werden erkannt.

Für Sport Wöll in Pertisau Händlername, Straße, Postleitzahl mit Ort, Datum im Format `TT/MM/JJJJ` und `Bon` mit Bonnummer auf jeweils eigenen Zeilen erfassen. Auf die Bonnummer kann eine Zeitzeile im Format `Zeit: HH:MM` folgen. Das unterstützte Layout hat danach je Stück eine Zeile im Format `1x Artikel 12,34`. Danach folgen `Summe` mit dem Bonendbetrag und der gegebenenfalls vorhandene Bonfuß. Jeden Bon in einer eigenen Textdatei mit eigener Scan-Kennung importieren.

```sh
python manage.py import_scanned BENUTZER /privater/pfad/bon.txt \
  --source-id SCAN-KENNUNG --pdf /privater/pfad/bon.pdf
```

`--pdf` speichert das Scanoriginal zusammen mit dem Text. Für einen reinen Textimport kann die Option entfallen. Bei Wiederholungen dieselbe Scan-Kennung angeben. Die Belegansicht zeigt die erfasste Filiale, den Scantext und gegebenenfalls das Original. Die Monatsbeträge enthalten die bestätigten Belege der ausgewählten Händler einschließlich negativer Pfanderstattungen.

Die Einkaufsübersicht startet mit „Nur Netto“. Die Händlerauswahl gilt während der Anmeldung für Monatsübersicht, Belege, Ausgabendiagramme und Produktpreise. Belege ohne zugeordneten Händler erscheinen unter „Alle Händler“. Die Ausgaben auf der Startseite beziehen sich auf Netto.

## Gmail verbinden

1. In einem eigenen Google-Cloud-Projekt die Gmail API aktivieren, den OAuth-Zustimmungsbildschirm konfigurieren und einen OAuth-Client vom Typ **Desktopanwendung** anlegen. Die Clientdatei außerhalb des Checkouts auf der VM mit nur für den App-Betriebsbenutzer lesbaren Berechtigungen ablegen.
2. Einen separaten Fernet-Schlüssel mit `python -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())'` in einer geschützten Konsole erzeugen. Den Wert als `RAINER_GMAIL_ENCRYPTION_KEY` in die geheime Konfiguration für den Importdienst übernehmen und getrennt vom Datenbankbackup sichern.
3. Vom Browserrechner einen SSH-Tunnel mit `ssh -L 8765:127.0.0.1:8765 <VM>` öffnen. Auf der VM als App-Betriebsbenutzer mit der Dienstkonfiguration `python manage.py import_netto_gmail --owner <User-ID> --connect /privater/pfad/oauth-client.json` starten. Einmalig die ausgegebene Google-URL im Browser öffnen und das gewünschte Postfach autorisieren. Der OAuth-Client verwendet PKCE, einen zufälligen Statuswert und die feste lokale Rückleitung `http://127.0.0.1:8765/` über den Tunnel. Autorisierungs-URL, OAuth-Clientdatei und Schlüssel gehören in die private Betriebsumgebung.
4. `python manage.py import_netto_gmail --owner <User-ID>` manuell starten und den Importstatus in der App prüfen. Der Zeitplan kann denselben Befehl täglich oder stündlich als systemd-Oneshot-Dienst unter dem App-Betriebsbenutzer ausführen.

Der Abruf hat den Scope `gmail.readonly` und könnte damit technisch das ganze Postfach lesen. Er sucht nach PDF-Anhängen des exakten Netto-Absenders und verarbeitet die passenden `Netto_Kassenbon_*.pdf`-Anhänge. Der erste Lauf sucht rückwirkend. Folgeläufe verwenden einen zweitägigen Überlappungszeitraum. Für nachträglich eingespielte ältere E-Mails dient `--full`. Ein unterbrochener Lauf behält bereits importierte Belege. Nachrichten- und MIME-Teilkennung sowie der SHA-256-Hash des Originals verhindern weitere Kopien. Ein Format- oder Summenproblem landet in der Prüfliste. Die Google-Unterlagen erläutern den Lese-Scope und die Desktop-Autorisierung. [Gmail-Scopes](https://developers.google.com/workspace/gmail/api/auth/scopes), [OAuth für Desktopanwendungen](https://developers.google.com/identity/protocols/oauth2/native-app)

Der gleiche Abruf sucht auch nach Punktestandsmeldungen von `service@payback.de`. Unter „Einkäufe“ erscheint der zuletzt per HTML-Mail gemeldete PAYBACK-Stand mit Empfangszeit und Gegenwert (1 Punkt = 1 Cent). Er gilt unabhängig vom gewählten Einkaufszeitraum. Gespeichert werden Punktestand und Empfangszeit an der Gmail-Verbindung sowie die Nachrichtenkennung zur Duplikaterkennung. Beim Trennen entfällt dieser Gmail-Stand. Unabhängig davon bleiben über den [Chat-Import](../deploy/README.md#gmail-und-import-aus-dem-chat) eingelesene PAYBACK-Meldungen erhalten. Eine Einlösung wird erst mit der nächsten passenden Meldung sichtbar.

Im Google-Konto lässt sich der Zugriff widerrufen. `python manage.py import_netto_gmail --owner <User-ID> --disconnect` entfernt die lokale Autorisierung und die Gmail-Quellverweise. Die bisher importierten Belege bleiben verfügbar. Zum erneuten Verbinden und Reparieren eines widerrufenen oder abgelaufenen Tokens dient `--connect`. Der Gmail-Abruf läuft außerhalb des Webprozesses. Nach Ausfall des Postfachzugangs bleiben vorhandene Einkaufsdaten verfügbar.

Beim Erstimport wird ein bestätigter Beleg genau dann automatisch einem Urlaub zugeordnet, wenn das Kaufdatum einschließlich An- und Abreise in genau einen bestätigten Urlaub des Kontos fällt. Die Zuordnung und ein optionaler Kommentar zum ganzen Bon lassen sich am Beleg ändern oder entfernen. Neu auswerten behält beides bei.

Das optionale Häkchen „Garantiebeleg“ gilt für den gesamten Bon. Es ist unabhängig vom Kommentar und vom Urlaub und bleibt bei einer erneuten Auswertung erhalten. Neue Belege sind zunächst unmarkiert.

## Restaurantbesuche

Unter „Einkäufe“ lassen sich Restaurants verwalten und in der Belegbewertung auswählen. Die Besuche eines Restaurants zeigen verknüpfte Belege mit Rechnungsdatum und, sofern erfasst, der lokalen Rechnungszeit. Daraus lassen sich Ankunft und Aufenthaltsdauer nicht zuverlässig ableiten. Sterne (1 bis 5) und Bewertungskommentar können unabhängig voneinander leer bleiben. Hauptgerichte lassen sich pro Bonposition markieren und bewerten. Eine Zeile mit mehreren Portionen erhält eine gemeinsame Bewertung.

Für Scans von Landgasthof Hotel Fischerwirt und Gasthof Dorfwirt die geprüfte Transkription mit dem Restaurantnamen und der Anschrift auf getrennten Zeilen beginnen. Dann folgen „Rechnung NUMMER TT.MM.JJJJ HH:MM“, je Position „2x Gericht 8,00 16,00“ und abschließend „Summe 16,00“. Bei einer Einzelportion den Betrag als Einzel- und Zeilenpreis angeben. Das vollständige PDF einschließlich Steuer- und Zahlungsangaben mitgeben. Bestätigte Erstimporte verknüpfen das Restaurant anhand von Name und Adresse.

Unter „Restaurants“ können Besuche ohne Kassenbon separat erfasst werden. Auch mehrere Besuche am selben Tag sind möglich. Datum und Restaurant sind erforderlich, Beginn und Ende am selben Tag, Urlaub, Notiz, Sterne und Bewertungskommentar sind optional. Die Zeiten sind Ortszeiten. Ein Besuch ohne Bon erzeugt keine Ausgabe. Solange solche Besuche bestehen, bleibt das Restaurant vor dem Löschen geschützt.
