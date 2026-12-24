# Standorttagebuch auf Android

Unter „Standort & Akku“ → „WLAN-Orte einrichten“ einen Ort hinzufügen, WLAN übernehmen, Koordinaten per GPS oder manuell setzen und den Radius prüfen (Standard 150 m). Für den Serverzugriff genau einen Ort als Heimnetz markieren. Außerhalb der Aufzeichnung „Heimnetz prüfen“ wählen und anschließend auf der Startseite koppeln. Bei früher eingerichteten Heimnetzen unter „Standort & Akku“ direkt „Heimnetz-Koordinaten ergänzen“ wählen. WLAN-Name und Heimnetz-Auswahl sind vorbelegt. In der Web-App führen „Konto“ → „Android-App“ und der gleichnamige Link in der Zeitachse zu Download und Kopplung. Für den Server sind die Lunch-Migrationen bis einschließlich 0014 und für die Tageskarte das Modul Zeitachse erforderlich.

## Android Doze

Während einer laufenden Aufzeichnung pausiert die App die periodische Ortung, sobald Android Doze meldet. Ab Android 13 zählen auch gemeldete leichte Ruhephasen. Die App beendet eine laufende periodische Abfrage und gibt ihre CPU-Sperre frei. Nur Zeitfenster und Aufzeichnungsgrenzen dürfen im Ruhezustand wecken. GPS live bleibt separat.

Beim Ende der Einschränkung prüft die App, ob eine Messung fällig ist oder der letzte Standort mindestens eine Minute alt ist. Eine aktive WLAN- oder Sensorpause hat weiterhin Vorrang. Ein im Schlaf erkannter WLAN-Austritt wird beim Aufwachen nachgemessen. Android kann während eines Wartungsfensters kurz den aktiven Zustand melden. Das Tagebuch zeigt die beobachteten Phasen mit Akkustand separat, auch innerhalb eines WLAN-Aufenthalts. Eine unterbrochene Aufzeichnung belegt keine weitere Schlafdauer.

## WLAN-Aufenthalte

Während der Aufzeichnung prüft die App bei einer bekannten SSID die frische Position. Sie muss im Radius liegen und die gemeldete Unsicherheit darf höchstens 100 m und höchstens den Radius betragen. Bei mehreren passenden Orten zählt der nächstgelegene. Nur ein bestätigtes Heimnetz oder eine VPN-Verbindung ermöglicht die Synchronisation. Weitere Orte wie eine Ferienwohnung pausieren lediglich die Messungen.

Bei bestätigter Ankunft wird der letzte Punkt mit dem Beginn des Aufenthalts verknüpft. Der Vordergrunddienst wartet ohne GPS-Abfragen auf Androids WLAN-Ereignisse. Beim Verbindungsverlust beginnt eine Messung mit 5 m Zielgenauigkeit und bis zu 80 Sekunden Laufzeit. Auch bei Zeitablauf bleibt die beste frische Position erhalten. Bei einem WLAN-Abbruch im Haus kann eine zusätzliche Messung entstehen. GPS live hebt die Pause auf.

Abgeschlossene Aufenthalte werden mit Bezeichnung, Zeitgrenzen, Endgrund, Akkudaten und Verweisen auf vorhandene Messpunkte übertragen. Die SSID und die eingerichteten Referenzkoordinaten bleiben lokal. Nach einem Prozessabbruch wird ein offener Aufenthalt als unterbrochen markiert. Jeder Aufzeichnungsstart prüft den Standort erneut.

## Aufzeichnen

