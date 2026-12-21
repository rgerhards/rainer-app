# Geldanlagen

Langzeitübersicht über Aktien, ETFs, Fonds, gemanagte Fonds/Vermögensverwaltungen,
Spar- und Bausparverträge sowie Tagesgeld bei mehreren Banken.

## Datenmodell

| Modell | Inhalt |
| --- | --- |
| `Institution` | Bank, je Konto eindeutig |
| `Depot` | Depot, Sparvertrag, Vermögensverwaltung, Versicherung … bei einer Bank mit optionaler Inhaberangabe |
| `DepotShare` | Widerrufbarer Lesezugriff für ein anderes App-Konto auf ein bestimmtes Depot |
| `Asset` | Einzelne Anlage mit Anlageklasse, optionaler ISIN (Prüfziffer wird geprüft) und Sparrate |
| `Valuation` | Stichtagswert in € (optional Stückzahl), höchstens einer je Anlage und Tag |
| `Transaction` | Einzahlung/Kauf, Auszahlung/Verkauf, ausgezahlter Ertrag, separat bezahlte Gebühr |
| `ImportRun` | Protokoll eines Imports; neu angelegte Werte und Buchungen verweisen darauf und lassen sich zurücknehmen |

Die Daten gehören dem erfassenden App-Konto. Die optionale Angabe „Depotinhaber“
ist ein Freitext, etwa für mehrere Personen. Berechtigungen werden getrennt
über Depotfreigaben vergeben.

Bewertet wird bewusst über Stichtagswerte statt über Kurse: Das funktioniert für
gemanagte Fonds und Sparverträge genauso wie für Aktien, und die App braucht
keinen externen Kursdienst.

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
