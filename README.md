# Family

## Architekturentwurf

Die App läuft auf einer Linux-VM im lokalen Netz. Als Ausgangspunkt sind Django, PostgreSQL und serverseitig gerenderte Seiten mit gezielten JavaScript-Komponenten vorgesehen. Webprozess und Hintergrundworker verwenden dieselbe versionierte Anwendung. Anmeldung, Navigation und Betrieb werden einmal gepflegt. Ein Ausfall von Gmail darf weder die Belegansicht noch andere Module blockieren.

### Was zum Kern gehört

Der Kern stellt Benutzer, Sitzungen, Berechtigungsprüfung, Modulkatalog, Navigation, Dateizugriff und dauerhafte Hintergrundaufträge bereit. Jedes aktivierte Modul registriert eine stabile Kennung, Einstiegsseite, optionale Schnellaktionen, benötigte Rechte und Auftragstypen. Es besitzt seine Tabellen, Migrationen, Ansichten und Exportformate. Modulübergreifende Zugriffe erfolgen über dokumentierte Funktionen oder versionierte Ereignisse. Eine neue Datenart darf ein eigenes Modell und eine eigene Bedienoberfläche mitbringen.

Module werden mit einer geprüften Anwendungsversion ausgeliefert. Deaktivieren beendet neue Aufträge und blendet die Oberfläche aus. Datenlöschung ist ein eigener Vorgang. Integrierte Module teilen eine Vertrauensgrenze. Fremde Erweiterungen, aufwendige Dateikonverter oder später eine mobile GPS-Erfassung können in eigenen Prozessen laufen und eine eng berechtigte API verwenden.

### Bedienung

Unter „Startseite anpassen“ wählt jedes Konto die persönliche Wochenübersicht oder eine kompakte Startseite mit eigenen Bereichen. Die Auswahl verändert keine Zugriffsrechte. Die persönliche Ansicht kombiniert Aufgaben, Mittagessen, Belege und Reisen für das gewählte Datum. Die Strecken beruhen auf ausgewerteten Standortabschnitten und bestätigten Wandertracks. Überschneidungen und fehlende Messwerte erläutert „Datenbasis“. Die Monatskarte summiert bestätigte Netto-Bons bis heute mit Rabatten und ohne Pfandzahlungen und Pfandrückgaben. Im Einkaufsmodul führt der Einstieg vom Monatsbetrag zu Belegen und von einer Position zur Preishistorie. Auf dem Telefon erscheinen Übersicht und Detail hintereinander, am PC können Liste und Detail nebeneinander stehen. Monatsfilter und Auswahl bleiben beim Zurückgehen erhalten. Tastaturbedienung, sichtbarer Fokus, große Touch-Ziele und lesbare Tabellen gehören zur Abnahme. Gesundheitswerte und Depotbeträge erscheinen nur auf ausdrücklich aktivierten Startseitenkarten.

### Erstes Modul – Einkäufe bei Netto

Netto-Belegnachrichten enthalten einen PDF-Anhang nach dem Muster Netto_Kassenbon_*.pdf. Der Gmail-Adapter sucht gezielt nach Absender und Beleganhängen. Ein Dateiimport nutzt dieselbe Verarbeitung. So können ältere Exporte und spätere Händler unabhängig vom Postfach angebunden werden.

