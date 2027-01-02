# Standorttagebuch auf Android

Die serverseitige Auswertung für die Tageskarte ist in [Auswertung des Standorttagebuchs in der Zeitachse](zeitachse-algorithmus.md) beschrieben.

Unter „Standort & Akku“ → „Bekannte Orte“ einen Ort hinzufügen, WLAN übernehmen, Koordinaten per GPS oder manuell setzen und den Radius prüfen (Standard 150 m). Für den Serverzugriff genau einen Ort als Heimnetz markieren. Außerhalb der Aufzeichnung „Ort prüfen“ wählen und anschließend auf der Startseite koppeln. Bei früher eingerichteten Heimnetzen unter „Standort & Akku“ direkt „Heimnetz-Koordinaten ergänzen“ wählen. WLAN-Name und Heimnetz-Auswahl sind vorbelegt. In der Web-App führen „Einstellungen“ → „Geräte und Daten“ → „Android-App“ und der gleichnamige Link in der Zeitachse zu Download und Kopplung. Für den Server sind die Lunch-Migrationen bis einschließlich 0016 und für die Tageskarte das Modul Zeitachse erforderlich.

## Erweiterte Android-Diagnose ab 0.5.5

Unter „Standort & Akku → Messungen“ folgt die Diagnose zunächst dem Schalter „Auch im Heimnetz messen“. Wer die Diagnose separat ein- oder ausschaltet, behält diese Wahl unabhängig vom Heimnetztest. Während einer laufenden Aufzeichnung gilt die Diagnose auch unterwegs. Abschalten beendet die Erfassung. Bereits gespeicherte Ereignisse bleiben für die Synchronisation vorgemerkt.

Unter „Zeitachse → Messdauer & Akku → Android-Diagnoseprotokoll“ stehen Empfangszeiten von Bildschirm-, Entsperr-, Stromversorgungs-, Energiespar- und Doze-Meldungen sowie Beginn und Ende periodischer Messversuche. Die beiden Doze-Werte sind unabhängige Momentaufnahmen beim Empfang. Meldungen können verspätet eintreffen. Der Energiesparmodus ist weder ein Nachweis für Quick Doze noch eine Anzeige der Einstellung „Intelligenter Akku“.

Bei ausgeschaltetem Bildschirm wird, soweit vorhanden, der stromsparende Einmalsensor für deutliche Bewegung aktiviert. Nach dem Auslösen kann er erst beim nächsten Doze-Wechsel oder Ausschalten des Bildschirms erneut aktiviert werden. Ein fehlender Eintrag beweist keinen Stillstand. Die Diagnose selbst fordert weder GPS noch zusätzliche Alarme an und ändert keine Energiespareinstellungen. Ereignisse liegen bis zur Bestätigung verschlüsselt in der lokalen Warteschlange. Sie enthalten keine Koordinaten oder Nachrichteninhalte.

## Aktivitätserkennung ab 0.6.1

Unter „Messungen“ sind beide Optionen zunächst ausgeschaltet. „Aktivitätswechsel protokollieren“ benötigt Google Play-Dienste und ab Android 10 die Berechtigung für körperliche Aktivität. Während einer Aufzeichnung werden Beginn und Ende von Gehen, Laufen, Radfahren, Fahrzeugfahrt und Stillstand erfasst. Unter „Messdauer & Akku“ im Android-Diagnoseprotokoll stehen die geschätzte Übergangszeit und die Verzögerung bis zum Empfang in der App. Die Gerätezustände gelten für den Empfang. Für separate Doze-Ereignisse zusätzlich die erweiterte Android-Diagnose einschalten.

„Bei Bewegungsbeginn und Fahrtende Standort messen“ kann eine Sensorpause beenden und eine Messung vorziehen. Der Bewegungsbeginn darf höchstens zwei Minuten zurückliegen. Seit dem letzten Messstart muss mindestens eine Minute vergangen sein. Laufende Messungen und WLAN-Pausen haben bei gewöhnlicher Bewegung Vorrang. Für Fahrzeugereignisse gelten ab 0.7.13 die unten beschriebenen Ausnahmen. Stillstand allein pausiert keine Messung. Ohne Aktivitätsmeldungen läuft der bisherige Zeitplan weiter. Vor der Nutzung den Server einschließlich Migration 0018 aktualisieren.

## Passive Aktivitätsdiagnose ab 0.6.4

Unter „Standort & Akku → Messungen“ lässt sich „Aktivität passiv protokollieren“ unabhängig von den Aktivitätswechseln einschalten. Die Option ist zunächst aus. Sie benötigt die Berechtigung für körperliche Aktivität und gilt nur während einer laufenden Aufzeichnung. Der Status zeigt, ob die Anmeldung gelungen ist und wann die letzte Stichprobe eingetroffen ist.

