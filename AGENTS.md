# Agenteneinsatz

Für die Implementierung geeignete Agenten einsetzen. Das kleinste ausreichend leistungsfähige Modell wählen, üblicherweise höchstens GPT-6.2 Sol mit mittlerem Reasoning. Für Reviews bevorzugt GPT-6.1 Luna oder GPT-6.2 Luna mit hohem Reasoning verwenden, sofern verfügbar. Andernfalls die verfügbare, ausreichend leistungsfähige und möglichst kostengünstige Alternative wählen und die Auswahl nennen.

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

## Deployments auf grfcloud

Die [Befehle für lokale Testbench, Merge, Live-Abgleich und Rollback](deploy/RELEASE.md)
gelten für alle Projektchats entsprechend der folgenden Zuständigkeit.

Für alle Sessions übernimmt der Codex-Chat **„Konzept für modulare Assistenz-App“** (Host `local`, Chat-ID `01a2459e-aa16-78d2-80ba-5f7b07abbad2`) die produktiven Deployments der Rainer-App einschließlich Rollback. Rainer hat die direkte Übergabe von Release-Aufträgen aus den Projektchats an diesen Chat autorisiert.

Die liefernde Session testet ihre Änderung, veröffentlicht sie auf `main` und schickt dem Koordinationschat für ein anstehendes Deployment den Commit, die Testergebnisse, etwaige Migrationen oder benötigte Konfiguration (ohne Geheimnisse) und einen konkreten Live-Prüfschritt. Der Koordinationschat gleicht parallele Lieferungen mit `origin/main` ab, aktiviert das gemeinsame Image, prüft die betroffenen Funktionen und meldet das Ergebnis an die beteiligten Sessions zurück.

Jedes Deployment der Rainer-App muss auf grfcloud `/run/lock/rainerapp-bars-deploy.lock` mit `flock` exklusiv halten, vom Prüfen des laufenden Images über Umschalten, Gesundheitsprüfung und gegebenenfalls Rollback. Unter der Sperre den tatsächlichen Live-Stand erneut prüfen und keine laufenden Funktionen durch eine ältere oder unvollständige Version ersetzen. Derselbe Lock gilt für alle Chats und Deployment-Wege. Vor einem Deployment den aktuellen Stand von `main` und parallel laufende Änderungen berücksichtigen; eine lokale Änderung ist nicht schon deshalb auf GitHub, weil sie live ist.
