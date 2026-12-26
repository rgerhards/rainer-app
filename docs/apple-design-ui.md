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

Seit dem zweiten Durchgang folgt die App dem hellen oder dunklen
Erscheinungsbild des Systems; einen eigenen Umschalter gibt es bewusst nicht.
Kartenkacheln (OpenStreetMap), die Weltkarte der Urlaubshistorie und
Routenfarben auf Karten bleiben hell, weil sie auf hellen Kartengrundlagen
lesbar sein müssen. Transparente Unschärfe gibt es nur für den mobilen Kopf als
schwebende Bedienebene, nie im Inhalt. Externe Schriften, Symbole, Bilder oder
zusätzliche Bibliotheken sind nicht nötig.

Die Prüfung des Skills ist separat im
[Sicherheitsbericht](apple-design-security-review.md) dokumentiert.

## Zweiter Durchgang am 2026-12-14

Grundlage: `Design improvement mode` des Skills, Linsen Accessibility, Visual
design und Interaction. Der vendorte Skill entspricht weiterhin dem geprüften
Upstream-Commit `244c446`; ein Update war nicht nötig.

- **Dunkles Erscheinungsbild.** Alle Farben laufen über semantische Tokens in
  `static/css/app.css`. `prefers-color-scheme: dark` setzt nur die Tokens neu.
  Canvas-Diagramme (Gasspeicher, Strompreis, Produktpreis, Gewicht) lesen ihre
  Farben beim Zeichnen aus `--chart-*` und zeichnen beim Wechsel des
  Erscheinungsbilds neu. Die Startseiten-Landschaft wechselt zu einer
  Abendvariante (`static/landscape-dusk.svg`) mit Mond und erleuchteten
  Fenstern; sie bleibt das eine prägende Bildelement der App.
- **Kontraste** (berechnet aus den Tokenwerten, WCAG): alle Text-/Flächenpaare
  der Tokens erreichen in hell und dunkel mindestens 4,5:1, darunter
  Primärschaltfläche hell 6,8:1 und dunkel 5,6:1. Feldränder (`--control-line`)
  sind Bedienelementgrenzen und liegen mit 3,3:1 bzw. 4,2:1 über 3:1.
  Erhöhter Kontrast hat für beide Erscheinungsbilder eigene Werte.
- **Navigation.** Die persönliche Ansicht gruppiert die Seitenleiste nach
  Themen. Auf schmalen Bildschirmen führt die untere Leiste direkt zu Heute,
  Aufgaben, Reisen und Zeitachse. „Mehr“ öffnet alle Ziele. Auf der kompakten
  Startseite führen Kacheln zu den gewählten Bereichen und „Menü“ zu allen Zielen.
- **Zurück-Links** sind einheitlich: Klasse `back-link`, Ziel als Text ohne
  Pfeilzeichen, das Chevron kommt aus CSS. Zeitachse und Tracks nutzen jetzt
  dasselbe Muster.
- **Segmentierte Auswahl** (`.segmented`) für Ansichten, Filter und Sortierung
  statt einer Reihe gleichrangiger Schaltflächen: Mittagessen-Verlauf und
  Urlaubshistorie. Auf dem Telefon als zweispaltiges Raster.
- **Bedien-Rückmeldung.** Kurze Übergänge für Hover und Auswahl, leichter
  Druckzustand bei Schaltflächen und Karten; bei `prefers-reduced-motion`
  vollständig abgeschaltet.
- **Kleinere Korrekturen.** Mittagessen-Aktionen stehen im Seitenkopf wie bei
  Einkäufen; Verlaufzeilen halten „Bearbeiten“ auf dem Telefon in derselben
  Zeile. Schlichte Inhaltskarten (`class="card"` ohne weitere Klasse) erhalten
  automatisch Innenabstand; die Zeitachsensuche nutzt die gemeinsamen
  Schaltflächen.

## Bausteine für neue Module

Neue Module sollen ohne eigene Farbwerte auskommen und damit automatisch hell,
dunkel und mit erhöhtem Kontrast funktionieren.

