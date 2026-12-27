# Persönliche Konten, gemeinsame Reisen und Freigaben

Die Anwendung trennt persönliche Module, Eigentum und Zugriff. Das Einrichten eines Kontos gibt keine fremden Daten frei. Die Reiseplanung ist ein späteres Vorhaben.

## Bedienung

- Unter **Einstellungen → Meine Module** die eigene Auswahl speichern. Die Startseitenanpassung steuert weiterhin die Anordnung. **Einstellungen → Freigaben** zeigt ausgehende Rechte und erlaubt ihren Widerruf auch bei abgeschaltetem Modul.
- In einer eigenen Reise die gemeinsame Ansicht öffnen. Für jedes Konto den genauen Benutzernamen und die Rolle angeben. Gemeinsame Texte sind auch für später Eingeladene sichtbar. Persönliche Einträge werden beim Bearbeiten ohne erneute Auswahl privat. Unter **Meine Tagebucheinträge** bleiben eigene Beiträge auch nach einem Entzug erhalten.
- Zum Freigeben eigener Standortdaten die Zeitachse aktivieren, Zeitraum und Zeitzone bestätigen, Tage und aufgezeichnete Abschnitte in der Vorschau prüfen und Empfänger auswählen. Bestätigt werden vorhandene Punkte. Nachträglich importierte oder geänderte Punkte benötigen eine neue Bestätigung. Maximal 25 000 Punkte und 1 000 Abschnitte pro Vorschau. Die optionale Straßenkarte lädt erst nach dem Einschalten Kacheln von OpenStreetMap.
- In **Geldanlagen** das Depot oder den Vertrag öffnen und unter **Freigaben** Lesezugriff erteilen. Der Vermerk **Gemeinsames Eigentum** und das Inhaberfeld vergeben keine Rechte. Freigaben umfassen auch zukünftige Positionen des Depots. Einzelne Buchungen können nicht gesondert freigegeben werden.
- Die Android-App ab 0.7.12 berücksichtigt die ausgewählten Module. Zum gemeinsamen Bearbeiten und Verwalten der Freigaben öffnet sie die Web-App. Gemeinsame Inhalte sind nur online verfügbar. Ältere Clients vor der Nutzung mit weiteren Konten aktualisieren.

## Umstellung

Die Migration initialisiert die bestehenden Konten mit den Anmeldenamen `rainer` und `ulrike` einmalig. Beim späteren Einrichten von `ulrike` gilt dasselbe Startprofil. Die Berechtigung für installationsweite Einstellungen erhält das bestehende Konto `rainer`. Andere bestehende und neue persönliche Konten beginnen mit Aufgaben. Die Zuordnung setzt die genannten Anmeldenamen voraus.

Vorhandene Reisekommentare erhalten den bisherigen Eigentümer als Autor. Frühere Reisenotizen werden einmal als private Anmerkung übernommen. Das Originalfeld bleibt für die alte Anwendung erhalten. Die Tabellenänderung und die Übernahme der bestehenden Texte laufen in getrennten Migrationen. Bei einem Rückwechsel kennt die alte Anwendung neue Verknüpfungen nicht. Reisen mit Freigaben oder Gastbeiträgen erst wieder mit der neuen Version löschen. Die alte Anwendung unterstützt weder die Modulauswahl noch die neuen Freigaberegeln.

## Entscheidung für den ersten Einsatz

Beliebig viele gleichberechtigte persönliche Konten mit getrennten Daten. Konten können nach und nach hinzukommen. Das Startprofil wird einmalig bei der Einrichtung zugewiesen.

| Konto | Zu Beginn aktiv |
| --- | --- |
| Rainer | Alle derzeit installierten Fachmodule und das bisherige Layout |
| Ulrike | Heute, Aufgaben einschließlich Erinnerungen, Hinweise und **Reisen** |
| Jan und weitere neue Konten | Heute, Aufgaben einschließlich Erinnerungen und Hinweise, sofern bei der Einrichtung nichts anderes gewählt wird |

