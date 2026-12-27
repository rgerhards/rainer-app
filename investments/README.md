# Geldanlagen

Langzeitübersicht über Aktien, ETFs, Fonds, gemanagte Fonds/Vermögensverwaltungen,
Spar- und Bausparverträge sowie Tagesgeld bei mehreren Banken.

## Datenmodell

| Modell | Inhalt |
| --- | --- |
| `Institution` | Bank, je Konto eindeutig |
| `Depot` | Depot, Sparvertrag, Vermögensverwaltung, Versicherung … bei einer Bank mit optionaler Inhaberangabe |
| `DepotShare` | Widerrufbarer Lesezugriff für ein anderes App-Konto auf ein bestimmtes Depot |
| `Asset` | Einzelne Anlage mit Anlageklasse, optionaler ISIN, Sparrate und optionalem Einstandsdatum |
| `AdditionalPurchase` | Nachkauf mit optionalem Datum und eigenem Datumsstatus |
| `Valuation` | Stichtagswert in € (optional Stückzahl), höchstens einer je Anlage und Tag |
| `Transaction` | Einzahlung/Kauf, Auszahlung/Verkauf, ausgezahlter Ertrag, separat bezahlte Gebühr |
| `ImportRun` | Protokoll eines Imports; neu angelegte Werte und Buchungen verweisen darauf und lassen sich zurücknehmen |

Die Daten gehören dem erfassenden App-Konto. Die optionale Angabe „Depotinhaber“
ist ein Freitext, etwa für mehrere Personen. Berechtigungen werden getrennt
über Depotfreigaben vergeben.

Die Depotbewertung verwendet weiterhin Stichtagswerte. Das private Konto
`rainer` sieht separat die unbereinigten Xetra-Schlusskurse in Euro. Die
Kurse fehlen in Freigaben und verändern weder Bestand noch Einstand.

## Tageskurse

`python manage.py sync_eodhd` lädt je unterstützter aktiver ISIN einmal
die Tageskurse seit dem letzten Stand mit sieben Tagen Überlappung, maximal
ein Jahr zurück. Die Zuordnung steht in `management/commands/sync_eodhd.py`.
Ältere Kurse bleiben erhalten. Mit `--input-dir VERZEICHNIS` lassen sich
geprüfte EODHD-JSON-Dateien pro Kürzel (etwa ADS.json) offline einlesen.
Bei Fehlern einzelner Reihen bleiben die übrigen gespeichert. Status und
Fehlermeldungen mit `journalctl -u rainerapp-eodhd.service` prüfen.

Auf grfcloud das Token allein in /etc/rainerapp-eodhd.token (root, 0600)
ablegen. Die beiden deploy/rainerapp-eodhd.* nach /etc/systemd/system/
installieren, dann `systemctl daemon-reload` und
`systemctl enable --now rainerapp-eodhd.timer`. Der Timer startet um
22 Uhr deutscher Zeit und holt verpasste Läufe nach. Vor einem Rollback
auf Versionen ohne Import den Timer mit `systemctl disable --now rainerapp-eodhd.timer`
anhalten.

## Depotfreigaben

Im eigenen Depot unter „Freigaben“ den genauen Benutzernamen des Empfängers
eingeben. Das Ziel muss ein anderes aktives Rainer-App-Konto sein. Der
Empfänger öffnet das Depot unter „Mit mir geteilte Depots und Verträge“.
Er sieht Depotinhaber, Bank, Anlagen, Stichtagswerte und Buchungen in einer
Leseansicht. Notizen, Quellen und Buchungsreferenzen bleiben privat.
Geteilte Depots zählen ausschließlich beim erfassenden Konto zur
Gesamtübersicht. Änderungen, Freigaben, Agent-Schnittstelle und Importe
arbeiten weiterhin nur mit den eigenen Daten.

„Widerrufen“ beendet den Zugriff beim nächsten Aufruf. Beim Löschen des
Depots oder Empfängerkontos werden die zugehörigen Freigaben entfernt.

## Einstand und interaktive Diagramme

Unter „Anlage bearbeiten“ lässt sich für den aktuellen Bestand entweder der
durchschnittliche Einstand pro Stück oder der gesamte Einstand in Euro erfassen.
Nach Bestandsänderungen die Grundlage prüfen. Die Werte erzeugen keine Buchungen
und sind nur für das eigene Konto sichtbar. Keine automatische Übernahme aus Notizen.

„Einstand geschätzt“ kennzeichnet unsichere Angaben je Position. Sie fließen in
die Berechnung ein. Die Übersicht nennt die Anzahl der enthaltenen Schätzungen.
Die Markierung legt weder ein Kaufdatum noch eine Buchung an.

