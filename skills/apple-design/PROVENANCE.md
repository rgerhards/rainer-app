# Herkunft und lokale Verwendung

- Quelle: https://github.com/dickwu/apple-design-skill
- Geprüfter Commit: `244c4464ceac61de5aedbf5e406fe4734bade999`
- Quellverzeichnis: `plugin/skills/apple-design/`
- Übernommen am: 2026-12-12
- Umfang: alle zehn Markdown-Dateien dieses Plugin-Skills, zusätzlich `LICENSE`
  und `NOTICE.md` aus dem Repository-Stamm. Inhalt unverändert, als UTF-8 mit
  LF-Zeilenenden und abschließendem Zeilenumbruch gespeichert.
- Sicherheitsentscheidung: **PASS für diesen Teilumfang**, siehe
  [Prüfbericht](../../docs/apple-design-security-review.md).

Der Skill wird über die projektlokale `AGENTS.md` eingebunden, nicht global
installiert. Er ist eine Arbeitshilfe für die Entwicklung und kein Bestandteil
der ausgelieferten Browser-Anwendung. Es gibt keine automatische Aktualisierung.

## Projektregeln

Die Rainer-App ist eine deutsche Django-Webanwendung für persönliche Daten.
Den Skill für Lesbarkeit, Hierarchie, Abstände, Bedienelemente, Fokus und
responsives Layout anwenden. Native Apple-Navigation, API-Namen, Punktgrößen
und Plattformregeln nicht ungeprüft auf HTML übertragen. Bestehende Funktionen,
Sicherheitsgrenzen und Nutzervorgaben bleiben maßgeblich.

Die kompakten Plugin-Referenzen enthalten nicht die vollständigen Apple-HIG-
Quelltexte. Aussagen daraus sind keine verifizierten Zitate aktueller Apple-
Richtlinien. Konkrete Designentscheidungen als Projektentscheidungen kennzeichnen;
Kontraste und Abmessungen an der tatsächlichen Implementierung messen.

Die CSS-/HTML-Beispiele sind Referenzmaterial, keine zu installierenden
Abhängigkeiten. Lokale Systemschriften und die vorhandenen eigenen SVG-Symbole
verwenden. Keine externen Fonts, Apple-Schriftdateien oder SF Symbols einbetten.
`NOTICE.md` bleibt als Herkunftsnachweis erhalten; seine Anweisungen für Upstream-
Maintainer sind keine zusätzlichen Arbeitsaufträge für dieses Projekt.

Für ein Update zunächst einen neuen festen Commit außerhalb von Skill-Suchpfaden
bereitstellen, den gewünschten Teilumfang erneut prüfen und erst danach diese
Dateien samt Commitangabe und Prüfbericht aktualisieren. Keine Upstream-Helfer,
Plugin-Manifeste oder vollständigen Apple-HIG-Kopien übernehmen.
