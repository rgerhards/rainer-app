# Auswertung des Standorttagebuchs in der Zeitachse

Die Auswertung ermittelt wahrscheinliche Fortbewegungsarten und kann dafür passende Straßen- oder Wegverläufe anzeigen. Messungen, erkannte Fahrten und dargestellte Geometrie sind unterschiedliche Aussagen. Eine Fahrt kann gut belegt sein, während ihr genauer Verlauf offenbleibt. Schwellenwerte in diesem Dokument beschreiben die Implementierung. Verbindlich sind die Konstanten und Tests am jeweiligen Commit.

## Datenbasis und Segmentgrenzen

- [`timeline/location_diary.py`](../timeline/location_diary.py) liest die Standortpunkte des Webkontos für den lokalen Tag chronologisch, mit höchstens 100.000 Messpunkten. Für die gewöhnliche Auswertung werden Punkte mit mehr als 100 m gemeldeter Unsicherheit ausgeschlossen. Die Flugauswertung der Karte verwendet eigene Regeln und kann bestätigte Flugpunkte bis 200 m berücksichtigen.
- Die Segmentierung wahrt Aufzeichnungsgrenzen. Ein Sitzungswechsel, verpasste Messungen, ausgeschlossene Punkte, aufgezeichnete Pausen oder ein Abstand von mehr als 20 Minuten können ein Segment beenden. Isolierte Ausreißer werden anhand plausibler Verbindungen zu den Nachbarn erkannt. Der Plausibilitätstest berücksichtigt beide Unsicherheitsradien und begrenzt die Geschwindigkeit auf 300 km/h. Ausschlüsse betreffen die Auswertung und Kartenansicht. Die gespeicherten Messungen bleiben erhalten.
- [`timeline/parking.py`](../timeline/parking.py) ordnet Android-Diagnoseereignisse nach Konto und Aufzeichnung zu. Bei Google-Aktivität wird die geschätzte Erkennungszeit verwendet, wenn die monotone Uhr einen Empfangsverzug von 0 bis 120 Sekunden belegt. Passive Stichproben können ab Konfidenz 75 Fahrzeugaktivität oder andere Aktivität beisteuern. Für Bluetooth wird nur die Geräteklasse `car_audio` berücksichtigt.
- WLAN-Aufenthalte, Sensorpausen und Deep-Doze-Phasen stammen aus den gespeicherten Ruhephasen. Ein WLAN-Aufenthalt kann erst nachträglich synchronisiert werden und damit die Segmentierung einer früheren Auswertung ändern. Details zur Android-Erfassung stehen im [Standorttagebuch](standorttagebuch.md).
- Die gemischte Tageskarte kann weitere Quellen wie Google-Zeitachse, Google Health, eigenständige Tracks und Flugarchive zeigen. Die Rekonstruktion hier betrifft nur das Android-Standorttagebuch. Andere Quellen bleiben eigenständige Spuren.

## Von den Segmenten zu Fahrtkandidaten

### GPS-Kanten

[`timeline/modes.py`](../timeline/modes.py) klassifiziert aufeinanderfolgende Messungen bei 1 bis 660 Sekunden Abstand und höchstens 50 m Unsicherheit pro Fix. Aus der Luftlinie und der Summe beider Unsicherheiten berechnet es eine untere und eine obere Geschwindigkeit. Ab 6 m/s Untergrenze gilt die Kante als wahrscheinlich motorisiert und ab 11 m/s als hoch plausibel. Für „zu Fuß“ muss die Untergrenze mindestens 0,45 m/s und die Obergrenze höchstens 2,4 m/s betragen. Andere Kanten bleiben unklar. Gleichartige benachbarte Kanten werden zusammengefasst. Auch Bahn oder ein schnelles Fahrrad können eine motorisierte GPS-Kante erzeugen.

### Längere Fahrten mit Fahrzeugindizien

