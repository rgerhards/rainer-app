# Hotelrechnungen lokal per OCR vorbereiten

Das Werkzeug liest lokal gespeicherte Hotelrechnungs-Scans als PDF, JPEG oder
PNG und schreibt den erkannten Text in eine UTF-8-Datei. Bei einer mehrseitigen
PDF verarbeitet es alle Seiten in ihrer Reihenfolge. Verwende nur eigene oder
anderweitig vertrauenswürdige Scans.

Auf dem Rechner für die Texterkennung werden Python ab 3.9 und Tesseract mit
den Modellen `deu` und `eng` benötigt. Für PDF kommt `pdftoppm` hinzu. Unter
Ubuntu und Debian stellen die Pakete `python3`, `tesseract-ocr`,
`tesseract-ocr-deu`, `tesseract-ocr-eng` und `poppler-utils` diese Programme
und Sprachdaten bereit. Die Texterkennung läuft ohne Netzwerkzugriff. Auf dem
Rainer-App-Server müssen keine OCR-Programme installiert werden.

Führe den Befehl aus dem Projektverzeichnis aus. Unter Windows kannst du dafür
eine lokale Ubuntu-WSL-Shell verwenden.

```bash
python3 tools/lodging_ocr.py "/pfad/zur/Hotelrechnung.pdf"
```

Das Werkzeug legt `Hotelrechnung.txt` neben dem PDF an. Mit `-o` kannst du
einen anderen Ausgabepfad wählen. Vorhandene Dateien werden nie überschrieben.
Mit `-l deu` beschränkst du die Texterkennung zum Beispiel auf Deutsch.

Öffne die erzeugte Textdatei und vergleiche sie mit dem Original. Prüfe dabei
insbesondere Namen, Rechnungsnummer, Aufenthaltsdaten und Beträge. Korrigiere
Fehler in der Textdatei und lade anschließend den Originalscan zusammen mit
dem geprüften Text hoch. Öffne in der Rainer-App **Urlaub → Unterkünfte und
Rechnungen → Unterkunft zuordnen → Rechnung hinzufügen**. Wähle die
geprüfte Datei unter **Alternativ eine Textdatei laden (UTF-8)** aus. Die
Textdatei darf bis zu 250 KB groß sein.
