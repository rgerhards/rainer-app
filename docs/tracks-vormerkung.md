# Tracks und Urlaubshistorie: spätere Ausbaustufe

## Ziel

Die eigenen aufgezeichneten Tracks sollen in der Rainer-App angezeigt und mit Urlauben verknüpft werden können. Tracks werden als eigenständige persönliche Daten geführt: Sie können auch unabhängig von einem Urlaub entstehen und später weiteren Funktionen dienen. Eine Reise kann mehrere Tracks enthalten; die Zuordnung muss überprüfbar und manuell änderbar sein. Datum und Ort können Zuordnungsvorschläge liefern, begründen aber für sich allein noch keine bestätigte Zuordnung.

## Karten

Für die spätere interaktive Darstellung eine Karte auf Basis von OpenStreetMap-Daten prüfen, beispielsweise mit Leaflet und einer geeigneten Kartenquelle. Die Quelle und ihre Nutzungsbedingungen, Quellenangaben, Kosten, Verfügbarkeit und Datenschutzwirkung bei Kachelanfragen sind vor der Umsetzung zu bewerten. Der öffentliche OSM-Kachelserver hat eine eigene Nutzungsrichtlinie; insbesondere sind Offline-Vorabdownloads dort nicht zulässig. Selbst gehostete Kacheln oder ein Anbieter mit passender Erlaubnis sind mögliche Alternativen.

## Qualitätssicherung vor Auswertung und Zuordnung

- Die GPX-Originaldateien unverändert und mit Quellenkennung aufbewahren. Korrekturen und abgeleitete Werte getrennt nachvollziehbar speichern.
- Import und Zuordnung wiederholbar gestalten und vorhandene Tracks anhand stabiler Quellen-IDs erkennen.
- GPS-Punkte und Zeitangaben auf fehlende oder unplausible Werte, zeitliche Sprünge, große Positionssprünge und Aufzeichnungsunterbrechungen prüfen. Auffälligkeiten sichtbar machen, nicht stillschweigend entfernen.
- Streckenlänge, Dauer, Geschwindigkeit und Höhenmeter auf Plausibilität untersuchen; insbesondere Fahrten oder technische Fehlaufzeichnungen nicht automatisch als Wanderleistung interpretieren.
- Mögliche doppelte oder überlappende Aufzeichnungen kennzeichnen und manuell prüfen. Kurze oder punktlose Tracks nicht ohne Sichtung verwerfen.
- Zuordnung zu Reisen zunächst als Vorschlag behandeln; unsichere Urlaubstermine und Tracks außerhalb eines Urlaubs berücksichtigen.
- Private Bewegungsdaten kontogebunden schützen; für Kartenanbieter nur notwendige Kartenkacheln abrufen und keine Trackdaten ohne gesonderte Entscheidung übertragen.

Die Prüfkriterien und Behandlung einzelner Auffälligkeiten werden bei der späteren Umsetzung anhand der vorhandenen Tracks gemeinsam konkretisiert. Eine automatische Bereinigung oder Bewertung ist noch nicht beschlossen.
