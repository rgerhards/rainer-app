# Agentenzugriff auf den Reiseatlas

Unter „Agent-Zugänge“ im eigenen Konto lassen sich bei aktiviertem Reisemodul
zwei Rechte unabhängig voneinander vergeben. Jeder Aufruf braucht den Header
`Authorization: Bearer <Token>`. Für Schreibaufrufe kommt
`Content-Type: application/json` hinzu.

| Recht | Methode und Pfad | Inhalt |
|---|---|---|
| `vacations.atlas_read` | `GET /urlaubshistorie/atlas/api/catalog/` | Eigene Reiseziele, Reisen und Atlaseinträge |
| `vacations.atlas_write` | `POST /urlaubshistorie/atlas/api/entries/create/` | Eintrag an einem eigenen Reiseziel oder einer eigenen Reise anlegen |
| `vacations.atlas_write` | `PATCH /urlaubshistorie/atlas/api/entries/<id>/` | Felder eines eigenen Eintrags aktualisieren |

Der Katalog enthält `destinations` mit `id`, `title`, `description` und
`parent_id`, `vacations` mit `id`, `destination`, `start_date` und `end_date`
sowie `entries` mit `id`, `version`, `destination_id`, `vacation_id` und
den bearbeitbaren Feldern. Das Konto des Tokens bestimmt den Eigentümer.
Privatnotizen aus der Reisehistorie, Freigaben und fremde Reisen
einschließlich Gastfreigaben liegen außerhalb dieser Schnittstelle.

## Einträge schreiben

Eine eigene Reiseidee steht im Katalog als Ziel mit `is_idea=true`.
`as_guide` gibt an, ob sie zusätzlich bei den Reiseführern erscheint.
`focus` enthält die parallel markierten Themen. Die Liste darf leer sein.
Die Markierungen geben keine Reihenfolge vor. Ein Agent kann die gespeicherten
Links mit `PATCH` um Titel, Recherche und Ortsangaben ergänzen. Änderungen
an Originalen sind auch in freigegebenen Sammlungen sichtbar.

| Bereich | `kind` |
|---|---|
| Ortsrecherche | `guide` |
| Was tun? | `activity` |
| Orte zum Besuchen | `place` |
| Wanderungen und Ausflüge | `outing` |
| Klima und Reisezeit | `climate` |
| Unterkunft | `lodging` |
| Auto | `car` |
| Flug und Mietwagen | `flight` |
| Weitere Anreiseoptionen | `route` |
| Sonstige Idee | `idea` |

Für Klima pro Region einen eigenen Eintrag mit Ort, Quelle und Bezugszeitraum
anlegen. `climate` enthält zwölf mittlere Tageshöchstwerte in °C von Januar
bis Dezember.

Zum Anlegen eines Eintrags gibt der Agent entweder `destination_id` oder
`vacation_id` an. Die bearbeitbaren Felder sind `title`, `kind`, `body`,
`source`, `latitude`, `longitude`, `climate` und `day`. Koordinaten
werden als JSON-Zahlen oder `null` übergeben, Klimawerte als Liste von Zahlen
und ein Tag im Format `YYYY-MM-DD` oder als `null`. Der Server prüft dieselben
fachlichen Regeln wie im Webformular. Schreibdaten sind auf 64 KiB begrenzt.

Ein erfolgreicher Schreibaufruf gibt `id` und `version` zurück. Status
`201` steht für Anlegen und Status `200` für Aktualisieren. Bei einer
Aktualisierung sendet der Agent die zuletzt gelesene Version und die
geänderten Felder. Bei Erfolg steigt die Version. Bei einem Konflikt
antwortet der Server mit `409` und `version_conflict`. Ein Agent mit Leserecht
kann dann den Katalog erneut abrufen und die Änderung auf dem aktuellen
Stand prüfen.

```json
{
  "version": 1,
  "body": "Die Öffnungszeiten für den Reisetag sind geprüft."
}
```

Fehlende oder ungültige Tokens ergeben `401`, fehlende Rechte `403` und
unbekannte oder fremde Zielobjekte `404`. Beim Anlegen entsteht pro Aufruf
ein Eintrag. Bei einem Verbindungsabbruch kann ein Agent mit Leserecht vor
dem erneuten Aufruf im Katalog prüfen, ob der Eintrag schon angelegt wurde.
