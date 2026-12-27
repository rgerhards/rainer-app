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
Mit `RAINER_TEST_TMPDIR` lässt sich für den jeweiligen Lauf ein anderes temporäres
Verzeichnis mit Linux-Dateirechten und Ausführungsrechten wählen. Die Vorgabe
ist `/tmp`. Ein ausreichend großes tmpfs vermeidet Schreiblast auf der WSL-Platte.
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
git archive und prüft Django. Bei normalem `--apply` kann er nach erfolgreichem
`migrate --check` vorhandene Release-Sicherungen weiterverwenden. Dazu müssen
mindestens zwei vollständige, nicht leere reguläre Dateien
`backups/release-XXXXXXXX/deploy-no-google-health.dump` ohne Symlinks vorhanden sein.
Die jüngste darf höchstens 24 Stunden alt sein. In diesem Fall protokolliert
das Skript den jüngsten verwendeten Dump und überspringt Sicherung und Rotation.
In allen anderen Fällen und vor jeder Aktivierung mit `--additive-migrations`
erstellt es eine geschützte Sicherung, liest das Archiv vollständig mit
`pg_restore` und benennt es erst danach in `deploy-no-google-health.dump` um.
Direkt vor der Aktivierung prüft es origin/main erneut.
Während des Wechsels bedient eine temporäre Webinstanz des alten Images die
Anfragen. Der Worker bleibt einfach vorhanden. Geprüft werden beide Container,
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

### Übergabe der Webanfragen

Voraussetzungen sind Docker Compose mit `!override` (ab 2.24.4), Python 3 auf
dem Host, Traefik mit Docker-Provider und Platz für eine weitere Webinstanz
(aktuell 512 MiB Limit) und deren Datenbankverbindungen. Der alte Code muss
auch nach optionalen Migrationen weiter funktionieren. Sperren in der Datenbank,
Ausfälle des Proxys oder des Hosts und inkompatible Änderungen können weiterhin
zu Unterbrechungen führen.

Der Prozess startet `rainerapp-handover` aus dem alten App-Service. Er übernimmt
Netze, LAN-Beschränkung, Uploadlimit und TLS, erhält eigene Traefik-Namen und
eine höhere Priorität. Ein direkter Login-GET prüft die Instanz, bevor ihr
Docker-Healthcheck die Route freigibt. Erst nach HTTPS-Antwort mit
`X-Rainer-Handover: active` darf Compose den regulären Dienst ersetzen.
Nach erfolgreichem direktem Test wird die Hilfsroute zurückgezogen. Der Prozess
wartet auf die reguläre HTTPS-Antwort ohne Markierung, prüft die Assets und
beendet die Reserve mit einer Schonfrist. Bei Rollback übernimmt sie erneut.

Bei abgebrochenem Lauf unter der gemeinsamen Sperre zuerst den Antwortheader,
beide Images, den Worker und die persistierte Version prüfen. Eine noch aktive
Reserve niemals ungeprüft entfernen. Zuerst regulären Dienst wiederherstellen,
direkt prüfen, dann auf der Reserve `/tmp/route-ready` entfernen, den Wegfall
des Headers und den normalen Login über HTTPS verifizieren und erst dann
die Reserve geordnet stoppen und entfernen. Bei unklarer Lage eskalieren.

Zusatztest ausschließlich in einer lokalen Wegwerf-VM mit eigenem Docker-Daemon:
`bash deploy/test-handover.sh`. Ein temporärer Traefik erhält Zugriff auf den
Docker-Socket. Nur vertrauenswürdige Images verwenden. Das Skript misst nach
dem Kaltstart ohne HTTP-Retries den Hin- und Rückwechsel mit synthetischen
Antworten und einem Testzertifikat auf Loopback. Über `TEST_TRAEFIK` kann die
Version gewählt werden. Die produktive TLS-Prüfung bleibt unverändert.

Nach Erfolg den auftragsspezifischen Live-Test durchführen. Anmelden nur über
den regulären Zugang. Aktive SHA, Sicherung, Checks und offene Sichtprüfungen melden.

## Umfang der Release-Sicherung

Nur der Deploy-Dump lässt die Inhalte von `health_archivemeasurement`,
`health_exerciseroute`, `health_weightmeasurement` und `health_archivestream`
aus. Das Schema bleibt vollständig. Impfungen, Google-Verbindung, Schlüssel
und Freigaben bleiben enthalten. Die reguläre Datensicherung bleibt vollständig.
Bisherige `database.dump` werden weder mitgezählt noch von dieser Rotation entfernt.

Nach einem notwendigen Restore in eine leere Datenbank die Verbindung prüfen,
Gewichtsdaten mit dem regulären Abruf aktualisieren und die Archivhistorie
vom konfigurierten Startdatum neu laden. Die fehlenden Stream-Zeilen legt der
Importer neu an. Abrufzähler der Verbindung können bis dahin veraltet sein.
Fortschritt und Routen nach [Health-Anleitung](../health/README.md) kontrollieren.
Falls Google ältere oder gelöschte Werte nicht mehr liefert, wird für diese
die reguläre Vollsicherung benötigt. Ein Image-Rollback allein erfordert
keinen Neuabruf. Bei Migrationen an den ausgelassenen Daten vorab separat
eine vollständige Sicherung vorsehen.

## Aufbewahrung der Release-Sicherungen

Unter der exklusiven Sperre bleiben die zwei neuesten lesbaren Release-Dumps
erhalten. Erst nach vollständigem Lesen des neuen Dumps und eines Vorgängers
entfernt das Skript ältere deploy-no-google-health.dump in backups/release-XXXXXXXX.
Bis dahin ist vorübergehend Platz für drei Dumps erforderlich. Bei weniger als
zwei lesbaren Sicherungen wird nichts gelöscht. Unlesbare neuere Kandidaten
werden gemeldet und zur Prüfung behalten. Eine unterbrochene Sicherung heißt
deploy-no-google-health.partial. Konfigurationen, separate Importsicherungen und andere
Verzeichnisse bleiben unberührt. Die Leseprüfung ersetzt keinen Restore-Test.