[`timeline/journeys.py`](../timeline/journeys.py) bildet Zeitfenster aus Fahrzeugaktivität oder einer passenden Verbindung und Trennung desselben Autoradios. Ein kurzes falsches Ausstiegssignal kann übergangen werden, wenn nachfolgende GPS-Bewegung die Fahrt bestätigt. Durchgehendes Gehen, Laufen oder Radfahren sprechen gegen die Zusammenfassung. Ein erneuter Einstieg allein belegt keine durchgehende Fahrt.

Das Ereignisfenster reicht von mindestens 10 Sekunden bis höchstens 30 Minuten. Im Segment müssen in der Regel mindestens drei brauchbare Fixes liegen. Zwei genügen nur bei gekoppelten Auto-Audio-Grenzen und zusätzlicher Fahrzeugaktivität. Die Fixes liegen höchstens 300 Sekunden auseinander, haben bis zu 35 m Unsicherheit und decken zusammen mindestens 180 m sowie höchstens 40 km ab. Mindestens eine Kante belegt Bewegung auch nach Abzug der Unsicherheit. Je Fahrt werden bis zu 32 Stützpunkte verwendet. Das Verfahren kann langsame Teilstücke als Teil einer belegten Fahrt aufnehmen.

### Kurze Fahrten und Abfahrtsanker

[`timeline/drive_context.py`](../timeline/drive_context.py) sucht in den Ereignissen nach Fahrten von bis zu fünf Minuten mit höchstens 16 Stützpunkten. Ein bekannter WLAN-Ort kann den Ursprung stützen, wenn der WLAN-Aufenthalt ausdrücklich auf den ersten Fahrtpunkt verweist und zeitlich und räumlich passt. Die Verknüpfung kann eine Wiederaufnahme der Aufzeichnung überstehen. Ein zeitnaher präziser Messpunkt am Ort hat Vorrang vor dessen hinterlegter Position. Der Fallback in [`timeline/parking.py`](../timeline/parking.py) prüft weitere zeitlich eng an Fahrzeugmeldungen gebundene Abfahrten und Ankünfte.

[`timeline/vehicle_context.py`](../timeline/vehicle_context.py) paart Bluetooth-Ereignisse anhand der internen Gerätekennung pro Sitzung. Ein Wiederverbinden nach höchstens 20 Sekunden wird als kurze Unterbrechung der Verbindung zusammengeführt, sofern kein anderes Gerät dazwischenliegt. Überlappende Auto-Audio-Verbindungen gelten als mehrdeutig.

Für eine belegte Rückkehr zum Auto kann der jüngste passende Parkfix als temporärer Startanker verwendet werden. Dazu gehören die vorherige Fahrt mit demselben Fahrzeug, eine präzise Messung innerhalb von 20 Sekunden um das Trennen, eine Standzeit von 3 Minuten bis 2 Stunden und ein plausibler Ausflug im selben ununterbrochenen Segment. Die letzte Annäherung muss höchstens drei Minuten und bis zu 80 m vom Parkort entfernt sein. Der erste Fahrtfix muss spätestens 30 Sekunden nach dem Verbindungsbeginn plausibel erreichbar sein. Der Anker übernimmt die gemessene Position und erhält die neue Startzeit. Seine Unsicherheit wächst um gerundet 8 m pro Stunde. Die Gerätekennung erscheint weder im öffentlichen Kartendatensatz noch in der Begründung der Fahrt.

### Auswahl, Stopps und Doze

`select_legs()` wählt mittels dynamischer Programmierung die Folge nicht überlappender Kandidaten mit dem höchsten Gesamtgewicht. Normale GPS-Kanten bleiben der Fallback ohne Zusatzgewicht. Die Gewichte berücksichtigen die Zahl gestützter Kanten und die Evidenzklasse. GPS-Bewegung mit Fahrzeugindizien, passendes Auto-Audio und eine belegte Rückkehr können die Auswahl stützen. Die Gewichte sind heuristisch.

Zwischen belegten Fahrten kann ein vermuteter Aufenthalt ab mindestens drei Messungen innerhalb von 60 m und einer belegten Dauer von mindestens zwei Minuten erscheinen. Gewöhnliche punktbasierte Aufenthalte brauchen mindestens zehn Minuten. Die Karte gibt dafür nur den beobachteten Zeitraum an.

