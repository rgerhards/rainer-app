# Sicherheitsprüfung: Apple Design Skill

Datum: 2026-12-12. Quelle: `dickwu/apple-design-skill`, Commit
`244c4464ceac61de5aedbf5e406fe4734bade999`.

## Entscheidung

**PASS** für die zehn regulären Markdown-Dateien unter
`plugin/skills/apple-design/`, einschließlich aller mitgelieferten Referenzen
und der eingebetteten HTML-/CSS-Beispiele. `LICENSE` und `NOTICE.md` werden als
Herkunfts- und Lizenznachweise mitgeführt. Keine materiellen Sicherheitsrisiken
im geprüften Teilumfang festgestellt.

Der Download wurde vom Benutzer ausdrücklich beauftragt. Die Prüfung erfolgte
anschließend aus dem vertrauenswürdigen Projekt gegen einen separaten
`--no-checkout`-Klon, ohne fremde Anweisungen zu aktivieren oder fremde Skripte
auszuführen. Erst nach dem Prüfentscheid wurde der Teilumfang vendort.

## Evidenz

Zeilen beziehen sich auf die oben genannte unveränderte Upstream-Version:

- `plugin/skills/apple-design/SKILL.md:54`: fehlende Apple-HIG-Seiten werden durch
  ausdrücklich als ungeprüft gekennzeichnete Paraphrasen behandelt. Kein Auftrag,
  fremde Betriebsanweisungen nachzuladen.
- `plugin/skills/apple-design/references/web-build.md:34–40`: lokale eigene
  Kontrastberechnung; externe Schriften, Symbole und Bilder nur auf Nutzerwunsch.
- `plugin/skills/apple-design/assets/exemplo.html.md:637–663`: Beispiel-JavaScript
  bedient ausschließlich lokale DOM-Ereignisse und ARIA-Attribute; keine
  Netzwerk- oder Speicherzugriffe.
- Im Teilumfang keine Shell-Aktivierung, Hooks, MCP-Konfiguration, Zugangsdaten-
  Zugriffe, Uploads, Installer oder automatischen Updates gefunden.
- `LICENSE:3–13`: MIT-Copyright- und Lizenzhinweis werden erhalten.
- `NOTICE.md:28–34`: vollständig reproduzierte Apple-Texte fallen nicht unter
  die MIT-Lizenz und sind im kompakten Plugin nicht enthalten. Sie wurden nicht
  übernommen.

## Ausgeschlossener Umfang

Das gesamte Upstream-Repository wurde mit 168 regulären Dateien und zwei
`SKILL.md`-Einstiegspunkten inventarisiert. Keine Git-Symlinks, Submodule oder
undurchsichtigen Binärdateien festgestellt. Root-Anweisungen, Manifeste,
Lizenzhinweise, Workflow und ausgewählte Helfer wurden zusätzlich untersucht.
Die 123 kopierten HIG-Seiten, sämtliche Skripte/Tests und Evaluationsfälle wurden
nicht vollständig geprüft. Für eine Installation des gesamten Repositories
lautet der Entscheid daher **INCOMPLETE**, nicht PASS.

Insbesondere nicht übernommen oder ausgeführt:

- `AGENTS.md:114–117`: Netzwerk-Aktualisierung und ungepinnter `npx skills`-Aufruf.
- `scripts/pull-hig.mjs:131–148,744–772`: Abruf veränderlicher Apple-JSON-Daten,
  Umschreiben und gegebenenfalls Löschen vorhandener Referenzen.
- `scripts/sync-plugin.mjs:226–237`: rekursiver Ersatz des Plugin-Verzeichnisses.
- `evals/run_evals.py:75–92,103–115,124–145,339–354`: Übertragung von Skill-Inhalten
  und Evaluationsprompts an Anthropic mit einem API-Schlüssel aus der Umgebung.
  Das ist dokumentierte Evaluationsfunktionalität, kein Nachweis bösartiger
  Datenabflüsse; sie wird hier nicht benötigt.

Die beiden Plugin-Manifeste enthalten Metadaten, Skill-Verzeichnis und Icon;
das SVG enthält Zeichenprimitive. Auch diese Dateien wurden nicht installiert.

## Grenzen und Host-Annahmen

Der Entscheid betrifft die Sicherheit der gelesenen Anweisungen und Beispiele,
nicht die sachliche Aktualität der Apple-Richtlinien oder Framework-APIs.
Die Referenzen sind Designhilfen, keine verbindliche Quelle für aktuelle
Plattformanforderungen. Projektregeln und Nutzeranweisungen haben Vorrang.
Die lokale Einbindung besitzt keine eigenen Tools oder Berechtigungen.
Künftige Versionen benötigen eine neue Prüfung.
