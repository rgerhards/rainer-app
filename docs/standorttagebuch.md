# Standorttagebuch auf Android

Unter „Standort & Akku“ das aktuelle Heim-WLAN auswählen und anschließend auf der Startseite koppeln. Die App verwendet die vorhandene Gerätekopplung von Mittagessen. Für den Server sind die Lunch-Migration 0009 und für die Tageskarte das Modul Zeitachse erforderlich.

## Aufzeichnen

- „Aufzeichnung starten“ läuft 1, 2, 4, 8 oder 12 Stunden. Verlängern und Stoppen sind jederzeit möglich. Eine Benachrichtigung enthält die Stopp-Taste.
- „Zeitfenster einrichten“ gilt für die gewählten Wochentage in Ortszeit, auch über Mitternacht. Android benötigt für die Automatik Hintergrundstandort und gegebenenfalls die Freigabe für genaue Alarme. Stoppen überspringt den Rest des laufenden Fensters.
- Der normale Track speichert alle 1, 2, 5 oder 10 Minuten einen Punkt, auch bei gleicher Position. Standard sind 5 Minuten. Die Verlangsamung auf 15 Minuten bei Stillstand ist optional. Kurze Wege zwischen Messungen können fehlen. Der Energiesparmodus kann Messungen verzögern. Die Zielgenauigkeit beträgt 10, 20 oder 30 Meter. Gelingt sie innerhalb von 40 Sekunden nicht, bleibt die beste frische Messung mit ihrer Genauigkeit erhalten.
- „GPS live“ misst bei sichtbarem Bildschirm ungefähr sekündlich. Die Aufzeichnungsvariante schreibt auch ohne Timer ins Tagebuch. Nach dem ersten ausreichend genauen Punkt beträgt der Mindestabstand 5 Meter oder mehr, abhängig von der Genauigkeit beider Messungen. Am selben Ort wird nach fünf Minuten wieder eine ausreichend genaue Messung gespeichert. Nach einem Ortswechsel zählt auch die sofortige Rückkehr als neuer Punkt. Der Anzeigemodus schreibt keine zusätzlichen Punkte. Bereits laufende Timer bleiben aktiv.
- Die Akkuansicht zeigt die letzten 24 Stunden auf diesem Telefon. Der Stundenschnitt berücksichtigt mindestens 30 Minuten innerhalb von Aufzeichnungen ohne gemeldeten Stromanschluss. Andere Apps und der Bildschirm beeinflussen ihn ebenfalls.

## Übertragung und Tageskarte

Die Punkte bleiben verschlüsselt auf dem Gerät, bis der Server die jeweiligen IDs bestätigt. Vor der ersten Kopplung aufgezeichnete Punkte gehen an das anschließend gekoppelte Konto. Der WLAN-Name und die lokale 24-Stunden-Grafik bleiben auf dem Gerät. Ab APK 0.3.0 werden Messprotokolle mit dem Konto synchronisiert. Die App zählt ausstehende Standortpunkte und Messprotokolle getrennt.

Der Abgleich läuft manuell, optional ungefähr stündlich und bei Rückkehr ins Heim-WLAN oder Verbindung mit einem VPN. Für die WLAN-Erkennung muss Android den Netzwerknamen freigeben. Dazu Standort einschalten und für die Erkennung im Hintergrund ggf. „Immer zulassen“ wählen. Android kann Hintergrundjobs verzögern. Ohne Serververbindung bleibt der Abgleich vorgemerkt. Ein VPN garantiert keine erreichbare Route.

Die Tageskarte zeigt die Spur chronologisch. Der Schieberegler und die Pfeile gehen auch bei übereinanderliegenden Punkten durch die einzelnen Messzeiten. Pro gewähltem Punkt sind Zeiträume innerhalb von 60 Metern direkt anwählbar. Erst nach einer Messung außerhalb beginnt ein neuer Besuch. Das ist eine Näherung. Die Tagesgrenze liegt bei 100.000 Rohpunkten. Bei dichten Spuren wird nur ein Teil der Kreise gezeichnet, die Zeitnavigation behält alle darstellbaren Punkte. Punkte mit über 100 m Unsicherheit und isolierte unplausible Sprünge bleiben im Original erhalten. Bei fehlgeschlagener Messung oder mehr als 20 Minuten Abstand wird die Spur unterbrochen. Nur innerhalb derselben laufenden Aufzeichnung verbindet eine gestrichelte Gerade die bekannten Endpunkte, sofern die Entfernung plausibel ist. Sie erzeugt keine Messpunkte. Getrennte Aufzeichnungen bleiben getrennt. Drei nahe Punkte über mindestens zehn Minuten können einen Aufenthalt ergeben.

## Messdauer und Akku ab Version 0.3.0

Unter „Zeitachse“ den Tag wählen und „Messdauer & Akku“ öffnen. Erst der Abgleich überträgt die Messprotokolle. Alte Standortpunkte enthalten keine nachträglich rekonstruierbaren Messwerte. Für den Server ist die Migration lunch 0010 erforderlich.

- Die App protokolliert am Ende jedes Ortungsversuchs Zeitpunkt, Dauer in Millisekunden, Akkustand in Prozent, externen Stromanschluss, Intervall, Zielgenauigkeit, Ergebnis und gegebenenfalls gemeldete Genauigkeit sowie Punkt-ID. Fehlende Akkudaten bleiben leer.
- Im normalen Betrieb zählt die Zeit vom Start der Standortabfrage bis zum Ergebnis, Zeitlimit, fehlenden Anbieter oder Abbruch. Nach Erreichen des Zeitlimits kann es trotzdem einen weniger genauen Punkt geben.
- Bei GPS live mit Aufzeichnung sind die Zeit bis zur ersten Meldung, die Abstände zwischen protokollierten Live-Punkten und die restliche Zeit bis zum Verlassen getrennt gekennzeichnet. Die reine Anzeige erzeugt keine Messprotokolle. Ein abrupt beendeter Prozess kann einen offenen Versuch nicht mehr protokollieren.
- Die Dauer stammt aus der monotonen Geräteuhr. Sie misst die Wartezeit der App. Aus dem Akkustand des gesamten Telefons lässt sich der Anteil der App allein nicht ableiten. Gleichzeitige Live- und Intervallmessungen können sich zeitlich überschneiden.
