# Rainer-App testen und ausliefern

Es gilt [AGENTS.md](../AGENTS.md). Nur der für das jeweilige Release ausdrücklich
von Rainer beauftragte Agent darf selbst deployen und bei Fehlern zurückrollen.
Bis eine gleichwertige CI läuft, führt er die lokale VM-Testbench selbst aus.
Keine Übernahme fremder Testergebnisse als Ersatz. Bei Übergabe muss der neue
Agent für das Deployment beauftragt sein und den integrierten Stand selbst prüfen.
Dieses Dokument erteilt keine Freigabe.

## Lokale Testbench

Im Root eines aktuellen, sauberen Worktrees arbeiten. Fremde Änderungen in anderen
Checkouts erhalten. Unter Windows die Befehle mit `wsl.exe -d Ubuntu-24.04 --`
aufrufen oder eine Bash dieser lokalen VM im Checkout öffnen. Die Skripte
übersetzen Windows-Git-Verweise verknüpfter Worktrees. Für die folgenden
Git-Befehle in WSL bei einem solchen Worktree zuvor ausführen:

```bash
if test -f .git && grep -Eq '^gitdir: [A-Za-z]:' .git; then
  export GIT_DIR="$(wslpath -u "$(sed -e 's/^gitdir: //' -e 's/\r$//' .git)")"
  export GIT_WORK_TREE="$PWD"
fi
```

Benötigt werden Git mit Zugriff auf origin, GitHub CLI für den Merge, Python 3.12
mit venv, OpenSSL, die PDF-Werkzeuge aus dem Dockerfile sowie ein lokaler
Docker-Daemon mit Zugriff auf PostgreSQL 17 Alpine. Nur geprüfte Skripte aus
vertrauenswürdigem Checkout verwenden. PR-Diff einschließlich Abhängigkeiten,
Build und Tests vor Ausführung prüfen. WSL hat Zugriff auf Hostdateien.
Unbekannten Code nur in einer separaten Wegwerf-VM ohne Hostzugriff untersuchen.

```bash
set -euo pipefail
git status --short --branch
git worktree list
pr=2  # anpassen
git fetch origin main
git fetch origin "refs/pull/$pr/merge"
candidate=$(git rev-parse FETCH_HEAD)
base=$(git rev-parse origin/main)
head=$(git rev-parse "$candidate^2")
test "$(git rev-parse "$candidate^1")" = "$base"
git diff --check "$base" "$candidate"
git diff --stat "$base" "$candidate"
gh pr view "$pr" -R rgerhards/rainer-app --json headRefOid,mergeable,reviewDecision,statusCheckRollup
bash deploy/testbench.sh "$candidate"
python3 -B deploy/test_release.py
```

Ohne PR funktioniert auch `bash deploy/testbench.sh HEAD` für einen lokalen Commit.
Der Lauf erstellt ein Git-Archiv, ein venv und eine PostgreSQL-Instanz mit
zufälligem Loopback-Port und temporären Schlüsseln. Er prüft collectstatic,
Migrationsabgleich, Migrationen und die komplette Django-Suite und räumt danach auf.
Der zweite Befehl simuliert die Release-Schritte mit lokalen Ersatzdiensten.
Beide Befehle benötigen weder Produktionsdaten noch SSH.

Bei UI-Änderungen zusätzlich Chromium in der VM mit synthetischen Konten und
eigener Testdatenbank verwenden. 320, 390 und 1440 Pixel sowie bei Layoutänderungen
200 % Schrift und Hell/Dunkel prüfen. Konkrete Interaktion, Tastatur, Fehlerkonsole
und Netzwerk prüfen. Bei Karten öffentliche Musterkachel lokal abspielen, keine
privaten Koordinaten senden. Fehlende, übersprungene oder fehlgeschlagene Prüfungen
ausweisen. Keine grünen Checks aus dem Fehlen von GitHub-Checks ableiten.

## Merge und Übergabe

Nur bei Auftrag, erfolgreichem Review und grünen Prüfungen fortfahren. Bei Änderung
von Basis oder Head neu beginnen. Keine fremden Lieferungen ungeprüft aktivieren.