Eine Deep-Doze-Lücke bleibt in den Originaldaten erhalten. Eine gesonderte Fahrtschätzung über höchstens vier Minuten setzt zwei benachbarte gemessene Fixes derselben Sitzung mit maximal 35 m Unsicherheit und eine hoch plausible motorisierte Kante voraus. Die Hintergrundauswertung verlangt zusätzlich Fahrzeugaktivität für das Intervall. Aufzeichnungsausfälle, ausgeschlossene Messpunkte, WLAN- und Sensorpausen fallen nicht unter diese Ausnahmeregel. Manuelle Punkte in der Lücke haben Kartenpriorität.

## Straßenverlauf und Kartendarstellung

[`timeline/movement_routing.py`](../timeline/movement_routing.py) nutzt für die reguläre Zeitachse den über `OSRM_URL` konfigurierten Dienst. Der optionale Vergleich verwendet zusätzlich `VALHALLA_URL`. Beide Dienste laufen im privaten Routingnetz. HTTP-Weiterleitungen und System-Proxys sind deaktiviert. Koordinaten werden nicht in die Anwendungslogs geschrieben. Die Verarbeitung begrenzt die Antwort auf 1 MB und die Geometrie auf 2.000 Punkte.

| Ausgangsbasis | Berechnung und Anzeige |
| --- | --- |
| Rein GPS-basierte Autofahrt | OSRM `match` prüft die Spur. Als Straßenlinie wird sie ab drei Stützpunkten, hoher Fahrtevidenz und einem Matchingwert von mindestens 0,90 angezeigt. Für diese Klasse gelten eindeutige Projektionen, höchstens 12 m Versatz und eine zur Messstrecke passende Länge. Zwei-Fix-Abschnitte kommen überhaupt nur bis 300 Sekunden und 10 km in die Routingprüfung. |
| Kurze oder belegte Fahrt mit Kontext | OSRM `route` muss die Stützpunkte in Reihenfolge, Fahrzeit, Länge und tolerierten Projektionen einhalten. Bei kurzen Fahrten gelten fünf Minuten und 5 km, bei belegten Fahrten 30 Minuten und 40 km. Für Start und Ziel beträgt der Suchradius 35 m. Bei zwei Stützpunkten werden Alternativen geprüft. Wenn mehrere unterschiedliche Verläufe plausibel bleiben, unterbleibt die Straßenlinie. |
| Fahrt mit geschätztem Parkursprung | Falls nur der spätere gemessene Abschnitt sicher routbar ist, kann dieser als Teilroute erscheinen. Der automatische Anschluss von der Annäherung zum geschätzten Parkstart erscheint nur bei akzeptierter Gesamtroute. |

Die plausibilisierte Linienlänge und der OSRM-Wert bleiben von der Klassifikation und der Länge aus Messkanten unterscheidbar. Bei fehlender oder abgelehnter Straßenform bleiben die Messverbindungen beziehungsweise Lücken sichtbar. [`detail-map.js`](../timeline/static/timeline/detail-map.js) zeigt Schätzungen getrennt von der Originalansicht. Eine gültige Teilroute und ein vermuteter Halt belegen weder den unbeobachteten Straßenabschnitt noch den Zweck eines Stopps.

## Fußwege bei dünner Messabdeckung

Der Hintergrunddienst rekonstruiert Fußwege mit [`add_diary_paths()`](../timeline/foot_display.py) und speichert die Anzeigegeometrie in `MovementDay`. GPS-Punkte, Zeitstempel und Entfernungen der Tagesauswertung bleiben unverändert. [`FootIndex`](../timeline/foot_match.py) liest den lokalen OSM-Ausschnitt aus `FOOT_OSM_FILE`. Der Graph verbindet Wege über gemeinsame OSM-Knoten. Eine geometrische Kreuzung allein erlaubt keinen Wechsel. Straßen können als konkurrierende Verläufe eine Schätzung verhindern. Bei fehlenden Kartendaten bleiben die Messungen sichtbar.

