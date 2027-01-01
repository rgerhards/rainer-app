# E-Auto-Routing

Bei konfigurierter `VALHALLA_URL` verwendet die E-Auto-Planung standardmäßig Valhalla, sonst OSRM. Mit `EV_ROUTER=osrm` und `OSRM_URL` kann der Betrieb nach Neuerstellung des App-Containers auf OSRM zurückgestellt werden. Die Auswahl ist unabhängig von Reiseplanung und Zeitachse. Nur lokale Dienste verwenden.

Der gespeicherte Plan enthält das Feld `router`. Ältere Pläne ohne dieses Feld gehören zu OSRM. Alternativen und nachgeladene Autobahnzufahrten verwenden den Router des Hauptplans. Vor dem Abschalten von OSRM die alten Pläne berücksichtigen. Neue Berechnungen ersetzen den jeweiligen Plan erst bei Erfolg.

Für jeden Streckenabschnitt berechnet Valhalla eine Zeile von der Einfahrt zu den Ladeorten und zum Abschnittsende sowie eine Spalte von den Ladeorten zum Abschnittsende. Die Differenz zur direkten Verbindung ergibt Umweg und Zeitaufschlag. Bei unvollständigen Matrixdaten wird die Strecke über die Station einzeln geprüft, höchstens zwölf Mal pro Gruppe von bis zu 72 Ladeorten. Eine fehlende direkte Verbindung wird ebenfalls nachgeprüft. Die Grenzen bleiben bei 120 m Abstand zum Straßennetz, 8 km Umweg und 15 Minuten Zusatzzeit.

Bei technischen Valhalla-Fehlern kann die App innerhalb des verbleibenden Zeitbudgets von 18 Sekunden den gesamten neuen Hauptplan über OSRM berechnen. Eine fachlich abgelehnte Route löst keinen Wechsel aus. Ein Fehler beim Nachladen von Zufahrten oder Alternativen ändert den Router eines gespeicherten Plans nicht.

Zur Betriebsprüfung ohne Speicherung in der Django-Shell `timeline.ev_routing.plan("Würzburg", "Bamberg")` und die Gegenrichtung ausführen. Im Ergebnis `router`, die Ladeorte und die Umwege kontrollieren. Für die Raststätte Riedener Wald zusätzlich die Zufahrt über `timeline.motorway.access` prüfen. Bei Valhalla kann der tatsächliche Einfädelpunkt innerhalb des Auffahrtsschrittes liegen.