- „Manuell starten“ läuft 1, 2, 4, 8 oder 12 Stunden. Verlängern und Stoppen sind jederzeit möglich. Eine Benachrichtigung enthält die Stopp-Taste.
- „Zeitfenster einrichten“ gilt für die gewählten Wochentage in Ortszeit, auch über Mitternacht. Android benötigt für die Automatik Hintergrundstandort und gegebenenfalls die Freigabe für genaue Alarme. Bei Überlappung läuft die Aufzeichnung bis zum späteren Ende weiter. „Ganztägig“ umfasst die ausgewählten Kalendertage. Stoppen überspringt den Rest des laufenden Fensters.
- Der normale Track speichert alle 1, 2, 2,5, 5 oder 10 Minuten einen Punkt, auch bei gleicher Position. Bei Neueinrichtung sind 2,5 Minuten voreingestellt. Unter „Messungen“ zeigt die App für Stillstand und Bewegung jeweils die Verfügbarkeit an. Sind beide stromsparenden Wecksensoren nutzbar, kann die App nach zwei Minuten Ruhe die Messungen pausieren. Fehlt das Sensorpaar, kann die App stattdessen „Significant Motion“ und einen Beschleunigungsmesser verwenden. Dafür müssen reguläre Messungen über mindestens zwei Minuten höchstens 12 m Gesamtbewegung bei höchstens 20 m Ungenauigkeit zeigen. Anschließend prüft die App die Beschleunigung für drei Sekunden. Erst bei bestätigter Ruhe und aktivem Wecksensor pausiert GPS. Deutliche Bewegung löst sofort eine Messung aus, während Doze erst nach dem Aufwachen. Kleine Bewegungen können unerkannt bleiben. Beide Varianten erscheinen als Sensorpause im Messprotokoll. Ohne geeignete Sensoren gilt das normale Intervall. GPS live setzt die Ruheerkennung aus. Kurze Wege zwischen Messungen können fehlen. Der Energiesparmodus kann Messungen verzögern. Die Zielgenauigkeit beträgt 10, 20 oder 30 Meter. Gelingt sie innerhalb von 40 Sekunden nicht, bleibt die beste frische Messung mit ihrer Genauigkeit erhalten.
- „GPS live“ misst bei sichtbarem Bildschirm ungefähr sekündlich. Die Aufzeichnungsvariante schreibt auch ohne Timer ins Tagebuch. Nach dem ersten ausreichend genauen Punkt beträgt der Mindestabstand 5 Meter oder mehr, abhängig von der Genauigkeit beider Messungen. Am selben Ort wird nach fünf Minuten wieder eine ausreichend genaue Messung gespeichert. Nach einem Ortswechsel zählt auch die sofortige Rückkehr als neuer Punkt. Der Anzeigemodus schreibt keine zusätzlichen Punkte. Bereits laufende Timer bleiben aktiv.
- Die Akkuansicht zeigt die letzten 24 Stunden auf diesem Telefon. Der Stundenschnitt berücksichtigt mindestens 30 Minuten innerhalb von Aufzeichnungen ohne gemeldeten Stromanschluss. Andere Apps und der Bildschirm beeinflussen ihn ebenfalls.

## Übertragung und Tageskarte

Die Punkte bleiben verschlüsselt auf dem Gerät, bis der Server die jeweiligen IDs bestätigt. Vor der ersten Kopplung aufgezeichnete Punkte gehen an das anschließend gekoppelte Konto. Der WLAN-Name und die lokale 24-Stunden-Grafik bleiben auf dem Gerät. Ab APK 0.3.0 werden Messprotokolle mit dem Konto synchronisiert. Die App zählt ausstehende Standortpunkte und Messprotokolle getrennt.

Der Abgleich läuft manuell, optional ungefähr stündlich und bei Rückkehr ins Heim-WLAN oder Verbindung mit einem VPN. Für die WLAN-Erkennung muss Android den Netzwerknamen freigeben. Dazu Standort einschalten und für die Erkennung im Hintergrund ggf. „Immer zulassen“ wählen. Android kann Hintergrundjobs verzögern. Ohne Serververbindung bleibt der Abgleich vorgemerkt. Ein VPN garantiert keine erreichbare Route.