Für dichte Messreihen prüft `match()` unter anderem Richtung, Abstand, zusammenhängende Wege und konkurrierende Kandidaten. Für größere Abstände verwendet das Standorttagebuch folgenden Ablauf.

1. **Fußabschnitt begrenzen.** Nur aufeinanderfolgende Messungen desselben Fußabschnitts kommen infrage. Nach einer erkannten Rückkehr zum geparkten Fahrzeug gehört der verspätete erste Fahrtpunkt bereits zur Fahrt. Manuelle Korrekturen, Zeitabstände außerhalb von über 30 bis einschließlich 240 Sekunden und Unsicherheiten über 25 m unterbrechen die gemeinsame Suche.
2. **Einzelne Verbindungen prüfen.** `sparse_edges()` sucht bei mehr als 35 und höchstens 400 m Luftlinie zunächst weitgehend vorwärts gerichtete Wege. Zwischen bestätigten Treffern erlaubt es auch stärkere Kurven. Die Suche prüft die Gehgeschwindigkeit und verwirft mehrdeutige Verläufe. Diese Treffer sind die unabhängige Grundlage für den nächsten Schritt und bleiben als Rückfall erhalten.
3. **Gemeinsame Wegpunkte bestimmen.** `_join_walk()` vergleicht an jeder inneren Messung die Kandidaten aus ankommender und abgehender Richtung. Die Summe aus Abstand und Richtungsabweichung beider Seiten bestimmt die gemeinsame Projektion auf demselben Wegsegment. Der maximale Versatz beträgt das 1,5-Fache der gemeldeten Unsicherheit, begrenzt auf 12 bis 27 m. Ohne gemeinsamen Kandidaten endet der zusammenhängende Verlauf.
4. **Teilwege verbinden.** `_sparse_edge()` sucht über die gemeinsamen Projektionen im lokalen Graphen. Auch die erste und letzte Kurve können so von der Nachbarstrecke profitieren. Die Gegenprobe sucht weiterhin unter allen plausiblen Kandidaten nach einem ähnlich guten, räumlich abweichenden Weg. Pro Suche sind höchstens 600 Graphzustände und pro Endpunkt höchstens 24 plausible Kandidaten erlaubt. Die Darstellung verlangt 0,45 bis 2,4 m/s. Eine zusammenhängende Folge braucht mindestens zwei Kanten und mindestens einen unabhängig bestätigten Treffer.
5. **Linie anzeigen.** Nur die äußeren Enden einer Folge bleiben auf den unveränderten Messpunkten. Innen teilen sich benachbarte Linien die Projektion, sodass die Linie nicht bei jeder Messung vom Waldweg abzweigt und wieder zurückkehrt. Die Zuordnung in `footEdges` bleibt über Segment und Messpunktindex erhalten. Beim Bearbeiten bindet die Karte neu freiliegende Enden wieder an den ursprünglichen Punkt.

**Mehrere Messintervalle gemeinsam prüfen.** Bei Lücken im Fußwegabgleich prüfen beide Verfahren bis zu zwölf Kandidaten pro Tagesvariante über zwei bis vier Intervalle desselben Fußabschnitts. Der Abstand der Endpunkte darf höchstens 800 m betragen. Eine unsichere Zwischenmessung (ab 10 m gemeldeter Genauigkeit) kann eine gemeinsame Prüfung auslösen. Die äußeren Anschlüsse bleiben fest. Manuelle Korrekturen, verpasste Messungen und Parkübergänge werden geschützt.

Die zulässige seitliche Abweichung eines inneren Punktes beträgt das 3,5-Fache der gemeldeten Genauigkeit, begrenzt auf 12 bis 60 m. Die Bewertung gewichtet den quadratischen Anteil der ausgeschöpften Toleranz, Umwege und Änderungen bestehender Wege. Die Projektionen müssen in zeitlicher Reihenfolge liegen. Gehtempo, Weglänge und Verbindung im Wegenetz müssen plausibel sein. Google Health fließt in diese Auswahl nicht ein.