Das Einstandsdatum lässt sich unter „Anlage bearbeiten“ unabhängig vom
Einstandspreis erfassen. Der Status „unbekannt“ lässt das Datum frei.
„Geschätzt“ und „belegt“ erfordern ein Datum. Das Einstandsdatum erscheint
in der eigenen Übersicht und in der Anlagendetailansicht. Dort lassen
sich unter „Nachkäufe“ weitere Käufe mit jeweils eigenem Datum und Status
eintragen, bearbeiten und löschen. Nachkäufe dürfen frühestens am Einstandsdatum
liegen. Die Daten dienen der zeitlichen Einordnung.
Sie erzeugen keine Buchungen und ändern weder Stückzahl noch Einstand.
Kaufdaten und Nachkäufe sind nur für das eigene Konto sichtbar.

Der unrealisierte Gewinn ist der letzte erfasste Wert abzüglich Einstand.
Für den Stückpreis wird die positive Stückzahl desselben Stichtags verwendet.
Die Übersicht summiert nur offene, bewertete Positionen mit bekanntem Einstand.
Prozente beziehen sich auf die Summe ihrer Einstandswerte. Bei Einstand null
entfällt die Prozentangabe. Buchungsergebnisse und Jahresstatistik bleiben separat.

Der Chart verwendet erfasste Stichtage. Der Stückkurs entspricht dem Wert geteilt
durch die Stückzahl. Ein einzelner Punkt ergibt keinen Zeitvergleich. Die Zeiträume
enden beim jüngsten Stichtag. Auch freigegebene Depots zeigen ihren jeweiligen
Verlauf, ohne einen externen Kursdienst aufzurufen.

Im eigenen Börsen- und Stückkursdiagramm zeigt die waagerechte Linie den
heutigen durchschnittlichen Einstand ab dem Einstandsdatum. Bei unbekanntem
Datum gilt die Orientierungslinie für den gesamten sichtbaren Zeitraum.
Ein Gesamtbetrag wird dazu durch die letzte bekannte positive Stückzahl
des aktuellen Stichtags geteilt. Der Verlauf früherer Durchschnittspreise
wird nicht rekonstruiert. Senkrechte Linien markieren Einstand, Nachkäufe
und gebuchte Einzahlungen im Ausschnitt, geschätzte Termine gestrichelt.
Bei gleichem Datum hat der manuelle Termin Vorrang vor der Buchung.

## Statistik

- Wert einer Anlage an einem Tag = letzter Stichtagswert davor (fortgeschrieben),
  ab dem Auflösungsdatum 0 €. Werte älter als drei Monate werden angezeigt.
- Eingezahlt = Einzahlungen − Auszahlungen + separat bezahlte Gebühren.
- Gewinn = Wert − Eingezahlt + ausgezahlte Erträge, nur für Anlagen mit Buchungen.
- Jahresübersicht: Wertentwicklung = Jahresendwert − Vorjahreswert −
  Ein-/Auszahlungen + Erträge; Rendite als Näherung mit Einzahlungen zur Jahresmitte.
- Verlauf als Monatsendwerte (SVG, serverseitig), Aufteilung und Jahresendwerte
  nach Bank und Anlageklasse.

## Import (`rainer-geldanlagen/1`)

CSV (Semikolon oder Komma, Kopfzeile) oder JSON
`{"format": "rainer-geldanlagen/1", "quelle": "…", "eintraege": [ … ]}`.
Jede Zeile ist ein Stichtagswert (`typ=wert`) oder eine Buchung (`typ=buchung`);
die Felder sind auf der Importseite beschrieben. Zuordnung über ISIN oder
Bank + Depot + Anlage. Der Import ist alles-oder-nichts, kennt einen Probelauf,
erkennt doppelte Buchungen (Referenz oder gleiche Daten) und überschreibt
abweichende Stichtagswerte nur auf Wunsch.

## Agent-Schnittstelle

Für Agenten, die etwa im Browser Bankseiten oder PDF-Auszüge auslesen. Zugänge
werden unter „Agent-Zugänge“ (`core/agent_views.py`) mit Rechten je Modul
erstellt, laufen ab, sind widerrufbar und werden bei Passwort- oder
Faktorwechsel ungültig. Gespeichert wird nur ein HMAC des Tokens.

- `GET /geldanlagen/agent/api/anlagen/` – Recht `investments.read`
- `POST /geldanlagen/agent/api/import/` – Recht `investments.import`, JSON im
  Importformat, zusätzlich `nur_pruefen` und `ueberschreiben`. Neue Banken,
  Depots und Anlagen nur mit `investments.create`. Antwort 200 oder 422 mit
  Bericht.

Die Schnittstelle nimmt nur strukturierte Daten an. Bankzugangsdaten bleiben
beim Agenten bzw. der Person; die App speichert keine.