```bash
git fetch origin main
test "$(git rev-parse origin/main)" = "$base"
gh pr merge "$pr" -R rgerhards/rainer-app --merge --match-head-commit "$head"
git fetch origin main
rev=$(git rev-parse origin/main)
test "$(git rev-parse "$rev^1")" = "$base"
test "$(git rev-parse "$rev^2")" = "$head"
git diff --exit-code "$candidate" "$rev"
```

Bei Abweichungen stoppen, integrierten Stand prüfen und erneut testen. Übergabe
mit vollständigem Commit, Testbaum, Ergebnis, Migrationen, Konfiguration,
besonderen Dateien und konkretem Live-Prüfschritt. Keine Geheimnisse übergeben.

## Produktion auf grfcloud

Auf dem eingerichteten WSL-Rechner liegen in `~/.local/share/rainer-release/`
das öffentliche `ca.pem`, die zuletzt freigegebene signierte `rainer-lunch.apk`
und `apk.sha256` mit dem separat geprüften SHA-256 als reinem Hexwert.
Alternativ `--assets VERZEICHNIS`. Keine privaten Signaturschlüssel erforderlich.
SSH als rger mit vorab geprüftem Hostschlüssel, Zugriff auf origin und die
bestehenden sudo-Rechte sind erforderlich. Keine Secrets aus .env ausgeben.

```bash
git fetch origin main
# rev ist die vollständige, geprüfte SHA aus der Übergabe
test "$(git rev-parse origin/main)" = "$rev"
python3 deploy/release.py "$rev"            # nur Abgleich, kein Build oder Wechsel
python3 deploy/release.py "$rev" --apply    # nur für freigegebene Auslieferung
```

Vor jeder Aktivierung startet --apply die lokale Testbench für genau diesen
Commit erneut, bevor die Produktionssperre angefordert wird. Die lokalen
Browserprüfungen bleiben eine eigene Aufgabe. Standardmäßig stoppt --apply
bei ausstehenden Migrationen. Ausschließlich
für separat geprüfte, freigegebene additive Änderungen, mit denen das alte
Image weiterläuft, stattdessen --apply --additive-migrations verwenden.
Vorher Upgrade mit synthetischen Bestandsdaten testen. Destruktive Migrationen,
neue Dienste, geänderte Module oder Secrets brauchen einen eigenen Plan unter
derselben Sperre. Das Skript verändert nur die Image-Version im Compose-Betrieb.

Der Treiber überprüft den vollständigen Live-Commit und seine Abstammung
unter exklusivem flock auf `/run/lock/rainerapp-bars-deploy.lock`.
Bei gleichem Stand erfolgt kein Neustart. Für ein neues Release baut er aus
git archive, prüft Django, legt eine geschützte Sicherung unter backups/release-*
an und liest das Archiv vollständig mit pg_restore. Das prüft Lesbarkeit,
keinen echten Restore. Direkt vor der Aktivierung prüft er origin/main erneut.
App und energy-refresh wechseln gemeinsam. Geprüft werden beide Container,
HTTPS-Anmeldung, Zugriffsschutz, APK-Prüfsumme und statische Dateien.
Erst danach wird die Compose-Version dauerhaft gespeichert.

Bei Fehler nach dem Umschalten versucht der Prozess unter derselben Sperre
beide alten Images zu starten und die Anmeldung zu prüfen. Keine automatische
Datenrücksicherung. Bei Migrationsfehlern den Stand über showmigrations prüfen,
Teiländerungen und Backup dokumentieren und keine blinde Wiederholung vornehmen.
Bei Verbindungsabbruch oder fehlgeschlagenem Rollback unter derselben Sperre
Container, Image-Labels und persistierte Version erneut abgleichen. Keine
laufende Sperre entfernen. Vor manueller Rücksicherung Schreibzugriffe stoppen,
Datenverlust seit dem Backup beurteilen und Freigabe einholen.

Nach Erfolg den auftragsspezifischen Live-Test durchführen. Anmelden nur über
den regulären Zugang. Aktive SHA, Sicherung, Checks und offene Sichtprüfungen melden.
