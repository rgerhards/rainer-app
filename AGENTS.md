# Agenteneinsatz

Für die Implementierung geeignete Agenten einsetzen. Das kleinste ausreichend leistungsfähige Modell wählen, üblicherweise höchstens GPT-6.2 Sol mit mittlerem Reasoning. Für Reviews bevorzugt GPT-6.1 Luna oder GPT-6.2 Luna mit hohem Reasoning verwenden, sofern verfügbar. Andernfalls die verfügbare, ausreichend leistungsfähige und möglichst kostengünstige Alternative wählen und die Auswahl nennen.

## Funktionsumfang von Web und Android

Die Android-App ist eine Teilmenge der Web-App. Alle fachlichen Funktionen und Ausgaben der Android-App müssen auch im Web verfügbar sein. Insbesondere müssen sich alle Stammdaten im Web anzeigen, anlegen, bearbeiten und löschen lassen. Bei Offline-Daten den Abgleich in beide Richtungen und den Schutz vor konkurrierenden Änderungen mitplanen und testen. Ausnahmen sind gerätespezifische Funktionen wie laufende Navigation, Sensorzugriff und direkte Fotoaufnahme. Die dazugehörigen fachlichen Daten bleiben im Web zugänglich und pflegbar.

## Zeitachse

Für Änderungen an Klassifikation, Routing oder Kartenglättung im Standorttagebuch siehe [Auswertung des Standorttagebuchs in der Zeitachse](docs/zeitachse-algorithmus.md).

## UI-Design

Für Änderungen an der Oberfläche den lokal geprüften Skill
[`skills/apple-design/SKILL.md`](skills/apple-design/SKILL.md) verwenden.
Herkunft, Prüfumfang und projektspezifische Grenzen stehen in
[`skills/apple-design/PROVENANCE.md`](skills/apple-design/PROVENANCE.md).
Die Rainer-App ist eine responsive Django-Webanwendung. Deutsche Texte,
Web-Semantik, bestehende Funktionen und Nutzervorgaben haben Vorrang vor
nativen Apple-Konventionen. Keine fremden Installer, Aktualisierungsskripte,
Fonts oder Symbole nachladen. Änderungen am vendorten Skill vor der Übernahme
erneut prüfen; der Prüfentscheid gilt nur für den dokumentierten Stand.

## Testbench und Deployments auf grfcloud

Nur wenn Rainer ihn ausdrücklich für das jeweilige produktive Release beauftragt hat,
darf ein Projektagent dieses Release selbst auf grfcloud ausliefern und bei Fehlern
zurückrollen. Die Freigabe gilt ausschließlich für diesen Auftrag. Ein Test- oder
Mergeauftrag allein erlaubt kein Deployment. Eine Übergabe an einen bestimmten
Chat ist nicht erforderlich. Parallele Lieferungen erst prüfen und abstimmen.

Bis eine gleichwertige CI eingerichtet ist, muss der ausführende Agent die lokale
VM-Testbench selbst starten und das Ergebnis prüfen. Fremde Testberichte und
fehlende GitHub-Checks ersetzen den eigenen Lauf nicht. Vor einem Merge den
integrierten PR-Stand mit `bash deploy/testbench.sh REV` prüfen, bei UI-Änderungen
zusätzlich die betroffenen Abläufe im VM-Browser testen. Bei Fehlern, ungeklärten
Auslassungen oder fehlender Testumgebung stoppen. Bei geändertem Stand erneut testen.

Verbindliche Schritte in [deploy/RELEASE.md](deploy/RELEASE.md). Vor Aktivierung
Live-Version und aktuelles origin/main abgleichen. Jedes Deployment hält auf grfcloud
`/run/lock/rainerapp-bars-deploy.lock` mit `flock` exklusiv vom Live-Abgleich bis zur
Gesundheitsprüfung einschließlich möglichem Rollback. Keine parallelen manuellen
Umschaltungen. Stand, Testergebnisse, Sicherung und offene Punkte melden.