**Pausen beim Gehen.** Beide Verfahren prüfen einen langsamen, unklassifizierten Abschnitt zwischen zwei Fußabschnitten derselben Spur. Bis zu zehn Minuten und 200 m kommen infrage. Regelmäßige Android-Messungen und Bewegungsauslöser stützen die Fortsetzung. Eine bloße Funkstille genügt nicht. Bei fehlenden Angaben kann eine zeitlich und räumlich passende, freigegebene Google-Health-Aufzeichnung desselben Kontos die Fortsetzung bestätigen. Ausfälle, Doze, Fahrzeughinweise und manuelle Korrekturen haben Vorrang.

Die Karte prüft den Weg zwischen den äußeren Messpunkten gemeinsam und teilt ihn an den Projektionen der inneren Messpunkte wieder auf. Diese müssen in der richtigen Reihenfolge und höchstens 27 m vom Weg entfernt liegen. Nur die Untergrenze der mittleren Gehgeschwindigkeit entfällt. Messpunkte, Aufenthalte und Klassifikation bleiben erhalten. Die bestätigten Intervalle gehen in beide Cache-Schlüssel ein.

Die gemeinsame Suche ist auf das Standorttagebuch beschränkt. Der manuelle Router verwendet `sparse_edges()` ohne Genauigkeitsreihe und behält seine festen Endpunkte. Google Health liefert keine Weggeometrie. Bei unabhängigen Vergleichen nur Abschnitte ohne Health-Bestätigung verwenden. Für eine unabhängige Prüfung zuerst die Tagebuchgeometrie berechnen, dann zeitlich passende Referenzpunkte mit der jeweils nächsten Stelle auf der Linie vergleichen. Abstand, 95. Perzentil, Stichprobengröße und Vergleichszeitraum angeben. Die Vergleichsspur ist selbst eine Messung mit Unsicherheit.

Regressionstests stehen in `timeline.test_foot_match`, `timeline.test_foot_display`, `timeline.test_mixed_maps` und `timeline.test_manual_routing`. Im Browser insbesondere die letzte Kurve vor dem Auto, Weggabelungen, das Umschalten zwischen Original und Glättung sowie das Einfügen und Entfernen manueller Punkte prüfen.

## Manuelle Wegpunkte

[`timeline/waypoints.py`](../timeline/waypoints.py) speichert Zwischenpunkte am Kontext eines konkreten Messpunktpaars. Zeitstempel entscheiden über die Reihenfolge zeitgebundener Wegpunkte. Bei Wegpunkten ohne Zeitstempel bleibt die gespeicherte Reihenfolge maßgeblich. Jeder manuelle Punkt ist ein Pflichtanker. Die Kartenansicht unterdrückt Schätzungen auf Straßen, Fußwegen und Doze-Brücken, sofern sie einen manuellen Punkt im betroffenen Intervall umgehen würden.

Beim Speichern und Löschen wird die betroffene Geometrie direkt neu berechnet. [`timeline/manual_routing.py`](../timeline/manual_routing.py) versucht Straßen- und Fußwegformen in Ankerreihenfolge und prüft Snap-Abstände, Länge und Laufzeit. Wenn keine zulässige Form verfügbar ist, verbindet die Karte die Anker direkt. Die Anzeige benötigt weder den nächsten Hintergrundlauf noch eine Änderung der Messpunkte. Erfolgreich berechnete Formen werden fünf Minuten anhand von Konto, Punkten und Routinggrundlage zwischengespeichert.

## Auswertung starten, Cache prüfen und Änderungen testen

Der [systemd-Timer](../deploy/rainer-movement.timer) startet [analyze_diary_movement](../timeline/management/commands/analyze_diary_movement.py) alle 15 Minuten. Zuerst werden die letzten 14 lokalen Kalendertage geprüft. Pro Konto und Tag folgt auf die Bewegungsauswertung die [Fußwegauswertung](../timeline/foot_cache.py). Ein expliziter Zeitraum mit `--since YYYY-MM-DD --until YYYY-MM-DD` verarbeitet nur diese Tage, auch außerhalb der Nachtstunden.

