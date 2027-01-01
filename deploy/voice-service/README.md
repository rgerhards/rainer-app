# Sprachdienst für Aufgaben auf rg-ws

| Teil | Betrieb |
| --- | --- |
| Web und gekoppelte Geräte | Rainer-App auf grfcloud, 172.19.2.2. Django prüft die Anmeldung und sendet Audio oder Text über HTTPS. |
| Auswertung | KVM-Gast **rg-ws**, 172.19.2.4 auf xen22. Docker-Container `rainer-voice-pilot`, TCP 18473, nur von grfcloud. Kein öffentlicher Endpunkt. |
| Dateien | `/home/rger/rainer-voice-pilot` auf der NVMe-Systemplatte. Die Modelle und der private Schlüssel sind schreibgeschützt eingebunden. |
| Quellen | [Python-Dienst](../voice_pilot.py), [Dockerfile](Dockerfile), [Paketversionen und SHA-256](requirements.lock), [Compose](compose.yaml), [Deployment](deploy.sh), [Django-Client](../../tasks/voice.py). |

Der Sprachdienst hat einen eigenen Releasezyklus. Das grfcloud-Deployment aktualisiert ihn nicht.

## Optionale KI-Diagnose für Aufgaben

Die Diagnose ist standardmäßig aus. Jeder Benutzer entscheidet in den persönlichen
Einstellungen über die eigenen Anfragen aus Web und Android. Reine Transkription
und Tonaufnahmen werden nicht protokolliert. Sobald der Benutzer den Text zur
Auswertung sendet, enthält die Modellanfrage auch den korrigierten oder diktierten Text.

Für den Betrieb zuerst den Sprachdienst und danach Django samt Migration und
Hintergrunddienst aktualisieren. Ein eigenes zufälliges Dienstgeheimnis (32
Zufallsbytes als 64 Hexzeichen) auf rg-ws als private Datei
`$HOME/rainer-voice-pilot/diagnostic.token` (rger, 0600) und bei der Django-App
als `VOICE_DIAGNOSTIC_TOKEN` bereitstellen. Keine Anmeldedaten oder Schlüssel
anderer Dienste wiederverwenden. Bei Rotation beide Dienste aktualisieren.
Ohne Konfiguration auf Django-Seite bleibt der normale Aufruf aktiv.
Bei abweichenden Geheimnissen weist der Pilot Diagnoseanfragen ab.

Der interne Diagnosepfad erfordert die bekannte Quelladresse und das
Dienstgeheimnis über TLS. Django entfernt den Diagnoseanteil vor der Ausgabe.
`VoiceDebugRecord` enthält den mit dem bestehenden Fernet-Schlüsselbund
verschlüsselten Modellaufruf samt Originalantwort und Aufgabenvorschlag.
Bei einer unlesbaren Modellantwort fehlt der Vorschlag. Es gibt keinen
öffentlichen Lese-Endpunkt. Nur für eine autorisierte Fehlersuche gezielt
den betreffenden Datensatz des Benutzers über `consent__owner` und Zeitpunkt
eingrenzen und mit `accounts.services.encryption().decrypt(bytes(row.encrypted_data))`
im geschützten Django-Kontext entschlüsseln. Keine Inhalte in Betriebslogs kopieren.

Deaktivieren löscht die Einträge des Benutzers sofort. Der laufende Dienst
`refresh_energy --watch` entfernt Einträge ab 30 Tagen in jedem Durchlauf
(normalerweise alle fünf Minuten). Die Frist betrifft die Anwendungsdatenbank.
Für Sicherungen gilt die separate Aufbewahrung der jeweiligen Sicherung.

## Sprachverarbeitung

Bei einer Aufgabenauswertung trennt Qwen zunächst Titel und Zeitangabe.
Nur bei einer Zeitangabe folgt ein zweiter Aufruf mit diesem Fragment.
Er liefert den Wochentag, die Uhrzeit und den Abstand in Wochen. Beide
Aufrufe verwenden dasselbe geladene Modell. Die Dauer `llm_ms` umfasst beide.
Der reine Whisper-Aufruf für die Texteingabe startet keine Aufgabenauswertung.

Django vergleicht den Zeitvorschlag mit dem ursprünglichen Text. Eindeutige
Angaben wie „samstags“, „am Samstag“ und „halb acht“ haben Vorrang. Bei
einer unlesbaren zweiten Antwort wird der Text weiterhin ausgewertet.
Der Entwurf muss vor dem Speichern geprüft werden. Bei aktivierter Diagnose
enthält `trace` die erste Anfrage und Antwort sowie unter `trace.time`
die zweite Anfrage und Antwort, sofern der zweite Aufruf stattgefunden hat.
Für das experimentelle Diktat zuerst den Sprachdienst auf rg-ws aktualisieren,
danach Web und APK. Der neue interne Aufruf `PUT /transcribe` liefert nur
`text` und `asr_ms` aus Whisper. Die eigene HTTP-Methode verhindert, dass ein
älterer Pilot die Aufnahme als Aufgabenanfrage verarbeitet. Für Vorschläge
verwendet Django weiterhin `POST /` mit Text oder Audio.
Bei Ausfall bleiben manuelle Aufgaben benutzbar. Der Dienst verarbeitet eine Anfrage zur Zeit.
Whisper Small nutzt vier Threads, Qwen2.5 3B Instruct Q4_K_M sechs. Beide laden erst bei Bedarf
und bleiben mit `VOICE_KEEP_LOADED=1` initialisiert. Ohne diese Variable gilt pro Modell ein
Leerlauf von zehn Minuten. Die gemeinsam genutzte VM hat 8 GiB Swap auf `/swapfile` und globale
Swappiness 60. Nur der Container nutzt 80. Das Limit von 3400 MiB begrenzt hier nicht den Swap.
Das Deployment verändert weder VM noch Swap-Konfiguration.