| Zweck | Baustein |
| --- | --- |
| Seitenkopf mit Aktionen | `header.page-heading` mit `h1` und `div.page-actions` |
| Zurück | `a.back-link` vor dem Seitenkopf, Text = Ziel („Einkäufe“) |
| Abschnitt | `section.card` (schlicht) oder `.card` mit `.card-heading` |
| Kennzahlen | `.summary-grid` mit `.card.stat`, Hauptwert `.stat-main` |
| Ansicht/Filter umschalten | `nav.segmented` mit Links, aktiver Link `aria-current` |
| Aktionen | `.button.primary` (eine je Bereich), `.button.secondary`, `.button.subtle` |
| Zeilenliste | `.receipt-rows`/`.receipt-row` oder eigene Liste mit `--separator` |
| Hinweise | `.notice`, `.warning`, Formularfehler `.errorlist` |
| Modulsymbol | Pfad in `templates/icon.html`, Kachelfarben `--tile-<key>-bg/-ink` |

Farbtokens: Flächen `--paper`, `--surface`, `--surface-secondary`, `--inset`;
Text `--ink`, `--muted`; Linien `--line`, `--separator`, `--control-line`;
Akzent `--green` (Text), `--accent-fill` mit `--on-accent` (gefüllte Flächen),
`--mint` (Auswahl); Rückmeldung `--warning-bg/-ink`, `--error-bg/-ink`;
Diagramme `--chart-series`, `--chart-grid`, `--chart-label`, `--chart-zero`,
`--chart-band`. Ein neues Modul ergänzt bei Bedarf eigene Tokens in beiden
Erscheinungsbildern, statt Hex-Werte in Regeln zu schreiben. Canvas-Skripte
lesen Farben mit `getComputedStyle(canvas).getPropertyValue("--chart-…")` in
der Zeichenfunktion und hören auf `matchMedia("(prefers-color-scheme: dark)")`.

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

## Validierung am 2026-12-14

Lokaler Entwicklungsserver mit SQLite und ausschließlich synthetischen Daten
(Belege, Mittagessen, Gerichte, Reisen, Gasspeicherwerte).

- 267 Django-Tests mit allen Modulen einschließlich Gesundheit bestanden
  (5 übersprungen). `collectstatic` ohne Befund.
- Chromium hell und dunkel bei 320, 390 und 1440 Pixeln über 15 Ansichten:
  kein horizontaler Dokumentüberlauf, keine JavaScript-Fehler. Bei 200 Prozent
  Wurzel-Schriftgröße und 390 Pixeln sechs Kernansichten ohne Überlauf.
- Mobiles Menü bei gescrollter Seite geöffnet, per Tab und Escape geschlossen,
  Fokus zurück auf der Menüschaltfläche.
- Nicht geprüft: Safari/iOS, echte Geräte, Screenreader, Gesundheitsdiagramme
  mit echten Messreihen im dunklen Erscheinungsbild.

## Rezeptbibliothek am 2026-12-14

Die Gerichte im Mittagessen-Modul sind zugleich die Rezepte; es gibt keine
zweite Liste. Neu sind Zutaten (eine pro Zeile), Zubereitungsschritte,
Portionen, Zeit, Quelle, Schlagwörter und Favoriten.

- **Liste**: Suche über Name, Zutaten und Schlagwörter, `nav.segmented` für
  Alle, Favoriten, Lange nicht gegessen und Zuletzt angelegt, Schlagwörter als
  `.tag`-Filter mit mindestens 32 Pixeln Höhe in einer umbrechenden Zeile.
- **Detail**: Zutaten mit Portionenrechner (Formular mit GET, funktioniert
  ohne JavaScript; Plus/Minus als 44-Pixel-Links), nummerierte Schritte,
  Notizen und eine Seitenkarte „Gegessen“ mit den letzten Einträgen. Auf dem
  Telefon steht die Seitenkarte unter dem Rezept.
- **Kochmodus**: größere Schrift, Zutaten und Schritte als abhakbare
  Checkbox-Zeilen (48 Pixel), erledigte Zeilen werden gedämpft und
  durchgestrichen. `cook-mode.js` hält über die Screen Wake Lock API den
  Bildschirm an, wo der Browser das erlaubt; sonst bleibt die Schaltfläche
  verborgen.
- Quellen werden nur bei `http(s)://` verlinkt, mit
  `rel="noopener noreferrer nofollow"`.

Geprüft mit Chromium hell und dunkel bei 320, 390 und 1440 Pixeln über Liste,
Suche, Detail mit Umrechnung, Kochmodus, Formular und Löschen: kein
horizontaler Überlauf, keine JavaScript-Fehler. Nicht geprüft: Safari/iOS
und der Wake Lock auf echten Geräten.