1. Erstimport und anschließender regelmäßiger Abruf legen passende Anhänge in einem privaten Belegspeicher ab. Nachrichten-ID, Anhangreferenz und Inhalts-Hash ermöglichen wiederholbare Importe. Bei neu erzeugten PDFs mit identischer Bonkennung wird ein möglicher Doppelbeleg geprüft.
2. Der Parser bewahrt Originaltext, Parser-Version und Herkunft je Position. Er trennt Waren, Mengen, Rabatte, Pfand und Rückgaben. Vor Freigabe müssen die Positionen den ausgewiesenen Bonbetrag centgenau erklären. Unklare Belege landen mit Grund in einer Prüfliste. Ein erneuter Parserlauf ersetzt eine Auswertung atomar und erhält bestätigte manuelle Zuordnungen.
3. Die Monatsübersicht summiert bestätigte Bonendbeträge nach lokalem Einkaufsdatum, einschließlich Pfand und Erstattungen. Sie nennt Belegzahl, Datenzeitraum und offene Prüffälle. Ein Monat ohne erfasste Belege bleibt als Datenlücke erkennbar.
4. Für den Preisverlauf erhalten Produkte eine dauerhafte Identität. Händlerbezeichnung und bestätigte Aliasse bleiben nachvollziehbar. Variante, Packungsinhalt, Einheit, Stückzahl und Artikelrabatt werden getrennt gespeichert. Unklare Treffer erfordern Bestätigung. Ohne belegte Packungsgröße ist nur ein Vergleich je vergleichbarer Packung möglich.
5. Die Produktansicht zeigt datierte Beobachtungen, Einkaufspreis je Packung und, soweit belegbar, je kg, Liter oder Stück. Sie weist Aktionspreise aus und verknüpft jeden Punkt mit dem Bon. Bei 500 g für 1,99 € und später 450 g für 1,99 € steigt der Kilopreis von 3,98 € auf rund 4,42 €, also um 11,1 %. Warenkorbrabatte bleiben separat, solange keine belastbare Artikelzuordnung vorliegt. Die Historie beschreibt persönlich beobachtete Preise an Einkaufstagen.

### Sicherheit und Betrieb

Zielmaßstab für die Web-App ist OWASP ASVS 5.0.0 Level 2. Die anwendbaren Anforderungen und ihre Nachweise werden je Release festgehalten. HTTPS mit auf den Endgeräten vertrauenswürdigem Zertifikat, die unten beschriebenen zwei Anmeldewege und getrennt verwahrte Wiederherstellungscodes sind für den lokalen Betrieb vorgesehen. Der Server prüft Rechte auch für Downloads, Exporte und Hintergrundaufträge. Sitzungen nutzen sichere HttpOnly-Cookies, Zustandsänderungen CSRF-Schutz. Öffentlich erreichbar sein muss für die Kernfunktionen kein Dienst.

Gmail erhält eine explizite, widerrufbare OAuth-Verbindung mit Lesezugriff. Der Suchfilter begrenzt die Verarbeitung, der Lese-Scope kann technisch das gesamte Postfach umfassen. Authorization Code mit PKCE, feste Redirect-URI und serverseitig verschlüsselte Tokens folgen RFC 9700. Belegimporte laufen mit Größen-, Laufzeit- und Speicherlimits. Der PDF-Prozess benötigt weder Netz noch Zugangsdaten. Protokolle enthalten technische IDs und Fehlerklassen. Belege, Tokens und persönliche Werte bleiben außerhalb von Git und Anwendungslogs.

Datenbank, private Dateien und benötigte Schlüssel müssen gemeinsam wiederherstellbar sein. Verschlüsselte Sicherungen liegen außerhalb der VM, Wiederherstellungsschlüssel werden getrennt verwahrt. Updates durchlaufen Migration und Rücksicherung auf einer Test-VM. Der Betriebsstatus zeigt letzten erfolgreichen Import, wartende oder fehlgeschlagene Aufträge und letztes erfolgreiches Backup.

### Erste abnehmbare Ausbaustufe

Zuerst mehrere echte Bonlayouts auf der Test-VM prüfen und daraus anonymisierte Testfälle für Mengen, Rabatte, Pfand und Rückgaben ableiten. Dann Dateiimport, Monatsübersicht und Produktverlauf als durchgängigen Ablauf bauen. Abnahmekriterien sind centgenaue Summen, identische Ergebnisse nach Doppelimport und nachvollziehbare Preisvergleiche einschließlich geänderter Packungsgröße. Danach Gmail-Erstimport und regelmäßigen Abruf ergänzen, Abbruch und Wiederanlauf prüfen sowie eine Sicherung in eine frische VM zurückspielen.

