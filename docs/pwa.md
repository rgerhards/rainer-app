# Installierbare Web-App (PWA)

Die Rainer-App ist zugleich eine installierbare Web-App. Es gibt nur eine
Anwendung: Im Browser funktioniert alles wie bisher, ob die App installiert ist
oder nicht. Die Installation (Chrome/Android: „App installieren“, iOS Safari:
„Zum Home-Bildschirm“) fügt ein Startsymbol, ein eigenes Fenster, eine Verknüpfung zu den Einstellungen am Symbol und Offline-Lesen hinzu. Die Android-APK für
Mittagessen bleibt davon unberührt.

## Bausteine

| Teil | Ort | Zweck |
| --- | --- | --- |
| Manifest | `/manifest.webmanifest` (`core/pwa.py`) | Name, Symbole, Farben, Einstellungen |
| Service Worker | `/sw.js` (`templates/pwa/sw.js`) | Offline-Vorrat für Seiten und Bilder, App-Hülle |
| Offline-Seite | `/offline/` | Listet gespeicherte Seiten je Modul |
| Seitenskript | `static/js/pwa.js` | Registrierung, Offline-Hinweis, Schutz vor Offline-Absenden |
| Symbole | `static/pwa/` | 192/512 px, maskierbar, Apple-Touch-Icon |

Manifest, Worker und Offline-Seite enthalten keine Kontodaten und sind ohne
Anmeldung erreichbar (`core.pwa.public`). Registriert wird der Worker nur auf
Seiten angemeldeter Konten.

## Verhalten

- **Seiten**: Netz zuerst. Erfolgreiche HTML-Antworten unter der Startseite und
  den Modulpräfixen werden mit Zeitstempel gespeichert. Offline erscheint die
  gespeicherte Fassung mit Hinweis auf ihren Stand, sonst die Offline-Seite.
  Die Aufgabenvorschau lädt die Startseite separat online. Im gespeicherten
  HTML bleibt nur der Link zu den Aufgaben.
- **Bilder** der Module (z. B. Gerichtsfotos) werden ebenso vorgehalten.
  Kartenkacheln fremder Server nicht.
- **Grenzen**: höchstens 14 Tage, 200 Seiten und 300 Bilder; ältere Einträge
  verfallen beim nächsten Worker-Update.
- **Schreiben** geht nur online. Offline verhindert `pwa.js` das Absenden; die
  Eingaben bleiben im Formular stehen.
- **Abmelden** sendet `Clear-Site-Data: "cache", "storage"` und löscht damit
  Vorrat und Worker. Leitet eine Seite online zur Anmeldung um (Sitzung
  abgelaufen, Konto gesperrt) oder wird die Anmeldeseite geöffnet, löscht der
  Worker den Vorrat ebenfalls. Ohne Netz bleibt der Vorrat bis zu 14 Tage auf
  dem Gerät, auch wenn die Sitzung (8 Stunden) inzwischen abgelaufen ist; das
  ist der Zweck des Offline-Lesens. Für besonders schützenswerte Module
  `offline=False` setzen. Das gilt derzeit für Reisen, Gesundheit und Geldanlagen. Bereits
  gespeicherte Seiten eines solchen Moduls löscht der Worker beim nächsten Update.
- Beim nächsten Online-Aufruf nach einem Wechsel von Konto oder Modulauswahl erkennt der Worker die geänderte Profilkennung und entfernt die persönlichen Seiten und Bilder. Einstellungen und empfangene Freigaben gehören nicht zum Offline-Vorrat.
- **Statische Dateien** kommen sofort aus dem Vorrat und werden im Hintergrund
  aktualisiert.
- **Updates**: Die Worker-Version ist ein Hash über Skript, Modulliste und den
  Inhalt der App-Hülle (CSS, Skripte, Symbole). Jede Auslieferung mit Änderungen ersetzt den Worker.

## Neue Module

Ein Modul, das sich wie gewohnt über `core.modules.Module` registriert, ist
standardmäßig für das Offline-Lesen vorgesehen. Das öffentliche Manifest enthält keine modulspezifischen Verknüpfungen.

Soll ein Modul keine Seiten auf dem Gerät hinterlassen, setzt es
`offline=False`:

    assistant_module = Module("finance", "Finanzen", "finance:overview", "finanzen/",
                              "finance.urls", offline=False)

Downloads (PDF, GPX, APK) und Formular-POSTs werden nie gespeichert.
Seiten sollten einen sprechenden `{% block title %}` haben, weil die
Offline-Seite ihn als Linktext verwendet.