## Betrieb und Wiederanlauf

Auf rg-ws als rger prüfen. Der Pilot hat bewusst keinen Autostart. Nach einem Neustart
den vorhandenen Container mit `docker start rainer-voice-pilot` starten.

```sh
docker inspect -f '{{.State.Status}} {{.Config.Image}} {{.Config.Cmd}}' rainer-voice-pilot
docker port rainer-voice-pilot
docker stats --no-stream rainer-voice-pilot
free -h
```

Der ursprüngliche Pilot läuft mit `voice_v4.py` und `lib/` im Hostverzeichnis. Beim ersten
Umstieg diese Dateien samt altem Container für den Rückweg behalten. Das neue Image
enthält den Code, alle Python-Abhängigkeiten und das öffentliche Zertifikat.
`docker exec rainer-voice-pilot python -B health.py` prüft ab diesem Stand lokal TLS und
HTTP ohne Modellstart. Den gesamten Weg nach dem Wechsel mit einer synthetischen
Aufgabe auf [der Sprachseite](https://rainerapp.grf.gerhards.net/tasks/sprachtest/) prüfen.
Vor der Bestätigung abbrechen, wenn keine Aufgabe entstehen soll.

## Auslieferung von Windows aus

PowerShell 7, Git und Windows OpenSSH mit bereits geprüftem SSH-Hostschlüssel für
`rger@172.19.2.4` verwenden. Auf rg-ws sind Linux amd64, Docker Engine 28 mit BuildKit,
Compose v2.33, Bash, curl, OpenSSL, flock und Zugriff auf Docker erforderlich.
Der Build benötigt Docker Hub, PyPI und die CPU-Wheels von llama-cpp-python.
Nur einen geprüften Commit angeben. Uncommittete Dateien werden nicht übertragen.

```powershell
$rev = git rev-parse HEAD
./deploy/voice.ps1 -Revision $rev
./deploy/voice.ps1 -Revision $rev -Apply
```

Ohne Schalter erfolgt nur die Vorprüfung von Ziel, Compose, Modellen, TLS und Altcontainer.
Beim Anwenden hält das Skript eine eigene Sperre und baut das neue Image vor dem Wechsel.
Es stoppt den Altcontainer für den [Modelltest](smoke.py), damit keine zwei Modellsätze
gleichzeitig im RAM liegen. Kurze Unterbrechung einplanen. Danach startet der neue
Container mit HTTPS-Prüfung. Bei Fehlern versucht das Skript den alten Container
wiederherzustellen. Ein gesunder identischer Commit wird nicht neu gestartet.

Bei Verbindungsabbruch zuerst `docker ps -a --filter name=rainer-voice` prüfen.
Der vorherige Container heißt nach erfolgreichem Wechsel `rainer-voice-pilot-previous-…`.
Für eine manuelle Rückkehr zunächst den neuen Container stoppen und umbenennen,
dann den ausgewählten Vorgänger wieder `rainer-voice-pilot` nennen und starten.
Den Zugriff von grfcloud prüfen. Es gibt keine automatische Löschung alter Images.

## Ersteinrichtung oder Wiederherstellung

1. Auf rg-ws das private Verzeichnis mit `install -d -m 700 ~/rainer-voice-pilot` anlegen.
   Den zum [öffentlichen Zertifikat](../../tasks/voice.pem) passenden Schlüssel aus
   geschützter Sicherung als `~/rainer-voice-pilot/voice.key` für rger mit Modus 0600
   bereitstellen. Private Schlüssel gehören weder ins Repository noch ins Image.
2. Falls der Schlüssel fehlt, ein neues Schlüsselpaar auf rg-ws in einem frischen
   Verzeichnis erzeugen. Das öffentliche Zertifikat als `tasks/voice.pem` einchecken
   und den Wechsel mit dem grfcloud-Release koordinieren. Die App vertraut nur diesem
   Zertifikat. Das bisherige läuft am 30. März 2027 um 18:01 UTC ab.

   ```sh
   umask 077
   cd "$(mktemp -d "$HOME/voice-tls.XXXXXXXX")" || exit 1
   openssl req -x509 -newkey rsa:3072 -nodes -days 365 -subj /CN=rg-ws \
     -addext 'subjectAltName=IP:172.19.2.4' -keyout voice.key -out voice.pem
   openssl x509 -in voice.pem -noout -dates -fingerprint -sha256
   ```

3. Nach Bereitstellung des passenden Schlüssels mit `./deploy/voice.ps1 -Revision $rev -Apply -Bootstrap`
   installieren. [models.sh](models.sh) lädt fehlende Dateien aus festgelegten Hugging-Face-Revisionen
   und prüft [SHA-256](models.sha256). Vorhandene abweichende Dateien werden nicht ersetzt.
   Alternativ die geprüften Dateien `small/` und `three.gguf` aus Sicherung übernehmen.
   Ohne bisherigen Container ist kein automatischer Rückweg möglich.

Für Tests in der lokalen VM `python3 -B deploy/test_voice_deploy.py` und
`python3 -B deploy/test_voice_idle.py` ausführen. Die Deployment-Tests verwenden
temporäre Schlüssel und einen simulierten Docker-Dienst.