Die Tageskarte zeigt die Spur chronologisch. Der Schieberegler und die Pfeile gehen auch bei übereinanderliegenden Punkten durch die einzelnen Messzeiten. Pro gewähltem Punkt sind Zeiträume innerhalb von 60 Metern direkt anwählbar. Erst nach einer Messung außerhalb beginnt ein neuer Besuch. Das ist eine Näherung. Die Tagesgrenze liegt bei 100.000 Rohpunkten. Bei dichten Spuren wird nur ein Teil der Kreise gezeichnet, die Zeitnavigation behält alle darstellbaren Punkte. Punkte mit über 100 m Unsicherheit und isolierte unplausible Sprünge bleiben im Original erhalten. Bei fehlgeschlagener Messung oder mehr als 20 Minuten Abstand wird die Spur unterbrochen. Nur innerhalb derselben laufenden Aufzeichnung verbindet eine gestrichelte Gerade die bekannten Endpunkte, sofern die Entfernung plausibel ist. Ziehe die gestrichelte Linie zum gewünschten Zwischenpunkt und wähle „Wegpunkt speichern“. Pro Lücke ist ein manueller Wegpunkt möglich. Unter den Unterbrechungen kannst du ihn verschieben oder entfernen. Die gemessenen Punkte und Zeiten bleiben unverändert. Ruhephasen werden separat angezeigt und nicht überbrückt. Getrennte Aufzeichnungen bleiben getrennt. Drei nahe Punkte über mindestens zehn Minuten können einen Aufenthalt ergeben.

## Messdauer und Akku ab Version 0.3.0

Unter „Zeitachse“ den Tag wählen und „Messdauer & Akku“ öffnen. Erst diese eigene Seite fragt die Messprotokolle und ihre Statistik ab. „Zur Tageskarte“ führt zum ausgewählten Tag zurück. Erst der Abgleich überträgt die Messprotokolle. Alte Standortpunkte enthalten keine nachträglich rekonstruierbaren Messwerte. Für den Server ist die Migration lunch 0010 erforderlich.

- Die App protokolliert am Ende jedes Ortungsversuchs Zeitpunkt, Dauer in Millisekunden, Akkustand in Prozent, externen Stromanschluss, Intervall, Zielgenauigkeit, Ergebnis und gegebenenfalls gemeldete Genauigkeit sowie Punkt-ID. Fehlende Akkudaten bleiben leer.
- Im normalen Betrieb zählt die Zeit vom Start der Standortabfrage bis zum Ergebnis, Zeitlimit, fehlenden Anbieter oder Abbruch. Nach Erreichen des Zeitlimits kann es trotzdem einen weniger genauen Punkt geben.
- Bei GPS live mit Aufzeichnung sind die Zeit bis zur ersten Meldung, die Abstände zwischen protokollierten Live-Punkten und die restliche Zeit bis zum Verlassen getrennt gekennzeichnet. Die reine Anzeige erzeugt keine Messprotokolle. Ein abrupt beendeter Prozess kann einen offenen Versuch nicht mehr protokollieren.
- Die Dauer stammt aus der monotonen Geräteuhr. Sie misst die Wartezeit der App. Aus dem Akkustand des gesamten Telefons lässt sich der Anteil der App allein nicht ableiten. Gleichzeitige Live- und Intervallmessungen können sich zeitlich überschneiden.

## Höhen im Standorttagebuch

Zuerst den Server mit Migration 0014 aktualisieren, anschließend Android 0.4.2 installieren. Ältere Clients bleiben kompatibel.

Die App übernimmt die GPS-Höhe über dem WGS84-Ellipsoid und die vertikale Genauigkeit aus derselben Messung wie die Koordinaten. Liefert Android eine Meereshöhe, wird sie direkt übernommen. Andernfalls versucht die App ab Android 14 beim Synchronisieren eine Offline-Umrechnung. Der Server speichert die Herkunft der Meereshöhe und deren eigene Genauigkeit, soweit verfügbar. Alle Werte sind in Metern. Es gibt keine zusätzliche Standortabfrage. Fehlende Werte bleiben leer, auch bei älteren Punkten.