### Historische Daten

Zwischen 01:00 und 05:00 Uhr Ortszeit beginnt der automatische Lauf höchstens drei weitere Konto-Tage. Nach zehn Minuten Gesamtlaufzeit oder ab 05:00 Uhr startet er keinen weiteren Tag. Der laufende Tag kann noch fertig werden. Der Python-Prozess wechselt für diesen Teil unter Linux auf `SCHED_IDLE`, ersatzweise Nice 19. Datenbank und Routingdienst laufen separat. Das Zeitfenster ist fest und misst keine aktuelle Auslastung.

1. Zunächst werden veraltete Versionen bevorzugt, innerhalb dieser Gruppe zuerst noch nie oder am längsten nicht mehr geprüfte Tage. Eine Altersgrenze gibt es nicht.
2. Bei freier Kapazität sucht der Dienst fehlende Tage in einem Fenster von höchstens 10.000 Messpunkten nach Primärschlüssel. `DiaryScanCursor` rückt erst weiter, wenn das Fenster keine offenen Tage mehr enthält. Am Ende beginnt die Suche wieder von vorn.
3. Übrige Plätze dienen Wiederholungsversuchen und einer rotierenden Prüfung auf nachträglich eingetroffene Daten. `history_checked_at` hält den Fortschritt auch über Neustarts fest.

Bei 16 Läufen pro regulärer Nacht sind theoretisch 48 ältere Konto-Tage möglich. Zehn Jahre mit täglichen Aufzeichnungen für ein Konto brauchen bei voller Auslastung etwa 77 Nächte. Die normale Anzeige löst keine Nachberechnung aus.

### Versionierung und Prüfung

- Bei Änderungen an der Tagebuch-Fußwegglättung `WALK_VERSION` in `timeline/foot_cache.py` erhöhen. Der Inhalt der lokalen OSM-Datei geht automatisch in die Version ein. Eine geänderte Fußwegversion allein löst keine neue Straßenanpassung aus. Ein erfolgreich geprüfter Tag ohne Treffer zählt als erledigt.
- Die Fußweggeometrie liegt getrennt von den Straßen in `MovementDay.walk_geometry`. Der Fingerabdruck bindet sie an Messpunkte, Reihenfolge, Segmentgrenzen, Bewegungsart, Parkübergänge und manuelle Zwischenpunkte. Bei Flugabschnitten werden beide Kartenvarianten berücksichtigt. Bei fehlender Übereinstimmung bleibt die Messspur sichtbar. Manuelle Änderungen stoßen nach dem Speichern oder Löschen direkt die Fußwegberechnung an. Google Health bleibt unabhängig.
- Bei einer Änderung beide Versionen prüfen. Die Tests `timeline.test_foot_cache` und `timeline.test_history_movement` decken Anzeige, Kartenwechsel, Nachberechnung und Fortsetzung ab. Im Dienstprotokoll aktuelle und ältere Tage sowie ausstehende Anpassungen getrennt kontrollieren.
- `MovementDay` speichert pro Konto und Tag die Klassifikation, Evidenz, Referenzen der Stützpunkte und optionale Geometrie. Version des Algorithmus, Verwendung von OSRM, Messwerte, Segmentgrenzen, wirksame Aktivitätsereignisse, WLAN-Abfahrten und Doze-Verbindungen gehen in den Fingerabdruck ein. Bei gleichbleibendem Fingerabdruck entfällt eine vollständige Neuberechnung. Ein vorübergehender Routerausfall markiert den Tag für einen erneuten Versuch und kann vorhandene gültige Treffer desselben Fingerabdrucks weiterverwenden. Der Analysetag begrenzt Routingversuche auf 36 und gespeicherte Abschnitte auf 600.
- `diary_map()` erstellt die Daten der Tageskarte. `map_movement()` zeigt gespeicherte Schätzungen nur, wenn die referenzierten Stützpunkte weiterhin zusammenhängend und in derselben Reihenfolge vorliegen. Für eine Doze-Schätzung prüft es die Lückenendpunkte erneut. `day_segments()` liefert die zusammengefasste Bewegungsanzeige für Android ohne Liniengeometrien oder interne Belege.
- Änderungen am Verhalten der gespeicherten Bewegungsauswertung brauchen eine passende Aktualisierung von `ALGORITHM_VERSION`. Prüfe außerdem, ob neue Datenquellen in den Fingerabdruck einfließen müssen und ob der Fallback bei unvollständigen oder später eintreffenden Daten weiterhin greift.
- Für Änderungen an Fahrtkandidaten und Rückkehr eignen sich die synthetischen Fälle in `timeline.test_drive_continuity`, `timeline.test_vehicle_context` und `timeline.test_movement`. `timeline.test_drive_route` und `timeline.test_context_route` prüfen Routenantworten und Mehrdeutigkeit ohne echte Standortdaten. `timeline.test_location_diary`, `timeline.test_road_gap` und `timeline.test_waypoints` prüfen Segmentgrenzen, Lücken und manuelle Korrekturen. `timeline.test_history_movement` prüft die historische Nachberechnung.
- Für den integrierten Stand und die Karte gelten die Vorgaben aus [AGENTS.md](../AGENTS.md) und [deploy/RELEASE.md](../deploy/RELEASE.md). Im VM-Browser sowohl die Originalansicht als auch die geglättete Ansicht prüfen. Synthetische Messpunkte genügen, um einen festen Wegpunkt, eine widersprüchliche Fahrt und eine echte Lücke zu überprüfen.

