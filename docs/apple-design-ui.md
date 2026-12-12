# Anwendung des Design-Skills auf die Rainer-App

## Ziel und Maßstab

Die persönliche Assistenz soll Einkäufe, Gesundheit und Alltagsdaten schnell
zugänglich machen. Die Landschaft auf der Startseite und die vorhandenen
Modulsymbole bleiben ihre visuellen Erkennungsmerkmale. Navigation und
Bedienelemente treten zugunsten der Inhalte zurück.

Angewendet wurde der geprüfte lokale [Apple Design Skill](../skills/apple-design/SKILL.md),
insbesondere `Design improvement mode`, `references/cross-platform.md`,
`references/tokens.md` und `references/web-build.md`. Die kompakte Fassung enthält
nicht die originalen HIG-Seiten. Die folgenden Werte und Umsetzungen sind
Projektentscheidungen für HTML/CSS, keine verifizierten Apple-Vorgaben.

## Umsetzung

- Neutrale gruppierte Flächen mit weißem Inhalt, grünen Primäraktionen und
  sichtbarer Auswahlmarkierung in der Navigation. Die Auswahl unterscheidet
  sich auch durch Schriftgewicht und eine seitliche Linie.
- Systemschrift mit relativer Ausgangsgröße, klarer Überschriftenhierarchie
  und größeren Beschriftungen für Schaltflächen, Formulare und Module.
- Gemeinsame Feld- und Schaltflächenränder, zurückhaltende Kartenschatten,
  sichtbarer Tastaturfokus und verstärkte Konturen bei `prefers-contrast: more`.
- Mindestens 44 CSS-Pixel hohe eigenständige Bedienelemente, insbesondere
  Gerichtsvorschläge, aufklappbare Bereiche, Zurück-Links und Checkbox-Zeilen.
  Das ist ein Projektziel für Touch-Bedienung, keine Behauptung über jedes
  Inline-Element oder eine vollständige Barrierefreiheitszertifizierung.
- Mobile Aktionsbeschriftungen bleiben sichtbar. Aktionen und Kartenüberschriften
  dürfen umbrechen; sehr schmale Formulare wechseln auf eine Spalte. Bei
  vergrößerter Schrift richten sich gepaarte Felder und kompakte Statistik-
  Karten nach dem verfügbaren Platz in `rem`. Lange deutsche Wörter dürfen
  umbrechen, statt die Seite horizontal zu vergrößern. Bis 370 Pixel Breite
  erscheinen Modullinks als einspaltige Zeilen.
- Sichere Bildschirmränder werden über CSS-Umgebungsvariablen berücksichtigt.
  Die Browser-Farbe passt zur neuen Navigationsfläche.

Desktop: Navigation links, Inhaltsbereich rechts. Mobil: kompakter Kopf mit
aufklappbarer vollständiger Navigation, darunter Inhalt und umbrochene Aktionen.
Die vorhandene Menülogik, Tastaturbedienung und Navigation ohne JavaScript
bleiben erhalten. Es wurden keine API-, Datenmodell- oder Authentifizierungs-
Änderungen vorgenommen; keine Migrationen oder zusätzliche Konfiguration nötig.

## Bewusste Grenzen

Die App bleibt ausdrücklich im hellen Farbschema. Ein vollständiges dunkles
Schema muss auch Modulansichten, Diagramme und Karten einschließen; eine bloße
Umfärbung der gemeinsamen Variablen würde dafür nicht ausreichen. Es wurden
keine Animationen oder transparenten Unschärfeeffekte eingeführt. Externe
Schriften, Symbole, Bilder oder zusätzliche Bibliotheken sind nicht nötig.

Die Prüfung des Skills ist separat im
[Sicherheitsbericht](apple-design-security-review.md) dokumentiert.

## Validierung am 2026-12-12

Ausgeführt in der lokalen Ubuntu-24.04-WSL2-VM, in einer separaten kurzlebigen
Docker-App mit PostgreSQL 17 auf tmpfs und eigenem internem Netzwerk. Verwendet
wurden ausschließlich synthetische Konten, Belege, Mittagessen und Energiewerte.
Der vorhandene VM-Gast blieb erhalten; die Tests liefen nicht auf dem Windows-
Host oder auf Produktivsystemen.

- 70 bestehende Django-Tests bestanden: Modulstartseiten, Einkaufsansichten,
  Mittagessen/Gerichte, Urlaubsdetails, Tracks, Timeline-Fallback und
  Gesundheitsdiagramm-Ansichten. Django-Systemprüfung ohne Befund.
- Chromium: 33 Ansichtsprüfungen bei 320, 390 und 1440 Pixeln, ohne horizontalen
  Dokumentüberlauf oder JavaScript-Fehler. Zusätzlich anonyme Anmeldung geprüft.
- Zwölf Prüfungen mit 200 Prozent Wurzel-Schriftgröße. Zunächst gefundene
  Überläufe in schmalen Ansichten wurden korrigiert; alle acht betroffenen
  schmalen Fälle anschließend erneut ohne Überlauf geprüft. Auch aufgeklappte
  Startseiteneinstellungen und Produktzuordnung bei 390 Pixeln bestanden.
- Menü per Enter geöffnet, per Tab zum Navigationslink gewechselt, per Escape
  geschlossen und Fokus zurückgegeben; Navigation zu Einkäufen erfolgreich.
  Forced-Colors- und Reduced-Motion-Medienmodi wurden zusätzlich aktiviert.
- Tatsächliche Browser-Kontraste: Primärschaltfläche 6,83:1, ausgewählte
  Navigation 10,14:1, sekundäre Navigationsbeschriftung 5,34:1. Dies sind
  gemessene repräsentative Paare, kein vollständiges Kontrastaudit aller Module.
- `collectstatic --noinput`: 38 statische Dateien erfolgreich gesammelt.
- Unabhängige Prüfung der Skill-Einbindung und Code-Review der UI-Änderungen.

Screenshots, Harness und Laufprotokolle verbleiben außerhalb des Repositories.
Die Browserprüfung deckt Chromium ab; Safari/iOS, reale Safe-Area-Hardware und
Screenreader wurden nicht getestet. Verdoppelte Wurzel-Schriftgröße ist ein
Textvergrößerungstest, kein Ersatz für jeden Browser-Zoom-Modus.