Einstellungen, Kontosicherheit, Abmelden und die Geräteverwaltung bleiben erreichbar. Alle weiteren Module lassen sich nur unter **Einstellungen → Meine Module** einzeln einschalten. Ulrike startet mit einem eigenen, leeren Reisemodul. Auch bei einer späteren Aufnahme in die Familie wird keine bestehende Reise automatisch sichtbar.

Für jedes Konto sind zwei Fragen getrennt zu beantworten.

1. **Welche Funktionen möchte ich benutzen?** Die Auswahl wirkt nur auf dieses Konto. Ein eingeschaltetes Modul zeigt zunächst ausschließlich eigene Daten und bereits ausdrücklich für mich freigegebene Inhalte.
2. **Wer darf diesen Eintrag sehen?** Neue, importierte und bestehende persönliche Inhalte bleiben privat, soweit keine ausdrückliche Freigabe vorliegt. Eine Freigabe gilt für einen benannten Empfänger und genau den angezeigten Umfang. Es gibt keine automatische Gegenfreigabe, auch nicht bei derselben Adresse, Bank oder Reise.

## Ausgangslage vor der Umstellung bei `e8bc3e0a7b3d`

| Bereich | Befund im geprüften Stand |
| --- | --- |
| Persönliche Daten | Aufgaben und Hinweise, Wasser, Einkäufe, Essen, Gesundheit, Reisen, Tracks und Zeitachse haben Kontobezüge, teils über übergeordnete Objekte. Tests prüfen unter anderem Tagesvorschau, Wasserfotos, Belege, Gesundheitsdaten, Reisezuordnungen und Downloads. Das ist keine vollständige Abnahme aller Kombinationen. |
| Reisen und Tagebuch | [Vacation](../vacations/models.py) gehört über die Quelle einem Konto. Es gibt noch keine Reiseberechtigungen je Person. `Vacation.notes` enthält eigene Notizen. `VacationComment` hat Text und optional ein Datum, aber kein Autorenfeld. [Reiseübersicht](../vacations/detail_views.py), [Tagesplan](../vacations/trip_days.py) und [Android-Abgleich](../lunch/companion.py) verarbeiten bisher die Kommentare der ganzen eigenen Reise. |
| Standortverlauf einer Reise | Die [Reisekarte](../vacations/places.py) nutzt die Zeitachse des eigenen Kontos im Reisezeitraum und unterscheidet Aufenthalt und An- bzw. Abreise. Die [Ansicht für An- und Abreise](../vacations/detail_views.py) lädt auch Flugverläufe. Eine getrennte Freigabe je Person, Reise und Tag gibt es bisher nicht. |
| Geldanlagen | [DepotShare](../investments/models.py) und [getrennte Abfragen](../investments/access.py) ermöglichen eine widerrufbare Lesefreigabe je Depot oder Vertrag. Die [bestehenden Regeln](../investments/README.md#depotfreigaben) lassen Notizen, Quellen und Referenzen privat. Inhabernamen sind Freitext. Empfangene Depots zählen nicht zur eigenen Summe. |
| Module | [Navigation](../core/modules.py), [Dashboard](../core/dashboard.py) und [Stammdaten](../core/master_data.py) verwenden den installierten Modulkatalog. Anheften und Ausblenden ändern die Startseite. Ein neues Konto erhält standardmäßig alle elf Bereiche einschließlich Energie und Inflation. |
| Einstellungen | [AppConfiguration](../core/models.py) enthält die installationsweiten Karteneinstellungen. [Die bisherige Einstellungsseite](../core/app_settings.py) bearbeitet diesen gemeinsamen Stand. Persönliche Modulauswahl und Verwaltung der Installation müssen getrennt werden. |
| Android und Web-App | [Mobilkopplung](../lunch/urls.py) und [Aufgabenabgleich](../tasks/mobile.py) nutzen die Geräteverwaltung des Mittagessen-Moduls. Die Android-Startseite bietet feste Aktionen. Das [öffentliche PWA-Manifest](../core/pwa.py) enthält alle Modulverknüpfungen. Offline gespeicherte Seiten können [bis zu 14 Tage](pwa.md) verfügbar bleiben. |

### Prüfnachweis der Ausgangslage

Web-App und Hintergrunddienst auf grfcloud meldeten das Image `e8bc3e0a7b3d`. Die installierten Fachmodule entsprachen dem lokalen Testaufbau. Es wurden nur Versions- und Modulinformationen auf dem Server gelesen.

Die lokale WSL-Testbench lief mit PostgreSQL und 812 erfolgreichen Django-Tests ohne Auslassungen. Zwei zusätzliche, temporäre Django-Tests mit zwei synthetischen Konten ergaben Folgendes.

- Beide Konten sahen in Tagesvorschau, Posteingang und Depotübersicht jeweils ihre eigenen Testeinträge. Die Depotfreigabe wurde in beiden Richtungen einzeln erteilt, gelesen und widerrufen. Es entstand keine Gegenfreigabe.
- Beide Konten starteten mit elf angehefteten Modulen. Nach dem Wechsel des zweiten Kontos auf „Kompakt“ mit ausschließlich Aufgaben blieb sein Modulmenü vollständig, einschließlich Wasser, Energie und Geldanlagen. Die Startseite des ersten Kontos blieb unverändert.

Das sind Befunde zum damaligen Verhalten. Der Test der Modulauswahl bestätigt die Abweichung vom Ziel. Browser, Offline-Wechsel und Android wurden in dieser Bestandsaufnahme nicht praktisch getestet.

## Fachliche Regeln und Ausbaustufen

### 1. Persönliche Module und schlanker Einstieg

- Eigene, versionierte Modulauswahl je Konto mit stabilen Modulkennungen speichern. Die vorhandenen Startseitenpräferenzen bleiben erhalten. Nur das ausdrücklich zugeordnete Bestandskonto einmalig mit dem gesamten aktuellen Katalog initialisieren. Keine Sonderrolle über den Benutzernamen, keine zusätzlichen Leserechte. Ohne Profil gilt die kleine Auswahl. Neue Module bleiben bis zur persönlichen Auswahl aus. Der Not-Admin behält seinen separaten Zweck.
- Installierte Module und pro Konto aktive Module getrennt ermitteln. Die persönliche Auswahl für Navigation, Schnellaktionen, Tages- und Wochenansicht, Stammdaten, Suche, Einstellungen, Importe, Exporte und direkte Aufrufe verwenden. Ein ausgeschaltetes Modul liefert keine fachlichen Inhalte und verarbeitet keine neuen persönlichen Aufträge. Energie mit Strom und Gas sowie Inflation sind mit abzudecken, obwohl sie [direkt zur Installation gehören](../core/settings.py).
- Bei ausgeschalteten Modulen weder leere Karten noch Aufforderungen zum Einschalten einblenden. Die Startseitenanpassung bietet nur aktive Module an. Sensible Startseitenwerte bleiben eine gesonderte Auswahl. Kartenanbieter und globale Betriebsoptionen einer ausdrücklich vergebenen Verwaltungsberechtigung zuordnen. Diese berechtigt nicht zum Lesen persönlicher Daten.
- Modulübergreifende Verknüpfungen einzeln behandeln. Beispielsweise darf ein Einkauf ohne aktive Reisen nutzbar bleiben. Eine Verknüpfung aktiviert kein weiteres Modul. Technisch notwendige Tabellen können installiert bleiben.
- Ausschalten bewahrt Daten und vorhandene Freigaben. Vor dem Ausschalten bestehende ausgehende Freigaben anzeigen und Widerruf anbieten. Die Verwaltung eigener Freigaben bleibt über Einstellungen erreichbar. Empfangene Inhalte ruhen bei ausgeschaltetem Modul. Eine Freigabe schaltet nie von selbst ein Modul ein.

### 2. Mobilgeräte und Offline-Betrieb für mehrere Konten

- Geräteverwaltung unabhängig von der Mittagessen-Oberfläche anbieten. Kopplung, Aufgabenabgleich und Erinnerungen müssen allein funktionieren. Die API liefert dem Gerät die gültige Modulauswahl. Android zeigt nur passende Aktionen, startet keine fremden Modulabläufe und fragt im Minimalprofil weder Standort noch Kamera für andere Module an.
- Dieselbe Auswahl bei Geräteaufrufen, Agentenzugängen und persönlichen Hintergrundaufträgen anwenden. Allgemeine Strompreis- und Inflationsaktualisierungen bleiben unabhängig davon möglich. Ältere Clients dürfen keine abgeschalteten Module weiter synchronisieren. Bei Bedarf vor der Kopplung eine kompatible Version verlangen.
- PWA-Verknüpfungen auf neutrale Ziele beschränken. Offline-Daten, lokale Alarme und Warteschlangen einem Konto zuordnen. Bei Abmeldung oder Kontowechsel keine Inhalte des vorherigen Kontos anzeigen oder übertragen. Beim nächsten Abgleich deaktivierte Daten aus der Anzeige entfernen, ungesendete Änderungen getrennt halten und Konflikte vor erneutem Senden klären.
- Geteilte Inhalte zunächst nur online anzeigen, einschließlich aller Vorschauen. Ein Widerruf wirkt beim nächsten Serverzugriff. Bereits auf getrennten Geräten gespeicherte Daten lassen sich ohne Verbindung nicht sofort zurückholen.

### 3. Gemeinsame Daten eindeutig kennzeichnen

- Für teilbare Einträge in Liste und Detail **Privat**, **Geteilt mit …** oder **Von … geteilt** mit dem jeweiligen Recht anzeigen. Status aus den tatsächlichen Freigaben ableiten. Unter **Einstellungen → Freigaben** ausgehende Freigaben mit Empfänger, Umfang und Widerruf bündeln. Eingehende Daten nur für aktive Module anzeigen.
- **Geldanlagen.** Die bestehende Freigabe pro Depot oder Vertrag übernehmen. Vor dem Teilen ausdrücklich anzeigen, dass auch künftige Anlagen und Buchungen im selben Depot in der Leseansicht erscheinen. Andere Depots derselben Bank bleiben privat. Für gemischte Depots vorerst keine pauschale Freigabe empfehlen. Einzelne Anlagen oder Buchungen erst nach Festlegung der sichtbaren Summen und Verläufe separat teilbar machen.
- **Gemeinsames Eigentum separat führen.** Beteiligte lassen sich im Inhaberfeld angeben. Anteilsquoten sind eine mögliche Erweiterung. Eine Lesefreigabe ist kein Eigentumsanteil. Ein Eigentumsvermerk allein erteilt keine Leserechte. In einer späteren gemeinsamen Auswertung jedes Depot nur einmal zählen. Bestehende persönliche Summen bis zu dieser Entscheidung beibehalten.
- **Weitere Datenarten nach dem ersten Einsatz.** Einzelne Aufgaben mit getrennten persönlichen Erinnerungszeiten, danach z. B. Belege, Rezepte oder Wasserzähler. Je Typ festlegen, ob Anhänge, neue Untereinträge und abgeleitete Summen dazugehören. Ohne eigene Regel bleibt der Datentyp privat.

### 4. Reisen von Anfang an mit mehreren Personen nutzen

Eine gemeinsame Reise existiert einmal. Für dieselbe Reise kann Rainer Ulrike **Lesen und Bearbeiten** und Jan **Nur lesen** geben. Eine vierte Person sieht die Reise erst nach eigener Freigabe. Bei der nächsten Reise können die Rollen anders verteilt sein. Auch Ulrike oder Jan können eigene Reisen anlegen und freigeben.

| Recht für diese Reise | Gemeinsame Reisedaten ansehen | Gemeinsame Reisedaten ändern | Reise löschen und Reisezugriff verwalten | Persönliche Texte anderer sehen |
| --- | --- | --- | --- | --- |
| Eigentümer | Ja | Ja | Ja | Nur bei eigener Textfreigabe durch den Autor |
| Lesen und Bearbeiten | Ja | Ja | Nein | Nur bei eigener Textfreigabe durch den Autor |
| Nur lesen | Ja | Nein | Nein | Nur bei eigener Textfreigabe durch den Autor |
| Keine Freigabe | Nein | Nein | Nein | Nein |

**Umfang** Gemeinsam sind Reiseziel oder Titel, Reisedaten, bewusst eingetragene gemeinsame Stationen sowie die ausdrücklich als gemeinsam bezeichneten Kommentare und Beschriftungen. Beim Teilen ist der Umfang vorab sichtbar. Originalquellen, Importtexte, Fotos einschließlich Titelbild, Unterkunftsnotizen, Rechnungen, Belege, Gesundheitsdaten, GPS-Tracks und persönliche Zeitachsen bleiben außen vor. Keine automatische Übernahme verknüpfter Daten, auch wenn sich Reisezeiten überschneiden.

#### Datenmodell

| Baustein | Funktion und Regeln |
| --- | --- |
| `Vacation` | Eigentümer bleibt über `source.owner` zugeordnet. Eine Versionsnummer schützt gemeinsame Änderungen vor gegenseitigem Überschreiben. |
| `VacationShare(vacation, recipient, role)` | Höchstens eine aktive Freigabe je Reise und Konto. Rollen `read` und `write`, jeweils einzeln änderbar und widerrufbar. Ohne Freigabe privat. Keine Selbstfreigabe. |
| `VacationParticipant(vacation, person)` | Bei Bedarf Mitreisende unabhängig von Berechtigungen erfassen. Die Teilnahme allein erlaubt keinen Zugriff. Auch wer nur bei der Planung hilft, muss nicht als Mitreisender gezählt werden. |
| `VacationComment` mit `author`, `kind`, `day`, `text`, `version` | Eigene Einträge für Kommentare, Anmerkungen und Tagebuch. Der Autor behält die Kontrolle über seinen Text, auch wenn jemand anderes die Reise angelegt hat. |
| `VacationCommentShare(comment, recipient)` | Eindeutige Lesefreigabe für genau einen Eintrag und eine ausgewählte Person. Mehrere Empfänger möglich. Keine Weitergabe oder Bearbeitung fremder Texte. |
| `VacationSharedText(vacation, kind, target, text, version, created_by, updated_by)` | Gemeinsamer Reisekommentar, Beschriftung oder gemeinsamer Tagebucheintrag. Ziel ist die Reise selbst, ein Reisetag oder eine gemeinsame Station derselben Reise. Änderungen als Versionen mit Person und Zeitpunkt erhalten. |
| `VacationLocationShare(vacation, owner, recipient, starts_at, ends_at, time_zone, version)` | Je Reise, Standortinhaber und Empfänger eine aktive, widerrufbare Lesefreigabe mit bestätigten Reisegrenzen. Ohne aktive Freigabe bleibt der Verlauf privat. |
| `VacationLocationDay(share, day)` | Ein Datensatz je ausdrücklich eingeschlossenem Kalendertag. „Ganze Reise“ legt alle bestätigten Tage auf einmal an. Eine leere Auswahl beendet die Freigabe. |

**Persönliches Tagebuch.** Auch mit Leserecht kann jede Person eigene private Einträge führen, ohne die gemeinsame Reise zu verändern. Nur der Autor kann einen Eintrag bearbeiten, löschen oder gezielt lesbar machen. Beim Anlegen ist niemand ausgewählt. Wer einen Eintrag mit Ulrike teilt, gibt damit weder Jan diesen Eintrag noch Ulrike die folgenden Einträge frei. Auch der Reiseeigentümer erhält keinen automatischen Einblick. Änderungen an einem bereits geteilten Text erfordern eine sichtbare Bestätigung der Empfänger, andernfalls wird die neue Fassung privat.

**Bestandsdaten.** Bestehende Kommentare dem bisherigen Reisekonto als Autor zuordnen. Eigene Notizen aus `Vacation.notes` einmalig und ohne Duplikate als private Anmerkungen übernehmen. Alte Notizfelder aus gemeinsamen Formularen entfernen. Originaltexte bleiben ausschließlich beim bisherigen Konto. Bei der Umstellung entstehen keine Freigaben.

**Widerruf persönlicher Beiträge.** Ein persönlicher Beitrag ist für andere nur bei aktivem Reisezugriff von Autor und Empfänger sowie ausdrücklicher Einzelfreigabe sichtbar. Beim Entzug des Reisezugriffs alle betreffenden ein- und ausgehenden persönlichen Freigaben für diese Reise beenden. Eine spätere Einladung stellt sie nicht wieder her. Persönliche Texte bleiben dem Autor in seinem privaten Bereich erhalten, auch wenn die Reise gelöscht wird. Dafür den heutigen Löschpfad über `CASCADE` vor der Umstellung ändern.

**Web und Android.** In Reiseübersicht, Tagesplan, Suche, Vorschauen, Zählern, Exporten und Mobilantworten ausschließlich sichtbare Einträge verwenden. Private Texte anderer dürfen auch nicht durch einen Ausschnitt oder eine Anzahl erkennbar sein. Gemeinsame Reiseformulare dürfen nur die vereinbarten Felder ändern. Android übernimmt dieselben Regeln. Offline erstellte private Notizen bleiben dem schreibenden Konto zugeordnet, auch wenn vor dem Abgleich die Reiseberechtigung entfällt.

#### Gemeinsames Reisetagebuch und gemeinsame Texte

Im **Reisetagebuch** gibt es die Ansichten **Meine Einträge** und **Gemeinsam**. „Gemeinsam“ ist auf die Reisegruppe begrenzt. Es gibt keinen öffentlichen Link. Ein privater Eintrag wird nur auf ausdrücklichen Wunsch seines Autors sichtbar.

| Inhalt | Wer sieht ihn? | Wer darf ihn bearbeiten? |
| --- | --- | --- |
| Persönlicher Kommentar, Anmerkung oder Tagebucheintrag | Anfangs nur der Autor | Nur der Autor |
| Persönlicher Beitrag mit ausdrücklicher Freigabe | Autor und ausgewählte Personen mit Reisezugriff | Nur der Autor |
| Gemeinsam verfasster Tagebucheintrag | Alle mit aktuellem Reisezugriff | Eigentümer und alle mit Schreibrecht |
| Gemeinsamer Kommentar zur gesamten Reise und gemeinsame Beschriftungen | Alle mit aktuellem Reisezugriff | Eigentümer und alle mit Schreibrecht |

- In **Gemeinsam** erscheinen die jeweils sichtbaren Beiträge mehrerer Autoren nach Reisetag geordnet und mit Namen gekennzeichnet. **Mit allen aktuellen Reisemitgliedern teilen** zeigt vor dem Bestätigen die Empfängerliste. Für persönliche Beiträge gilt diese konkrete Auswahl. Später Eingeladene erhalten keine alten persönlichen Beiträge.
- Wer zusammen an demselben Text schreiben will, wählt ausdrücklich **Gemeinsamen Eintrag anlegen**. Auf der Reiseübersicht stehen außerdem ein **Gemeinsamer Reisekommentar** und bearbeitbare Beschriftungen, etwa für einen Reisetag oder Treffpunkt. Diese Felder tragen den Hinweis „Für alle mit Reisezugriff sichtbar, auch für später Eingeladene“. Persönliche Texte werden nie automatisch in gemeinsame Felder kopiert.
- Beispiel für die Zusammenarbeit an einer Reise ohne Standortaufzeichnung oder festes Datum. Rainer schreibt „Anreise mit der Bahn“ in den gemeinsamen Reisekommentar. Ulrike ergänzt die Umsteigezeit. Jan beschriftet mit Schreibrecht den Treffpunkt. Mit Leserecht sieht er die Änderungen und kann einen eigenen privaten Vermerk führen.
- Änderungen speichern Autor, Zeitpunkt und vorherige Fassung. Bei konkurrierenden Änderungen am selben Feld beide Fassungen zum Abgleich anbieten. Verschiedene Felder unabhängig speichern. Vor dem Speichern das aktuelle Schreibrecht prüfen.
- Das spätere Modul **Reiseplanung** kann Reise, Rollen, gemeinsame Texte und Änderungshistorie wiederverwenden. Eine geplante Station und ein tatsächlich gemessener Standort bleiben getrennt. Das Planungsmodul selbst gehört nicht zu diesem Umsetzungsschritt.

#### Meinen Standortverlauf für eine Reise freigeben

**Ausgangszustand ist privat.** Auch der Reiseeigentümer und Personen mit Schreibrecht sehen keine fremden Standortverläufe. Jede Person kann ausschließlich ihren eigenen Verlauf freigeben. Eine Freigabe in Gegenrichtung muss die andere Person selbst erteilen.

1. In der Reise **Meinen Standortverlauf teilen** wählen und eine oder mehrere Personen mit Reisezugriff auswählen. Niemand ist vorausgewählt.
2. **Ganze Reise** ist im geöffneten Freigabedialog voreingestellt. Der Dialog zeigt Reisebeginn, Reiseende, Zeitzone und eine Kartenvorschau der tatsächlich enthaltenen Abschnitte. Ohne Bestätigung bleibt alles privat.
3. Unter **Einzelne Tage** jeden Tag vor oder nach der Freigabe ein- oder ausschalten. Für verschiedene Empfänger sind verschiedene Auswahlen möglich. Eine bestehende Auswahl öffnet sich immer mit den gespeicherten Tagen.
4. **Freigeben** bestätigt die Auswahl. Die Übersicht zeigt etwa „Ulrike · 6 von 7 Tagen“ und „Jan · nur 14. Mai“. Einzelne Tage, einzelne Empfänger oder die gesamte Freigabe lassen sich jederzeit zurücknehmen.

**Nur der Reiseausschnitt.** Ausschließlich dieser Reise zugeordnete Abschnitte des freigebenden Kontos innerhalb der bestätigten Zeitgrenzen und ausgewählten Tage anzeigen. Ein gleicher Kalendertag allein genügt nicht. Bei unklarer Zuordnung die betreffenden Abschnitte auslassen, bis die Person sie bestätigt. Auf An- und Abreisetagen Beginn und Ende mit Uhrzeit eingrenzen, damit Wege vor Abfahrt oder nach Rückkehr privat bleiben. Bei fehlenden Reisegrenzen erst den Zeitraum bestätigen lassen. Die Reisezeitzone bestimmt die Tagesgrenzen, einschließlich Zeitumstellungen.

**Darstellung und Widerruf.** Die Reisekarte zeigt je Person nur die freigegebenen Abschnitte. Ulrike kann sie im Modul Reisen ansehen, auch wenn ihre eigene Zeitachse ausgeschaltet ist. Kein Zugang zur persönlichen Zeitachse, zu Rohdaten, Live-Standort oder separaten Track- und Flugarchiven. Wege an Tages- und Reisegrenzen teilen. Über private Abschnitte keine Verbindungslinie zeichnen. Orte, Vorschauen, Entfernungen und Kartenausschnitt nur aus den sichtbaren Abschnitten bilden. Das gilt auch für An- und Abreise sowie Android. Geteilte Verläufe zunächst ausschließlich online anzeigen.

**Änderung der Reise.** Eine Verlängerung oder Verschiebung erweitert bestehende Freigaben nie automatisch. Bei Verkürzung sofort auf den verbleibenden Reisezeitraum begrenzen. Ausgeschlossene Tage bleiben ausgeschlossen. Bei Entzug des Reisezugriffs einer beteiligten Person oder Löschen der Reise die betroffenen Standortfreigaben beenden. Eine erneute Einladung aktiviert keine alten Standortfreigaben.

## Abnahme vor dem ersten Einsatz

| Szenario | Erwartung |
| --- | --- |
| Umstellung und Neuanlage | Rainer behält alle Module und sein Layout. Ulrike sieht Heute, Aufgaben, Hinweise und Reisen. Jan und ein viertes Konto starten mit dem Minimalprofil. Niemand erhält automatisch fremde Reisen. |
| Reise mit vier Konten | Ulrike bearbeitet die von Rainer freigegebene Reise. Jan aktiviert Reisen und darf dieselbe Reise nur lesen. Das vierte Konto hat Reisen aktiv und sieht sie nicht. Rollen vertauschen, Schreibrecht auf Lesen reduzieren und gleichzeitige Änderungen prüfen. |
| Tagebuch und Anmerkungen | Ulrike teilt genau einen Eintrag nur mit Jan. Rainer sieht als Reiseeigentümer weder den Text noch eine Vorschau oder einen Zähler. Ein weiterer Eintrag bleibt privat. Jan kann seine eigenen privaten Notizen führen. Alttexte bleiben privat. |
| Gemeinsames Tagebuch | Zwei Personen teilen je einen Beitrag mit der aktuellen Gruppe. Beide erscheinen mit Autor. Nur der jeweilige Autor darf den persönlichen Beitrag ändern. Ein später eingeladenes Konto sieht nur die ausdrücklich gemeinschaftlich verfassten Inhalte. |
| Gemeinsame Bearbeitung | Drei Schreibberechtigte ändern Reisekommentar, Beschriftung und gemeinsamen Tagebucheintrag. Eine vierte Person darf nur lesen. Bei gleichzeitigen Änderungen am selben Feld geht kein Entwurf verloren. Auch ohne Reisedatum und Zeitachse möglich. |
| Standortfreigabe | Eine geteilte Reise zeigt zunächst keine fremden Verläufe. Ulrike gibt Rainer die ganze Reise außer Dienstag und Jan nur Mittwoch frei. Beide sehen ausschließlich die jeweiligen Abschnitte. Ulrike erhält keinen Verlauf zurück. Ein viertes Konto mit Reisezugriff sieht keinen Verlauf. |
| Grenzen des Standortverlaufs | Wege vor Abfahrt, nach Rückkehr, an ausgeschlossenen Tagen und während einer anderen Reise bleiben privat. Einen Verlauf über Mitternacht und eine Zeitumstellung prüfen. Keine Linie über verdeckte Tage. Reise verlängern, einen Tag entziehen und neu einladen. Es erscheinen keine zusätzlichen Standortdaten. |
| Widerruf und erneute Einladung | Textfreigabe und Reisezugriff getrennt widerrufen. Nur die betroffenen Rechte entfallen. Keine alten Textfreigaben nach erneuter Einladung. Auch nach Löschen der Reise bleiben persönliche Texte für ihre Autoren erhalten. |
| Beide Richtungen | Zwei Testkonten mit gleichnamigen Einträgen und verschiedenen Werten sehen jeweils nur eigene Inhalte, einschließlich Summen, Vorschauen, Suchergebnissen, Dateien, Hinweisen und Exporten. |
| Aktivieren und ausschalten | Ulrike aktiviert zusätzlich Wasser, sieht anfangs keine fremden Zähler und erfasst einen eigenen. Nach Ausschalten verschwinden alle Wasserfunktionen. Nach erneutem Einschalten ist der eigene Zähler wieder da. Andere Konten bleiben unverändert. |
| Explizite Freigabe | Ein Depot ist bei ausgeschalteten Geldanlagen unsichtbar. Nach Aktivierung ist nur das freigegebene Depot zusätzlich lesbar. Keine Gegenfreigabe, keine Bearbeitung, keine Veränderung der persönlichen Summe. Nach Widerruf verschwindet es. Mit vertauschten Rollen und unbeteiligtem drittem Konto wiederholen. |
| Telefon und Offline-Wechsel | Erinnerungen funktionieren ohne Mittagessen, Wasser und Standort. Wechsel des Kontos im gleichen Browser und erneute Kopplung in Android übernehmen keine alten Inhalte, Alarme oder ausstehenden Änderungen. Änderungen während einer Offline-Phase, Widerruf und konkurrierende Bearbeitung beim Wiederverbinden prüfen. |

Vor produktiver Nutzung die vollständige Projekt-Testbench, die betroffenen Abläufe im VM-Browser und die Android-Abläufe auf einem frischen, isolierten Emulator prüfen. Für einen reinen Webstart bleibt die Kopplung des neuen Kontos bis zur Android-Abnahme aus. Weitere Freigabetypen können später folgen.