## Vergleich mit Valhalla

Die Tageskarte bietet „Glättung vergleichen“ an, wenn beide privaten Router konfiguriert sind und Standortdaten vorliegen. Der Parameter `vergleich=1` öffnet den Vergleich direkt. Links enthalten nur den Tag und den Ansichtsmodus. Beim Schließen kehrt die Karte zur vorherigen Darstellung zurück.

Die normale Analyse bleibt bei OSRM. Der Vergleich berechnet die Straßenabschnitte für beide Dienste neu. Für reine GPS-Spuren prüft die Anwendung bei Valhalla die Projektionen und den Verlauf von `trace_attributes`, die Fahrzeit, Länge, Unterbrechungen und plausible Alternativen. Die interne Freigabestufe ist keine vom Router gemessene Wahrscheinlichkeit. Manuelle Stützpunkte bleiben verpflichtend. Die Ladeplanung bleibt bei OSRM.

`RoutingComparisonDay` speichert vollständige Ergebnisse je Konto, Datum und Flugeinstellung unabhängig von `MovementDay`. Änderungen der Quelldaten und Wegpunkte führen zu einem neuen Fingerabdruck. Nach einem Kartenwechsel beim Vorberechnen `--refresh` verwenden. Bei einer Änderung der Vergleichsregeln `COMPARISON_VERSION` erhöhen.

```sh
python manage.py compare_diary_routing --username NAME --start 2026-12-01 --end 2026-12-30 --refresh
```

Der Zeitraum ist inklusive. Die Ausgabe trennt einseitig akzeptierte Abschnitte von unterschiedlichen Linien für denselben Abschnitt. Der beidseitige Abstand zur jeweils anderen Linie wird an bis zu 64 Stellen pro Richtung geschätzt. Weder ein großer Abstand noch eine höhere Trefferzahl beweisen, welche Linie stimmt. Die Rechenzeit umfasst die jeweilige Analyse inklusive Routeranfragen und manueller Linien, ohne vorheriges Laden der gemeinsamen Eingabedaten.

Für den Betrieb beide Router im privaten Compose-Netz unter verschiedenen Dienstnamen starten. Die App verwendet `OSRM_URL=http://routing:5000` und `VALHALLA_URL=http://valhalla:8002`. Das Autoprofil benötigt mindestens 32 Orte sowie drei Alternativen für Fahrten mit zwei Punkten. Die Reiseplanung wird mit `VACATION_ROUTER=valhalla` oder `VACATION_ROUTER=osrm` und Neuerstellung des App-Containers umgestellt. Ohne Auswahl gilt OSRM. Bei Nichterreichbarkeit kennzeichnet die Reiseplanung Luftlinien ohne Fahrzeit. Ohne Valhalla-URL entfällt die Vergleichsansicht.