Als zweites, fachlich anderes Modul bietet sich der Import von Gesundheitsmesswerten an. Er soll eigene Zeitreihen, Einheiten und Datenquellen registrieren können, ohne das Einkaufsmodul anzupassen. Erst ein konkreter Bedarf rechtfertigt weitere gemeinsame Plattformfunktionen.

Referenzen: [OWASP ASVS](https://asvs.owasp.org/) und [OAuth Security BCP, RFC 9700](https://www.rfc-editor.org/rfc/rfc9700.html).

### Anmeldung und Notfallzugang

Für persönliche Konten und das separate Konto not-admin gelten standardmäßig zwei reguläre Anmeldewege. Der erste verwendet User-ID, Passwort (Argon2id) und zeitbasiertes Einmalpasswort (TOTP) aus einer Authenticator-App. Der zweite verwendet einen WebAuthn-Passkey mit verpflichtender Benutzerverifikation per PIN oder Biometrie. Persönliche Konten können unter Kontosicherheit einen synchronisierbaren Passkey etwa im Google Passwortmanager oder einen gerätegebundenen Passkey auf einem externen FIDO2-Sicherheitsschlüssel registrieren. Die anschließende Prüfung aktiviert den gewählten Passkey. Für den Not-Admin bleiben zwei getrennte externe Sicherheitsschlüssel erforderlich. Die App prüft Origin, RP-ID und einmalige Challenge. Ein dauerhafter interner DNS-Name mit gültigem HTTPS-Zertifikat wird vor der ersten Registrierung festgelegt. Fehlversuche werden begrenzt, akzeptierte TOTP-Zeitschritte gegen Wiederverwendung gesperrt und TOTP-Seeds verschlüsselt gespeichert.

**Anmeldung verwalten.** Unter Einstellungen → Administration → Anmeldung verwalten kann die Installationsverwaltung je persönlichem Konto die Anmeldung mit User-ID und Passwort allein erlauben. Die Voreinstellung verlangt einen zweiten Faktor. Änderungen erfordern eine höchstens fünf Minuten alte Bestätigung per Passkey, Sicherheitsschlüssel oder Passwort und App-Code. Die App protokolliert die Änderung und beendet bei der nächsten Anfrage Sitzungen, die mit der vorherigen Einstellung nur per Passwort begonnen wurden. Der Not-Admin ist ausgenommen. Die Verwaltung erhält dadurch keinen Zugriff auf persönliche Daten.

Bei freigeschalteten Konten bleibt das Feld für den App-Code leer. Ein eingegebener Code wird immer geprüft. Bei der Ersteinrichtung kann ein persönliches Konto ohne Verwaltungsrecht die Authenticator-App überspringen, wenn die Option aktiv ist. Die Wiederherstellungscodes bleiben erforderlich. Die erste Authenticator-App lässt sich später nach frischer Anmeldung unter Kontosicherheit koppeln. Vor dem Abschalten der Ausnahme bei einem aktiven Konto muss eine Authenticator-App gekoppelt sein.

**Ersteinrichtung.** Ein Administrator an der VM-Konsole startet den Bootstrap explizit für eine vorgegebene User-ID. Die Konsole gibt ein 20 Minuten gültiges Initialpasswort aus, das serverseitig als Hash gespeichert ist. Gib es bei der ersten HTTPS-Anmeldung als Passwort ein und lass den App-Code leer. Der erste erfolgreiche Versuch öffnet eine Sitzung, die auf die Einrichtung beschränkt ist. Setze dort dein eigenes Passwort, kopple und teste bei Bedarf die Authenticator-App und bestätige den Erhalt der Wiederherstellungscodes. Mit dieser Bestätigung wird das Konto atomar aktiviert. Beim persönlichen Konto kannst du einen Passkey oder Sicherheitsschlüssel während der Einrichtung oder später unter „Kontosicherheit“ hinzufügen. Ein abgebrochener Ablauf lässt sich an der Konsole neu starten. Für den Bootstrap eines bereits eingerichteten Kontos wird der Einmalcode unter „Konto einrichten“ eingegeben.

**Google Passwortmanager.** Wähle im persönlichen Konto unter „Kontosicherheit“ die Schaltfläche „Passkey registrieren“. Wähle im Browser den Google Passwortmanager, bestätige die Registrierung und verwende denselben Passkey bei „Passkey prüfen“. Danach findest du den Passkey bei der Anmeldung über „Mit Passkey oder Sicherheitsschlüssel anmelden“. [Passkey-Unterstützung auf Android und in Chrome](https://developers.google.com/identity/passkeys/supported-environments)

**Not-Admin.** Beim Aufbau der VM werden das persönliche Konto und not-admin getrennt eingerichtet. Der Not-Admin darf Kontozugänge wiederherstellen und Sitzungen sperren. Er erhält keine fachlichen Leserechte. Seine Faktoren sind unabhängig vom Alltagskonto. Für ihn werden zwei separat gelagerte Sicherheitsschlüssel sowie ein eigenständiges Passwort und ein eigener TOTP-Authenticator eingerichtet. Nutzung und Änderungen werden protokolliert. Ein Test beider Anmeldewege mit den echten Geräten gehört zur Inbetriebnahme.

**Verlust und Reset.**

- Wer das Passwort vergessen hat, kann sich frisch mit einem registrierten Passkey oder Sicherheitsschlüssel anmelden und ein neues Passwort setzen.
- Bei einem verlorenen Passkey oder Sicherheitsschlüssel melde dich mit Passwort und TOTP oder einem weiteren Passkey oder Sicherheitsschlüssel an. Sperre den verlorenen Zugang und registriere einen Ersatz.
- Bei Verlust der Authenticator-App melde dich frisch mit einem registrierten Passkey oder Sicherheitsschlüssel an. Kopple einen neuen TOTP-Seed und bestätige ihn per Code. Der Wechsel entwertet den alten Seed.
- Kein vollständiger Anmeldeweg verfügbar: Ein einmaliger Recovery-Code zusammen mit dem verbliebenen Passwort oder TOTP eröffnet eine kurzlebige, auf Neueinrichtung beschränkte Sitzung. Dafür pro Konto mehrere zufällige Codes mit jeweils mindestens 128 Bit Entropie einmal anzeigen, offline getrennt verwahren und nur gehasht speichern. Verbrauch und Sperrung erfolgen atomar. Nach vollständiger Wiederherstellung werden alte Faktoren, Codes und Sitzungen widerrufen und neue Codes ausgegeben.
- Alle Faktoren verloren: Der frisch authentisierte Not-Admin sperrt das betroffene Konto und startet nach persönlicher Identitätsprüfung einen einmaligen Einrichtungsablauf. Sind auch die Zugänge des Not-Admins verloren, kann ausschließlich ein privilegierter Betreiber an der VM-Konsole dessen Neueinrichtung starten. Dieser Eingriff wird protokolliert. Die VM-Administration ist damit die letzte Vertrauensinstanz.

Passwort- und Faktorwechsel entwerten bestehende Sitzungen. Ein Reset per E-Mail, Sicherheitsfragen oder Standardpasswort ist nicht vorgesehen. Vor Freigabe werden auf einer Test-VM auch abgelaufene Einrichtungscodes, parallele Einlöseversuche, verlorene Schlüssel und die Wiederherstellung des Not-Admins geprüft.

Referenz für Authentikator-Lebenszyklus und Wiederherstellung: [NIST SP 800-63B-4](https://pages.nist.gov/800-63-4/sp800-63b.html).

## Inbetriebnahme

Die [Betriebsanleitung](deploy/README.md) beschreibt VM-Konfiguration, Dienst und Ersteinrichtung.

## Implementierter Prototyp

Neue persönliche Konten starten mit Aufgaben und Erinnerungen. Unter **Einstellungen → Meine Module** kann jedes Konto weitere installierte Bereiche auswählen. Persönliche Daten bleiben privat. Reisezugriff, Tagebuch, Standortverlauf und Depots haben getrennte Freigaben. Siehe [Mehrbenutzerbetrieb](docs/mehrbenutzer.md).

Die App startet mit einer Modulübersicht. Modul- und Kartenauswahl bleiben pro Konto gespeichert. Ein Modul registriert sich in seiner Django-AppConfig über core.modules.Module mit eigener URL-Konfiguration. Der optionale dashboard_provider liefert Schnellaktionen und Karten. Der Kern kann auch ohne aktivierte Fachmodule betrieben werden.

Die Startseite zeigt den zuletzt verfügbaren deutschen Gasspeicherfüllstand und den Verlauf der letzten sieben Kalendertage bis zum Messstand sowie die verfügbaren Börsenstrompreise der nächsten 24 Stunden. Der ausführliche Verlauf bleibt unter Energie erreichbar. Eine Detailseite zeigt den Verlauf der Day-ahead-Börsenstrompreise. Ein separater Hintergrundprozess aktualisiert die Werte in der gemeinsamen Datenbank; die Startseite wartet nicht auf externe Dienste. Für Gas wird GIE AGSI mit einem eigenen kostenlosen API-Schlüssel bevorzugt; ohne Schlüssel oder bei einem Abruffehler dient der öffentliche CSV-Export der Bundesnetzagentur als Rückfall. Datum, Quelle und Hinweise auf ältere Daten machen den Datenstand sichtbar. Die Konfiguration ist in der [Betriebsanleitung](deploy/README.md) beschrieben.

Das Einkaufsmodul unterstützt private PDF-Dateien, den JSON-Import von hier gelesenen Gmail-Bons und einen getrennten Gmail-OAuth-Abruf. Die Produktpreisliste sortiert Artikel nach beobachteter Preisänderung und führt zu Verlauf und Belegen. Unbekannte Packungsinhalte sind bei Vergleichen je Verkaufseinheit ausdrücklich gekennzeichnet.

### Mobil als installierbare Web-App

Die App lässt sich auf dem Telefon als Web-App installieren und zeigt zuletzt besuchte Seiten geeigneter Module auch offline an. Im Browser bleibt sie ohne Installation voll nutzbar. Details und Hinweise für neue Module stehen in [docs/pwa.md](docs/pwa.md).

### Tests

In einer getrennten Linux-Test-VM die Produktionsabhängigkeiten und die PDF-Werkzeuge wie in der Betriebsanleitung installieren. Eine eigene PostgreSQL-Testrolle mit CREATEDB verwenden, da Django für die Tests eine temporäre Datenbank anlegt. Die lokalen Umgebungsvariablen wie für die Anwendung setzen. Für isolierte Tests sind zufällig generierte Schlüssel und ein Test-Origin geeignet.

    python manage.py migrate
    python manage.py makemigrations --check --dry-run
    python manage.py test

Die Suite enthält konkurrierende PostgreSQL-Anmeldeversuche, virtuelle signierte WebAuthn-Antworten, TOTP- und Recovery-Replay, Eigentümer- und Not-Admin-Grenzen, Preisberechnung, Gmail-Wiederanlauf, echten PDF-Textabruf in der Sandbox und wiederholten Chat-Import. Die Prüfung mit den eigenen Sicherheitsschlüsseln und die OAuth-Zustimmung für das dauerhafte Postfach sind Teil der Inbetriebnahme.

Für einen dedizierten internen Host setzt die Anwendung HSTS auf dessen Namen. Djangos Deployment-Check weist zusätzlich auf die optionalen Einstellungen für Subdomains und öffentliche HSTS-Preload-Listen hin. Die mitgelieferte Konfiguration setzt beides für die lokale Domain bewusst nicht.

## Aufgaben und Benachrichtigungen

[Private Aufgaben, Benachrichtigungen, Android-Erinnerungen und Agentenzugriff](docs/aufgaben.md). Der [Sprachdienst auf rg-ws](deploy/voice-service/README.md) wird eigenständig ausgeliefert.