Die App nutzt den [passiven Modus der Google Play-Dienste](https://developers.google.com/android/reference/com/google/android/gms/location/ActivityRecognitionClient) mit `Long.MAX_VALUE`. Eine aktive Anforderung im 150-Sekunden-Takt könnte das Gerät wecken. Deshalb gelten 150 Sekunden nur als Mindestabstand zwischen den Erkennungszeiten gespeicherter Stichproben. Ohne weitere Anfragen auf dem Gerät können Stichproben ganz ausbleiben. Dadurch lässt sich kein verlässlicher Takt einer aktiven Abfrage ableiten.

Die Stichprobe löst keine Ortung aus und beeinflusst den Messtakt und die Doze-Regeln der Version 0.6.3 nicht. Sie wird über das vorhandene Diagnoseprotokoll synchronisiert. „Messdauer & Akku → Android-Diagnoseprotokoll“ zeigt gemeldete Aktivitäten mit Konfidenzwerten von 0 bis 100, geschätzter Erkennungszeit und Empfangsverzögerung. Die Werte müssen sich nicht zu 100 addieren. Die Gerätezustände beziehen sich auf den Empfang. Vor dem Einsatz den Server einschließlich Migration 0021 aktualisieren.

## Android Doze

Ab Version 0.5.3 unterscheidet die App die von Android gemeldeten Doze-Stufen. Bei Light Doze (ab Android 13 separat erkennbar) laufen die normalen Messversuche weiter. Der Wechsel dorthin beendet eine laufende Ortung nicht. Light Doze allein ist kein Stillstand und erzeugt keine Lücke in der Karte. Bestätigte WLAN- und Sensorpausen gelten weiter.

In Deep Doze pausiert der periodische Messtakt normalerweise. Ohne eine der unten beschriebenen Ausnahmen endet eine laufende Abfrage beim Wechsel in Deep Doze. Die App behält eine bereits verfügbare Position und gibt die CPU-Sperre frei.

Ab APK 0.6.3 gibt es ab Android 12 zusätzlich „Einzelmessung bei Bewegung auch in Deep Doze“. Die Option ist zunächst aus und setzt beide Aktivitätsschalter voraus. Ein frischer Bewegungsbeginn darf dann auch in Deep Doze einen einzelnen Versuch auslösen. Eine laufende Messung bei erkannter Bewegung darf innerhalb ihres ursprünglichen Limits fertig werden. Android begrenzt die Standortanfrage auf 40 Sekunden, beim Verlassen eines bestätigten Orts auf 80 Sekunden. Während Deep Doze setzt die App dafür keine CPU-Sperre und keinen zusätzlichen Wecker. Das Ergebnis kann fehlen. Wenn Android die App erst später wieder ausführt, kann das Protokoll eine längere Zeit bis zum Abschluss anzeigen. Unterdrückte Versuche erscheinen mit Grund im Android-Diagnoseprotokoll. Ein bereits geplanter Messalarm darf nach einem Prozessverlust bei weiterhin gültiger Aufzeichnung versuchen, den Dienst wiederherzustellen. Android kann den Start ablehnen.

Ab Android 12 ist unter „Messungen“ die experimentelle Option „Bei Autofahrten auch in Deep Doze messen“ standardmäßig eingeschaltet. Eine erkannte Autofahrt oder die Verbindung mit einem bekannten Fahrzeug genügt für die Ausnahme. Die App verwendet das konfigurierte Intervall der Abfahrtsphase und anschließend den normalen Messtakt. Die Ausnahme endet bei bestätigtem Fahrtende, fehlender Bestätigung oder spätestens 15 Minuten nach dem letzten bestätigten Einstieg beziehungsweise Verbindungsaufbau. Doze bleibt aktiv und Android kann Messungen verzögern oder verhindern.

Vor der Verteilung von APK 0.7.33 zuerst den Server einschließlich lunch-Migration 0031 aktualisieren. Bei aktiver Android-Diagnose markieren `drive_request` und `drive_release` Beginn und Ende der GPS-Anfrage. Sie belegen noch keinen Standort. Die Messungen unter `deep_drive` zeigen Ergebnis, Sollintervall, Zeitabweichung und verpasste Intervalle. Die App akzeptiert nur frische GPS-Positionen innerhalb der eingestellten Zielgenauigkeit. Sie fordert weder eine Ausnahme von der Akkuoptimierung noch einen zusätzlichen Wecker an. Android begrenzt die Laufzeit der Anfrage auch dann, wenn die App schläft.

Ab 0.6.3 speichern Standortpunkte, Messungen, Ruhephasen und Diagnoseereignisse die APK-Version bei ihrer Entstehung. Ältere Datensätze bleiben ohne Versionsangabe.

Nur Zeitfenster und Aufzeichnungsgrenzen dürfen im Ruhezustand wecken. GPS live bleibt separat. Die App fordert keine Ausnahme vom Energiesparen an und ändert die Android-Einstellungen nicht.

Unter „Messdauer & Akku“ stehen für periodische Versuche der geplante und tatsächliche Start, die Verzögerung, der Auslöser und die Doze-Stufen bei Start und Ende. Die Verzögerung wird mit einer monotonen Uhr einschließlich Schlafzeit gemessen. Ganze zusätzlich verstrichene Intervalle zählen als verpasst. Die App holt sie nicht in Serie nach. Gewollte Pausen werden separat protokolliert. Das Protokoll kann eine Verzögerung zeigen, die Ursache lässt sich daraus allein nicht bestimmen. Ohne späteren Messversuch, etwa nach einem Prozessabbruch, ist die Zahl ausgefallener Intervalle unbekannt. Ältere Doze-Einträge bleiben ohne Zuordnung zu einer Stufe erhalten.

Beim Ende der Einschränkung prüft die App, ob eine Messung fällig ist oder der letzte Standort mindestens eine Minute alt ist. Eine aktive WLAN- oder Sensorpause hat weiterhin Vorrang. Ein im Schlaf erkannter WLAN-Austritt wird beim Aufwachen nachgemessen. Android kann während eines Wartungsfensters kurz den aktiven Zustand melden. Das Tagebuch zeigt die beobachteten Phasen mit Akkustand separat, auch innerhalb eines WLAN-Aufenthalts. Eine unterbrochene Aufzeichnung belegt keine weitere Schlafdauer.

## Bekannte Orte im Web und auf Android

Ab Android 0.7.18 lässt sich ein Ort unabhängig von seinen WLANs benennen. „Als Zuhause festlegen“ bestimmt das Heimnetz für den Abgleich. Der Name kann beispielsweise „Haus im Grünen“ sein. Umbenennen erhält die Zuordnung der Bereiche. Vergangene Aufenthalte zeigen weiterhin die damaligen Namen und Positionen.

Die App bestätigt den Ort, wenn das Handy mit einem seiner WLANs verbunden ist und eine ausreichend genaue, aktuelle Position in mindestens einem seiner Kreise liegt. Für Haus und Garten im selben WLAN können zwei kleine Kreise sinnvoller sein als ein großer, der auch eine Straße erfasst. Ein einzelner Kreis braucht keinen Namen. Für einen anderen Ort mit gleichem WLAN-Namen, etwa eine Wohnung in München, einen eigenen Ort anlegen. Passen mehrere Orte zur Messung, bleibt die Zuordnung offen. Bei mehreren möglichen Bereichen desselben bestätigten Orts wird nur der Ort vermerkt.

Je Ort sind bis zu acht WLAN-Namen möglich. Jeder Name steht in einer eigenen Zeile. Groß- und Kleinschreibung und Leerzeichen zählen. Beim Wechsel in ein anderes WLAN prüft die App den Standort erneut. Die Einstellung zur Aufzeichnungspause gilt für alle WLANs und Bereiche des Orts. Während einer solchen Pause wird ein Wechsel zwischen Kreisen im selben WLAN nicht laufend vermessen.

Vor dem Einrichten mehrerer WLANs alle Telefone aktualisieren. Ältere Versionen kennen nur den ersten WLAN-Namen. Beim Abgleich solcher Geräte erhält der Server weitere Namen und verhindert das Löschen eines Orts mit mehreren WLANs oder das Ersetzen seines ersten Namens. Für diese Änderungen die Webansicht oder die neue App verwenden.

Unter „Zeitachse“ → „Bekannte Orte“ lassen sich Orte und ihre Bereiche anlegen, bearbeiten und löschen. Der nächste vollständige Abgleich über das bestätigte Heimnetz oder VPN übernimmt vorhandene Android-Orte und verteilt Änderungen. Der kleine Diagnoseabgleich überträgt keine Stammdaten. Beim Ändern oder Entfernen des Heimnetzes kann für den nächsten Abgleich ein VPN nötig sein.

Nur ausdrücklich eingerichtete Orte werden einschließlich WLAN-Name, Koordinaten, Radius, Messpause und Heimnetzkennzeichnung im Webkonto gespeichert. Keine WLAN-Passwörter eingeben. Die Liste enthält keine automatisch beobachteten Netze. Vergangene Besuche behalten ihre damaligen Angaben.

Unabhängige Änderungen verschiedener Orte werden zusammengeführt. Bei konkurrierenden Änderungen eines Orts oder zwei verschiedenen Heimnetzen zeigt Android unter „Bekannte Orte“ beide Listen zur Auswahl an. Erst die bestätigte Entscheidung ersetzt eine Liste. Bei gleichzeitigen Webänderungen schützt die angezeigte Version vor versehentlichem Überschreiben.

## Optionale WLAN-Diagnose

Ab 0.7.2 unter „Standort & Akku“ → „Messungen“ den eigenen Schalter „WLAN-Verbindungen protokollieren“ aktivieren. Er ist zunächst aus, bleibt nach Neustart wie eingestellt und funktioniert unabhängig von „Erweiterte Android-Diagnose“. Nur während einer Aufzeichnung werden bereits verbundene Netze, neue Verbindungen, nachträglich lesbare Namen und Trennungen protokolliert. Ausschalten beendet die Beobachtung. Bereits erfasste Ereignisse bleiben für die Synchronisation erhalten. Vor Verwendung den Server einschließlich Migration 0024 aktualisieren.

In „Zeitachse“ → „Messdauer & Akku“ → Android-Diagnoseprotokoll die Kennung mit Fahrzeugbeginn und -ende über mehrere Fahrten vergleichen. Sie wird mit einem installationsgebundenen Schlüssel aus dem WLAN-Namen gebildet. Gleiche Namen teilen sich eine Kennung, auch bei verschiedenen Standorten. „Bekannt“ bezieht sich nur auf die gespeicherten WLAN-Namen. Eine Übereinstimmung bestätigt weder einen Ort noch ein Fahrzeug. Diagnoseereignisse enthalten weder WLAN-Name noch Geräteadressen. Nach Neuinstallation kann die Kennung wechseln.

Die Diagnose beobachtet passiv von Android gemeldete WLAN-Verbindungen, auch ohne Internet. Sie sucht keine Netze und startet keine Standortmessungen. Android kann die Kennung verbergen oder eine Fahrzeugverbindung ganz ausblenden. Bei fehlendem Namen erscheint das Verbindungsereignis ohne Kennung.

## WLAN-Aufenthalte

Während der Aufzeichnung prüft die App bei einer bekannten SSID die frische Position. Sie muss im Radius liegen und die gemeldete Unsicherheit darf höchstens 100 m und höchstens den Radius betragen. Bei mehreren möglichen Orten einschließlich der Positionsunsicherheit läuft die Messung weiter. Ein WLAN-Name allein genügt nie.

Für mehrere Räume im Rathaus denselben Ort öffnen und „Bereich hinzufügen“ wählen. Für verschiedene Filialen mit gleichem WLAN jeweils einen eigenen Ort anlegen. „Standortmessung an diesem Ort pausieren“ ist auch für bisherige Orte standardmäßig aktiv. Den Schalter über einen bestehenden Bereich ändern. Er gilt für den gesamten Ort. Ausgeschaltet bleibt der normale Messbetrieb einschließlich der Stillstandserkennung aktiv und es entsteht keine WLAN-Ruhephase. Die Heimnetzfreigabe für den Abgleich bleibt unabhängig davon. Nur ein bestätigtes Heimnetz oder eine VPN-Verbindung ermöglicht die Synchronisation. Weitere Orte wie eine Ferienwohnung pausieren lediglich die Messungen.

Bei bestätigter Ankunft wird der letzte Punkt mit dem Beginn des Aufenthalts verknüpft. Der Vordergrunddienst pausiert die regulären GPS-Abfragen bis zum WLAN-Austritt. Seit APK 0.7.2 wartet die App bei einem Verbindungsverlust an einem bestätigten Ort bis zu 15 Sekunden. Kehrt dasselbe WLAN vor Ablauf zurück, läuft der Aufenthalt ohne neue Messung weiter. Ein anderes WLAN oder ein erkannter Fahrtbeginn bei getrennter Verbindung beendet die Wartezeit sofort. Für die Fahrt gilt die Option „Bei Bewegungsbeginn und Fahrtende Standort messen“ und ein höchstens zwei Minuten alter Fahrzeugbeginn ohne nachfolgendes Ende oder andere Aktivität. Die Wartezeit weckt das Telefon nicht. Android kann die Ausführung im Schlaf verzögern. Die bisherigen Doze-Regeln gelten weiterhin.

Die erweiterte Diagnose meldet Beginn, Wiederverbindung, Ablauf, Netzwechsel oder Abfahrt ohne WLAN-Namen. Vor der APK den Server mit Migration 0023 aktualisieren. Bei bestätigtem Verlassen beginnt eine Messung mit 5 m Zielgenauigkeit und bis zu 80 Sekunden Laufzeit. Auch bei Zeitablauf bleibt die beste frische Position erhalten. Bei einem WLAN-Abbruch im Haus kann eine zusätzliche Messung entstehen. GPS live hebt die Pause auf.

Abgeschlossene Aufenthalte werden mit Bezeichnung, Zeitgrenzen, Endgrund, Akkudaten und Verweisen auf vorhandene Messpunkte übertragen. Der Besuch selbst enthält keine SSID. Ab Servermigration 0022 und APK 0.7.0 enthält der Besuch die Orts-ID und bei eindeutigem Bereich dessen hinterlegten Mittelpunkt, Radius und optionalen Namen. Die Zeitachse zeigt diese Referenzposition als POI. Bei mehreren möglichen Räumen desselben Orts erscheint nur der Ort in der Liste. Während der Pause verfolgt die App keine Raumwechsel. Nach einem Prozessabbruch wird ein offener Aufenthalt als unterbrochen markiert. Jeder Aufzeichnungsstart prüft den Standort erneut.

## Aufzeichnen

- „Manuell starten“ läuft 1, 2, 4, 8 oder 12 Stunden. Verlängern und Stoppen sind jederzeit möglich. Eine Benachrichtigung enthält die Stopp-Taste.
- „Zeitfenster einrichten“ gilt für die gewählten Wochentage in Ortszeit, auch über Mitternacht. Android benötigt für die Automatik Hintergrundstandort und gegebenenfalls die Freigabe für genaue Alarme. Bei Überlappung läuft die Aufzeichnung bis zum späteren Ende weiter. „Ganztägig“ umfasst die ausgewählten Kalendertage. Stoppen überspringt den Rest des laufenden Fensters.
- Der normale Track speichert alle 1, 2, 2,5, 5 oder 10 Minuten einen Punkt, auch bei gleicher Position. Bei Neueinrichtung sind 2,5 Minuten voreingestellt. Unter „Messungen“ zeigt die App für Stillstand und Bewegung jeweils die Verfügbarkeit an. Sind beide stromsparenden Wecksensoren nutzbar, kann die App nach zwei Minuten Ruhe die Messungen pausieren. Fehlt das Sensorpaar, kann die App stattdessen „Significant Motion“ und einen Beschleunigungsmesser verwenden. Dafür müssen reguläre Messungen über mindestens zwei Minuten höchstens 12 m Gesamtbewegung bei höchstens 20 m Ungenauigkeit zeigen. Anschließend prüft die App die Beschleunigung für drei Sekunden. Erst bei bestätigter Ruhe und aktivem Wecksensor pausiert GPS. Deutliche Bewegung löst sofort eine Messung aus, während Deep Doze erst nach dem Aufwachen. Kleine Bewegungen können unerkannt bleiben. Beide Varianten erscheinen als Sensorpause im Messprotokoll. Ohne geeignete Sensoren gilt das normale Intervall. GPS live setzt die Ruheerkennung aus. Kurze Wege zwischen Messungen können fehlen. Der Energiesparmodus kann Messungen verzögern. Die Zielgenauigkeit beträgt 10, 20 oder 30 Meter. Gelingt sie innerhalb von 40 Sekunden nicht, bleibt die beste frische Messung mit ihrer Genauigkeit erhalten.
- „GPS live“ misst bei sichtbarem Bildschirm ungefähr sekündlich. Die Aufzeichnungsvariante schreibt auch ohne Timer ins Tagebuch. Nach dem ersten ausreichend genauen Punkt beträgt der Mindestabstand 5 Meter oder mehr, abhängig von der Genauigkeit beider Messungen. Am selben Ort wird nach fünf Minuten wieder eine ausreichend genaue Messung gespeichert. Nach einem Ortswechsel zählt auch die sofortige Rückkehr als neuer Punkt. Der Anzeigemodus schreibt keine zusätzlichen Punkte. Bereits laufende Timer bleiben aktiv.
- Die Akkuansicht zeigt die letzten 24 Stunden auf diesem Telefon. Der Stundenschnitt berücksichtigt mindestens 30 Minuten innerhalb von Aufzeichnungen ohne gemeldeten Stromanschluss. Andere Apps und der Bildschirm beeinflussen ihn ebenfalls.

## Übertragung und Tageskarte

Die Punkte bleiben verschlüsselt auf dem Gerät, bis der Server die jeweiligen IDs bestätigt. Vor der ersten Kopplung aufgezeichnete Punkte gehen an das anschließend gekoppelte Konto. Die lokale 24-Stunden-Grafik bleibt auf dem Gerät. Ab APK 0.3.0 werden Messprotokolle mit dem Konto synchronisiert. Die App zählt ausstehende Standortpunkte und Messprotokolle getrennt.

Der Abgleich läuft manuell, optional ungefähr stündlich und bei Rückkehr ins Heim-WLAN oder wenn ein VPN die aktive Verbindung der App wird. Beim Öffnen der Startseite versucht die App ab Version 0.6.2 zusätzlich einen Vollabgleich, wenn der letzte erfolgreiche Vollabgleich mindestens zehn Minuten zurückliegt oder noch keiner stattgefunden hat. Für die WLAN-Erkennung muss Android den Netzwerknamen freigeben. Dazu Standort einschalten und für die Erkennung im Hintergrund ggf. „Immer zulassen“ wählen. Android kann Hintergrundjobs verzögern. Ohne Serververbindung bleibt der Abgleich vorgemerkt. Ein VPN garantiert keine erreichbare Route.

Unter „Standort & Akku → Synchronisation“ ist „Standortdaten alle 5 Minuten synchronisieren“ zunächst aus. Bei eingeschaltetem Schalter kann das Speichern von Messungen, Ruhephasen oder Diagnoseereignissen einen Upload im bestätigten Heimnetz oder VPN auslösen. Er umfasst nur Standortpunkte, Messungen, Ruhephasen und Android-Diagnose. Seit dem letzten Versuch oder erfolgreichen Vollabgleich müssen mindestens fünf Minuten vergangen sein. Der Upload weckt das Telefon nicht, setzt keine Wecksperre und wartet bei erkanntem Doze. Bei Fehlern bleiben unbestätigte Daten für die nächste Gelegenheit erhalten. Der kleine Upload verschiebt den Vollabgleich nicht.

Die Tageskarte zeigt die Spur chronologisch. Der Schieberegler und die Pfeile gehen auch bei übereinanderliegenden Punkten durch die einzelnen Messzeiten. Pro gewähltem Punkt sind Zeiträume innerhalb von 60 Metern direkt anwählbar. Erst nach einer Messung außerhalb beginnt ein neuer Besuch. Das ist eine Näherung. Die Tagesgrenze liegt bei 100.000 Rohpunkten. Bei dichten Spuren wird nur ein Teil der Kreise gezeichnet, die Zeitnavigation behält alle darstellbaren Punkte. Punkte mit über 100 m Unsicherheit und isolierte unplausible Sprünge bleiben im Original erhalten. Bei fehlgeschlagener Messung oder mehr als 20 Minuten Abstand wird die Spur unterbrochen. Nur innerhalb derselben laufenden Aufzeichnung verbindet eine gestrichelte Gerade die bekannten Endpunkte, sofern die Entfernung plausibel ist. Ziehe die gestrichelte Linie zum gewünschten Zwischenpunkt und wähle „Wegpunkt speichern“. Ziehe anschließend einen beliebigen Teil der Verbindung, um weitere Zwischenpunkte einzufügen. Gespeicherte Wegpunkte lassen sich einzeln bearbeiten oder entfernen. Für eine Messlücke kannst du die Straßenvorschau ausdrücklich anfordern. Die orange Linie bleibt zum Bearbeiten sichtbar. Nach dem Speichern oder Entfernen eines Wegpunkts berechnet der lokale Router die Verbindung durch alle verbleibenden Wegpunkte in ihrer Reihenfolge neu. Liegt ein manueller Punkt mehr als 30 Meter von der zugeordneten Straße entfernt, bleibt die orange Verbindung erhalten. Die gemessenen Punkte und Zeiten bleiben unverändert. WLAN- und Stillstandspausen werden nicht überbrückt. Getrennte Aufzeichnungen bleiben getrennt. Drei nahe Punkte über mindestens zehn Minuten können einen Aufenthalt ergeben.

## Messdauer und Akku ab Version 0.3.0

Unter „Zeitachse“ den Tag wählen und „Messdauer & Akku“ öffnen. Erst diese eigene Seite fragt die Messprotokolle und ihre Statistik ab. „Zur Tageskarte“ führt zum ausgewählten Tag zurück. Erst der Abgleich überträgt die Messprotokolle. Alte Standortpunkte enthalten keine nachträglich rekonstruierbaren Messwerte. Für den Server ist die Migration lunch 0010 erforderlich.

- Die App protokolliert am Ende jedes Ortungsversuchs Zeitpunkt, Dauer in Millisekunden, Akkustand in Prozent, externen Stromanschluss, Intervall, Zielgenauigkeit, Ergebnis und gegebenenfalls gemeldete Genauigkeit sowie Punkt-ID. Fehlende Akkudaten bleiben leer.
- Im normalen Betrieb zählt die Zeit vom Start der Standortabfrage bis zum Ergebnis, Zeitlimit, fehlenden Anbieter oder Abbruch. Nach Erreichen des Zeitlimits kann es trotzdem einen weniger genauen Punkt geben.
- Bei GPS live mit Aufzeichnung sind die Zeit bis zur ersten Meldung, die Abstände zwischen protokollierten Live-Punkten und die restliche Zeit bis zum Verlassen getrennt gekennzeichnet. Die reine Anzeige erzeugt keine Messprotokolle. Ein abrupt beendeter Prozess kann einen offenen Versuch nicht mehr protokollieren.
- Die Dauer stammt aus der monotonen Geräteuhr. Sie misst die Wartezeit der App. Aus dem Akkustand des gesamten Telefons lässt sich der Anteil der App allein nicht ableiten. Gleichzeitige Live- und Intervallmessungen können sich zeitlich überschneiden.

## Höhen im Standorttagebuch

Zuerst den Server mit Migration 0014 aktualisieren, anschließend Android 0.4.2 installieren. Ältere Clients bleiben kompatibel.

Die App übernimmt die GPS-Höhe über dem WGS84-Ellipsoid und die vertikale Genauigkeit aus derselben Messung wie die Koordinaten. Liefert Android eine Meereshöhe, wird sie direkt übernommen. Andernfalls versucht die App ab Android 14 beim Synchronisieren eine Offline-Umrechnung. Der Server speichert die Herkunft der Meereshöhe und deren eigene Genauigkeit, soweit verfügbar. Alle Werte sind in Metern. Es gibt keine zusätzliche Standortabfrage. Fehlende Werte bleiben leer, auch bei älteren Punkten.

### Legende der Tageskarte

Mit „Karte vergrößern“ öffnet sich die Tageskarte im ganzen Fenster. „Verkleinern“ oder Escape führt zurück. Ein blauer Pin steht für einen bekannten Ort. Orange verbindet die Messpunkte, orange gestrichelt überbrückt eine Messlücke. Blau gestrichelt zeigt eine geschätzte Autofahrt. Die Farbe bezeichnet keine Fahrtrichtung. Unter „Streckenverlauf“ stehen Original, Straßen, Spazierwege und Beides (Vorgabe) zur Wahl. Die Wahl bleibt je Konto im Browser erhalten. Das Original und die Entfernungsberechnung bleiben unverändert.

### Lokale Wegedaten für Spazierwege

Die Tageskarte vergleicht ausschließlich als Fußweg erkannte Abschnitte des Android-Standorttagebuchs lokal mit einem regionalen OpenStreetMap-Auszug. Bei größeren Messabständen werden nur eindeutige Verbindungen über zusammenhängende Wege gezeichnet. Unsichere Bereiche bleiben im Original. Google Health und Outdooractive bleiben in allen vier Ansichten unverändert sichtbar. Ohne Auszug funktioniert die Straßenoption weiter.

1. Im Voraus einen regionalen Auszug mit allen Straßen und Wegen vorbereiten. Beispiel für Overpass Turbo (Kartenausschnitt wählen, keine GPS-Daten hochladen): `[out:json][timeout:60];way[highway]({{bbox}});out geom;`. Rund um den gewünschten Bereich einen großzügigen Rand mitnehmen, damit benachbarte Wege als Alternativen bekannt sind. Vollständiges JSON mit Knoten-IDs und Geometrie exportieren, kein GeoJSON. © [OpenStreetMap-Mitwirkende](https://www.openstreetmap.org/copyright).
2. Den geprüften Auszug (maximal 16 MiB unkomprimiert) in einem schreibgeschützt in die Web-App eingebundenen Verzeichnis ablegen. Zum Beispiel `FOOT_OSM_FILE=/maps/wege.json` setzen, Verzeichnis nach `/maps:ro` einbinden und Web-App neu erstellen. Änderungen der Datei per atomarem Austausch im Verzeichnis werden beim nächsten Aufruf erkannt. Der Index wird pro Worker im Speicher gehalten. Die App fragt keine externen Routingdienste für Fußwege ab.
3. Straßen benötigen weiterhin den lokalen OSRM-Dienst. Algorithmus 9 berücksichtigt die unten beschriebenen kurzen Fahrten. Für die reine GPS-Zuordnung gelten weiterhin mindestens drei Messpunkte, hohe Sicherheit für Autofahrt, OSRM-Wert ab 0,90, keine alternative Projektion, höchstens 12 m Versatz und eine plausible Länge. Alte Schätzungen ohne Prüfung bleiben ausgeblendet.


Die automatische Zuordnung nutzt Geschwindigkeit, Entfernung und Messgenauigkeit. Bei sehr niedrigem positivem Router-Score sind mindestens sechs Punkte nötig. Jeder muss höchstens acht Meter von der Straße entfernt liegen. Zwischenpunkte müssen eindeutig sein. Auch Länge und Fahrzeit müssen plausibel sein. Die Originaldaten bleiben erhalten.

## Trackmodus und eigene Fahrzeuge ab 0.7.4

Unter **Standort & Akku → Trackmodus** für 30 Minuten, eine, zwei oder vier Stunden starten. Eine Verlängerung ist bis zu insgesamt fünf Stunden möglich. Zum Beenden die App oder die Benachrichtigung verwenden. Der Modus ersetzt die normalen Einzelmessungen, auch an bekannten Orten. Anschließend gilt wieder der vorherige Tagebuch-Zeitplan. Android Doze bleibt unverändert. Ohne GPS-Empfang können Lücken entstehen.

Die App fordert GPS zunächst alle zwei Sekunden an. Bei stabilen Positionen und sehr geringer Geschwindigkeit wechselt sie nach 30 Sekunden auf zehn Sekunden, nach zwei Minuten auf 30 Sekunden und nach fünf Minuten mit bestätigtem Stillstand auf 120 Sekunden. Bewegung verkürzt das Intervall wieder. Android kann Meldungen und GPS verzögern. Die angezeigte Strecke ist eine Schätzung.

Unter **Eigene Fahrzeuge** die gekoppelten Geräte einzeln auswählen und benennen. Nur die ausgewählten Bezeichnungen und die auf dem Telefon gebildeten Kennungen werden abgeglichen. In der Web-App stehen sie unter **Zeitachse → Eigene Fahrzeuge**. Die Kennung kann nach einem Gerätewechsel oder einer Neuinstallation wechseln. Aus der bloßen Kopplung folgt keine Fahrt.

Das automatische Ende ist standardmäßig aktiviert. Es erfordert die Berechtigungen für Geräte in der Nähe und körperliche Aktivität, eine während der Aufzeichnung beobachtete Verbindung mit einem eigenen Fahrzeug, eine Android-Fahrzeugmeldung und mindestens eine Minute verlässlicher GPS-Fahrbewegung. Bei fehlender Bestätigung läuft der Track weiter. Eine vor Dienststart bestehende Verbindung kann unbemerkt bleiben. Die bestätigten Fahrtpunkte gehen in das Tagebuch über.

Die zusätzliche Bluetooth-Diagnose unter **Messungen** ist unabhängig und zunächst aus. Sie überträgt für gekoppelte Geräte Verbindungswechsel mit Kennung und Geräteklasse. Die Ereignisse erscheinen unter **Messdauer & Akku**.

Beendete Tracks werden lokal verschlüsselt vorgemerkt. Der vollständige Abgleich über Heimnetz oder VPN überträgt sie als eigenständige Aufzeichnung für Tracks und Zeitachse. Der GPX-Download enthält die Messwerte einschließlich der verfügbaren Höhen-, Genauigkeits- und Akkudaten. Der Akkustand bezieht sich auf das gesamte Telefon. Vor dem App-Update den Server mit den Migrationen bis lunch 0027 aktualisieren.

## Trackende ohne Bluetooth ab 0.7.5

**Standort & Akku → Trackmodus → Autofahrten auch ohne Bluetooth erkennen** ist zunächst ausgeschaltet und unabhängig von der Regel für eigene Fahrzeuge. Die Erkennung nutzt lokal die laufenden Trackmessungen, braucht die Freigabe für körperliche Aktivität und Benachrichtigungen und weckt das Telefon nicht zusätzlich auf.

Bei gemeldeter Fahrzeugaktivität müssen mindestens drei Minuten, 1,5 km Entfernung vom ersten Fahrtpunkt, 20 Sekunden über 40 km/h, langsamere Fahrt und Kurven in beide Richtungen zusammenkommen. Schlechte Messwerte, starke Höhenänderungen und wiederholte längere Stopps verwerfen den Verdacht. Damit können auch echte Autofahrten unerkannt bleiben. Bus, Bahn, Fähre oder Seilbahn lassen sich nicht sicher ausschließen.

Bei Verdacht erscheint eine Benachrichtigung für 60 Sekunden. Antippen, Wegwischen oder **Weiter aufzeichnen** setzt diese Erkennung für den restlichen Track aus. **Jetzt beenden** bestätigt die Fahrt sofort. Ohne Reaktion endet der Track nur bei weiter vorliegenden Fahrtindizien und noch aktiver Benachrichtigung. Ab dem ermittelten Fahrtbeginn gehen die Punkte ins Tagebuch.

Vor der APK den Server aktualisieren, damit er den Abschlussgrund `suspected_car` akzeptiert.

## WLAN-Aufenthalt nach Mitternacht ab 0.7.6

Beim ersten geeigneten Abgleich nach Mitternacht meldet das Telefon einen weiterhin bestätigten, eindeutig verorteten WLAN-Aufenthalt. Dafür startet es weder eine GPS-Messung noch einen zusätzlichen Wecktermin. Der Server speichert pro Aufenthalt und überschrittenem Tageswechsel einen eigenen WLAN-Punkt um 00:00 Uhr (Europe/Berlin) mit dem Zeitpunkt der Bestätigung. Auch ein erst nach der Abfahrt übertragener Aufenthalt genügt. Die Abfahrt schließt den Aufenthalt ab und lässt die Mitternachtspunkte unverändert. Die Zeitachse zeigt sie als bekannte Orte. Der Server benötigt die Migration lunch 0028 vor dem APK-Update.

## Flugspuren aus dem Archiv

Auf der Tageskarte lassen sich Spuren aus dem [Tagesarchiv von adsb.lol](https://www.adsb.lol/docs/open-data/historical) importieren. Aus dem entpackten Tagesarchiv die einzelne Datei `traces/xx/trace_full_ICAO.json` auswählen. Sie kann intern noch mit gzip komprimiert sein. Beginn und Ende in UTC auf genau einen Flug eingrenzen und das Funkrufzeichen aus dem Archiv angeben. Der Anzeigetag bestimmt, auf welcher Tageskarte die Spur erscheint. Das gesamte gewählte Intervall bleibt an diesem Tag, auch über Mitternacht.

Die Datenbank speichert die ausgewählten Flugzeugpositionen mit Zeit, verfügbarer barometrischer Höhe in Fuß, Geschwindigkeit über Grund in Knoten und Herkunft. Die übrigen Flüge der Maschine bleiben draußen. Der Kartenmodus lässt sich ausschalten. Die archivierte Spur bleibt dann als GPX abrufbar. Lücken von mehr als 60 Sekunden erscheinen gestrichelt und trennen GPX-Segmente. Der erste und letzte Empfang sagen allein nichts über die genaue Start- und Landezeit aus. Die Android-Aufzeichnung läuft unabhängig davon. Die Daten von adsb.lol stehen unter [ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/).

### Urlaub und Flugnummer

Beim ersten Import ordnet die App den Flug dem Urlaub zu, wenn der Anzeigetag in genau eine bestätigte Reise deines Kontos fällt. Anreise- und Abreisetag zählen mit. Bei mehreren Treffern oder fehlenden Datumsangaben bleibt die Zuordnung offen. Die Flugnummer und den Urlaub kannst du anschließend bei der Flugspur ändern. Ein erneuter Import derselben Spur lässt die Zuordnung unverändert. Beim Löschen eines Urlaubs bleibt die Flugspur erhalten.

### Abgleich ohne bekannte Flugnummer

Bei vorhandenen Google-Wegpunkten kann die Verwaltung in einem lokalen Verzeichnis mit Einzelspuren nach Kandidaten suchen. Das folgende Beispiel nutzt synthetische Angaben.

```sh
python manage.py find_adsb_flights beispiel ./traces --start 2025-06-01T10:00:00Z --end 2025-06-01T13:00:00Z
```

Der Befehl liest nur lokale Daten. Er zählt übereinstimmende Wegpunktzeiten mit höchstens 90 Sekunden und drei Kilometern Abstand. Ein Vorschlag braucht mindestens drei Zeitpunkte über mindestens zehn Minuten und mindestens 50 Kilometer zwischen erstem und letztem Treffer. Die Ausgabe enthält Flugzeugadresse, Rufzeichen im Zeitfenster und Trefferzahl. Die Ergebnisse vor dem Import prüfen. Das Verfahren kann eng benachbarte Maschinen verwechseln und bei dünner Messabdeckung Flüge übersehen.

## Flüge ab 0.7.8

Im Standorttagebuch erkennt die laufende periodische Aufzeichnung einen möglichen Flug anhand zweier zeitlich passender GPS-Punkte. Bei plausiblen 400 bis 1.250 km/h beginnt der nächste Versuch nach 20 Minuten. Das Ziel sind höchstens 200 m gemeldete Unsicherheit. Bei fehlendem Empfang sind zwei weitere Versuche im Abstand von jeweils zwei Minuten vorgesehen. Bleibt der Empfang aus, folgen weitere Versuche alle 20 Minuten. Eine erkannte Landung führt zum normalen Takt zurück.

Unter „Standort & Akku“ stoppt „Flugpause für Standortscans“ die Standortabfragen der App bis zum manuellen Ausschalten. Die Einstellung bleibt nach einem Neustart erhalten. Sie ist vom Android-Flugmodus unabhängig.

Der Schalter „Flugmodus“ auf der Tageskarte ist zu Beginn einer Sitzung eingeschaltet. Er steuert nur die Auswertung der vorhandenen Punkte. Für wahrscheinliche Flugabschnitte berücksichtigt die Karte auch Messungen mit bis zu 200 m Unsicherheit. Gestrichelte Fluglinien verbinden Lücken als Schätzung. Die Originaldaten bleiben unverändert. Bei Google-Flügen müssen beide Endpunkte auf denselben lokalen Tag fallen.

## Wiederaufnahme ab 0.7.7

Bei einem Prozessneustart oder App-Update bleibt ein offener WLAN-Aufenthalt mit eindeutigem Bereich zunächst lokal vorgemerkt. Erst die nächste reguläre Standortbestimmung darf ihn bestätigen. Dafür müssen das verbundene WLAN, der gespeicherte Ort und der geografische Bereich weiterhin übereinstimmen. Dann bleiben Beginn, Aufenthalts-ID und ursprüngliche App-Version erhalten. Während der Prüfung ist die WLAN-Pause noch nicht aktiv. Es wird kein zusätzlicher Wecktermin gesetzt.

Die App hält die SSID zum Entwurf getrennt im verschlüsselten lokalen Speicher. Bei älteren Entwürfen fehlt diese Angabe. Dann muss sich über die gespeicherten Bereiche genau eine passende SSID ermitteln lassen. Ein geänderter Bereich oder ein abweichender Ort führt zu einem getrennten Aufenthalt. Bewusstes Beenden schließt die Aufzeichnung weiterhin ab. Bereits abgeschlossene Unterbrechungen werden nicht rückwirkend zusammengeführt.

## Fahrtbeginn und Fahrtende ab 0.7.13

Zuerst den Server mit Migration `lunch.0029` aktualisieren. Sie ergänzt die Auslöser `car_start`, `car_end`, `bt_start` und `bt_end` für die Messdiagnose. Die Spaltenlänge bleibt unverändert. Erst danach die APK verteilen.

Im laufenden Standorttagebuch fordert die App bei aktiviertem „Bei Bewegungsbeginn und Fahrtende Standort messen“ für beide Fahrzeugmeldungen eine GPS-Position an. Das gilt auch während eines WLAN-Aufenthalts. Verbindung und Trennung eines gekoppelten Autoradios bei aktiver Bluetooth-Diagnose oder eines hinterlegten eigenen Fahrzeugs bei aktiver Fahrzeugerkennung können die Messung ebenfalls auslösen. Der bestehende Trackmodus hat seine eigene Aufzeichnung. Flugpause und Berechtigungen bleiben wirksam.

Die App strebt 5 m Genauigkeit an. Einen höchstens 15 Sekunden alten, ausreichend genauen Punkt kann sie wiederverwenden. Gleichartige Signale innerhalb einer Minute fasst sie zusammen. Bei ausbleibender Position versucht sie es nach zehn Sekunden höchstens einmal erneut. Im Tiefschlaf bleibt die Freigabe für Einzelmessungen erforderlich. Ausstehende Anforderungen verfallen nach zwei Minuten. Android kann eine Position verzögern oder verhindern.

Ab Android 0.7.16 prüft die App bei ohnehin anfallenden Ereignissen experimentell höchstens einmal pro Stunde, ob das bestätigte WLAN des laufenden Aufenthalts noch verbunden ist. Sie speichert die letzte Bestätigung lokal für den Wiederanlauf nach einem Abbruch. Dabei werden weder GPS noch ein zusätzlicher Wecker oder Datenabgleich gestartet. Bleibt das Gerät inaktiv, kann die nächste Bestätigung entsprechend später erfolgen.

Bei einer WLAN-Abmeldung darf der ausdrücklich zugeordnete GPS-Punkt bis zu fünf Sekunden vor dem gemeldeten Ende liegen, wenn er den Ort räumlich bestätigt. Nur die zeitliche Grenze für die Rekonstruktion verschiebt sich. Die App berücksichtigt auch kurz vor dem Fahrtbeginn erfasste Positionen und nahezu gleichzeitige Wechsel zum Gehen. Fehlt das Ausstiegssignal, kann das Trennen einer zuvor erkannten Auto-Audioverbindung die Fahrt begrenzen.

Ab Android 0.7.17 lässt sich unter „Einstellungen“ die Abfahrtsphase für das eigene Konto festlegen. Die Vorgabe ist fünf Minuten lang alle 60 Sekunden. Zur Wahl stehen 1 bis 15 Minuten und 30, 45, 60, 90 oder 120 Sekunden. Der reguläre Profilabgleich überträgt die Auswahl. Die Android-App verwendet sie auch offline. Bei aktiver Fahrzeugerkennung genügt der Wechsel ins Fahrzeug, auch ohne bekanntes Bluetooth-Gerät. Eine Verbindung mit einem eigenen Fahrzeug kann die Phase früher auslösen. Weitere Meldungen derselben Fahrt verlängern sie nicht. Die üblichen Aufzeichnungspausen gelten weiterhin. Kurze Intervalle können den Akku stärker belasten.

Bei bestätigten kurzen Fahrten sucht der Router an Start und Ziel bis zu 35 Meter nach der nächsten befahrbaren Straße. Auf einem Rundgang kann die gemessene Parkposition bei der Rückkehr als geschätzter Fahrtbeginn dienen, wenn der Spaziergang nahe am Auto endet und der erste Fahrtpunkt bereits etwas entfernt liegt. Die Karte zeigt diesen Anschluss als Schätzung. Die GPS-Originale bleiben erhalten.

Die Zeitachse fasst kurze, durch Aktivitätsereignisse begrenzte Fahrten bis fünf Minuten zusammen. Ein explizit mit dem ersten Punkt verknüpfter WLAN-Aufenthalt kann einen fehlenden Start ergänzen. Ein zeitnaher präziser Messpunkt am bekannten Ort hat Vorrang vor dessen Mittelpunkt. Das funktioniert auch bei einer wiederaufgenommenen WLAN-Pause. Der lokale Router prüft die zeitliche Reihenfolge, Fahrzeit, Länge und Abstände zu den Messungen. Bei nur zwei Stützpunkten schließen plausible Alternativen die Darstellung aus. Die Karte kennzeichnet die Strecke als Schätzung. Die Originalansicht und die gespeicherten Messpunkte bleiben erhalten.

Für kurze Lücken zwischen bereits zugeordneten Spazierwegen prüft der Hintergrunddienst auch stärker gekrümmte Verbindungen. Unpassende Messzeiten, mehrdeutige Wege oder unplausible Übergänge lassen die Originalverbindung stehen. Die Karte zeigt die Messspur, bis eine passende [Vorberechnung](zeitachse-algorithmus.md) vorliegt. Andere Aufzeichnungen wie Google Health bleiben unverändert.

## Fahrten und Zwischenstopps

Die Auswertung vergleicht mögliche Fahrten innerhalb einer Aufzeichnung. Ein passendes Paar aus Verbindung und Trennung desselben Fahrzeug-Audiogeräts, Fahrzeugaktivität und GPS-Bewegung stützen eine Fahrt. Andere Bluetooth-Geräte bleiben außen vor. Auch ohne Bluetooth sind Fahrten möglich. Für eine Rückkehr zum geparkten Fahrzeug müssen Gerät, Zeit, Entfernung und gemessener Fußweg zusammenpassen. Die Parkposition dient nur als geschätzter Routenanfang. Die gespeicherten Begründungen enthalten keine Gerätekennungen.

Die dynamische Programmierung wählt die am besten belegte Folge überlappungsfreier Fahrten. Die Gewichte sind heuristisch und keine gemessenen Wahrscheinlichkeiten. Erst danach prüft der lokale OSRM-Dienst Straßenverläufe. Bei zwei Stützpunkten kann er bis zu drei Alternativen liefern. Mehrere unterschiedliche plausible Verläufe bleiben ungeglättet. Bei mehr Punkten muss die Route alle Messungen der Reihe nach berücksichtigen.

Die Zeitachse prüft zuerst, ob Fahrzeugmeldungen und mindestens drei GPS-Punkte eine zusammenhängende Fahrt belegen. Sie kann so auch langsame Teilstücke beim Abbiegen oder Einparken berücksichtigen. Für die gemeinsame Routenberechnung gelten Grenzen von 30 Minuten, 40 km und 32 Punkten. Bei fehlenden Belegen oder längeren Strecken bleibt die abschnittsweise Auswertung erhalten.

Zwischen zwei erkannten Fahrten kann die Karte bereits ab zwei Minuten einen vermuteten Aufenthalt zeigen, wenn mindestens drei Messpunkte im Umkreis von 60 Metern liegen. Das funktioniert auch ohne passende Straßenroute. Die angezeigte Zeit reicht vom ersten bis zum letzten belegten Punkt und sagt nichts über den Zweck des Halts aus.

## Ampelstopps und kurze Doze-Pausen ab Android 0.7.21

Bei einer vorläufigen Ausstiegsmeldung bleibt die Abfahrtsphase bis zu vier Minuten erhalten. Eine Minute durchgehendes Gehen, Laufen, Radfahren oder ein zeitlich passender Verlust der Fahrzeugverbindung können den Ausstieg früher bestätigen. Ein erneuter Einstieg innerhalb der Toleranz verlängert die Abfahrtsphase nicht.

Bei eingeschalteten Aktivitätsmessungen kann ein Wechsel auf Stillstand während einer Fahrt eine einzelne Messung auslösen. Der letzte gespeicherte Punkt muss mindestens 30 Sekunden alt sein. Zwischen solchen Zusatzversuchen liegen mindestens 90 Sekunden. Während Deep Doze erfolgt keine solche Zusatzmessung.

Die Zeitachse kann bei bestätigter Autofahrt über eine Doze-Lücke von höchstens vier Minuten eine Straßenroute schätzen. Manuelle Wegpunkte haben Vorrang. Die Messpunkte bleiben unverändert.

## Freiwillige App-Sperre ab Version 0.7.24

Family öffnet sich ohne zusätzliche Anmeldung. Nur wenn du auf der Startseite „App sperren“ wählst, bleibt die Oberfläche gesperrt, auch nach einem Neustart. Tippe auf „Entsperren“ und bestätige deine Identität über die Android-Gerätesperre. Das funktioniert auch ohne Netz. Ab Android 11 kannst du auf unterstützten Geräten starke Biometrie verwenden. Die App speichert dafür kein Serverpasswort.

Die Sperre schützt die Bedienoberfläche. Eine laufende Standortaufzeichnung und der automatische Abgleich arbeiten mit den bisherigen Berechtigungen und Zeitplänen weiter. Benachrichtigungen bleiben sichtbar. Was Android davon auf dem Sperrbildschirm zeigt, legst du in den Systemeinstellungen fest.

Für die erste oder erneute Kopplung und für den Datenabgleich ist eine Verbindung zum Server erforderlich. Ist die Kopplung ungültig oder wurde sie im Web widerrufen, kannst du mit bereits vorhandenen Daten und den Offline-Funktionen weiterarbeiten. Die Standortaufzeichnung läuft lokal weiter. Der Serverzugriff bleibt bis zur erneuten Kopplung gesperrt. Ein Widerruf im Web löscht keine lokalen Kopien und sperrt die App auf dem Telefon nicht.

## Nach einem Neustart ab App-Version 0.7.24

Entsperre nach dem Einschalten einmal das Handy. Erst dann kann Family auf die geschützten Kontodaten zugreifen. Du kannst das Display danach wieder ausschalten. Du musst Family weder öffnen noch in der App deine Identität bestätigen.

Bei gültiger Kopplung plant Family den Abgleich wieder ein. Android entscheidet, wann der Auftrag ausgeführt wird. Zum Übertragen braucht das Gerät eine passende Netzverbindung. Für die automatische Wiederaufnahme einer laufenden Aufzeichnung benötigt Family die Standortberechtigung „Immer zulassen“ und aktivierte Benachrichtigungen. Für automatische Zeitfenster ist außerdem die Berechtigung für genaue Alarme erforderlich.

Die bisherige Endzeit gilt weiter. Eine manuell beendete Aufzeichnung bleibt beendet, eine Flugpause bleibt erhalten. Während das Telefon ausgeschaltet ist und bis zur ersten Geräteentsperrung entstehen keine neuen Messpunkte.

## Erneut koppeln

Wenn du einen weiteren Sicherheitsschlüssel bestätigst, bleiben gültige Android-Kopplungen bestehen. Im Web meldest du dich danach erneut an.

Ab Version 0.7.25 stehen fällige Erinnerungen und Hinweise ganz oben auf der Startseite. Wenn eine Kopplung nötig ist, öffnet sich die Eingabe einmal automatisch. Nach „Abbrechen“ kannst du lokal weiterarbeiten und die Eingabe direkt unter den Hinweisen wieder öffnen.

Erzeuge im Web unter „Einstellungen → Geräte und Daten → Android-App“ einen neuen Code für dasselbe Konto. Gib die beiden Fünfergruppen ein oder füge den ganzen Code ein. Der Bindestrich steht schon im Dialog. Der Code gilt einmalig für zehn Minuten. Das Telefon muss den Server erreichen können. Du brauchst die bisherige Kopplung dafür nicht zu lösen. Ausstehende Einträge bleiben dem bisherigen Konto zugeordnet.