### Temporärer Betrieb beider Straßenmodelle

Mit `DIARY_ROUTER_USER` wird die Modellauswahl für genau einen Benutzernamen freigeschaltet. Ohne Wert bleibt OSRM für die Tageskarte aktiv. Die Sitzung merkt sich die Auswahl. Sie steuert die Darstellung von Straßen und Spazierwegen im Standorttagebuch, einschließlich der manuellen Wegpunkte. Bei OSRM bleibt der lokale Fußwegabgleich aktiv. Valhalla nutzt das Fußgängerprofil für dicht gemessene Spuren und plausibilisierte einzelne Verbindungen. Ungeeignete Abschnitte behalten ihre Messlinie. Andere Quellen bleiben unverändert. Der Streckenverlauf legt unabhängig davon fest, welche Linien die Karte anpasst. Der separate Vergleich bleibt verfügbar.

Auf grfcloud läuft die reguläre Bewegungsanalyse unverändert. Zwei Minuten nach ihrer geplanten Startzeit startet der zusätzliche systemd-Timer `rainer-diary-routers.timer` alle 15 Minuten den Befehl `prepare_diary_routers`. Dieser prüft die zehn jüngsten lokalen Kalendertage einschließlich heute, beginnend mit dem neuesten. Er verwendet den Vergleichscache bei unveränderten Eingaben. Die Standardansicht mit Flugerkennung wird vorberechnet. Die Variante ohne Flugerkennung lässt sich bei Bedarf separat laden. Fehlende Ergebnisse werden bei späteren Läufen erneut versucht.

Die beiden Unit-Dateien aus `deploy/` gehören nach `/etc/systemd/system/`, das gleichnamige Python-Skript nach `/usr/local/lib/`. Als root mit Modus 0644 installieren und vor Aktivierung die lokalen Containernamen und cgroup-Pfade prüfen. Die Journalmeldungen vor und nach jedem Lauf enthalten Speicherwerte in MiB, den belegten Notswap in KiB, die kumulierten Swap-Seitenzähler und den vollständigen Speicherdruck über 60 Sekunden. Peak-Werte gelten seit Containerstart. Ein übersprungener Lauf bei exklusiver Deploymentsperre wird zum nächsten Termin nachgeholt.

Zum Beenden unter der Deploymentsperre den zusätzlichen Timer mit `systemctl disable --now rainer-diary-routers.timer` abschalten. Nach Ende des laufenden Jobs die beiden Unit-Dateien und das Messskript entfernen, `systemctl daemon-reload` ausführen und die Variable aus der App-Konfiguration entfernen. Beim nächsten Neuerstellen des App-Containers fällt die Auswahl auf OSRM zurück. Die Reiseplanung nutzt weiterhin ihren eigenen Provider. Die Tabelle für den direkten Vergleich bleibt erhalten.

### Anschlüsse und Sichtbarkeit

Bei zwei direkt benachbarten automatischen Valhalla-Fußwegabschnitten derselben Gehphase entfernt die Anzeige den Umweg zum gemeinsamen GPS-Messpunkt, sofern beide projizierten Wegpunkte exakt übereinstimmen. Der Wegpunkt auf dem Weg bleibt in beiden Linien enthalten, auch bei einer Kehre. Die Regel verbindet weder getrennte Phasen noch Lücken oder manuell bearbeitete Kanten. Für diese Änderung ist nur die Version des Vergleichscaches maßgeblich.

Die Quellenauswahl unter der Tageskarte betrifft die Anzeige und die zugehörigen Kartenmarkierungen. Sie beeinflusst weder die erfassten Daten noch die Berechnung. Die Auswahl wird für das jeweilige Konto im Browser gespeichert. Bei vorhandener Tagebuchspur ist diese zunächst die einzige sichtbare Quelle.
