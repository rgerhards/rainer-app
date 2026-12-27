# Inflation

Die private Seite unter `/inflation/` zeigt für jede Reihe den Monatsindex und
die Veränderung gegenüber demselben Monat des Vorjahres. Gebietsstand,
Indexbasis und Besonderheiten stehen bei der gewählten Reihe.

## Import und Aktualisierung

```bash
python manage.py sync_inflation --dry-run
python manage.py sync_inflation
python manage.py sync_inflation --eurostat-only
```

Der vollständige Import holt den Euroraum von Eurostat und die historischen
deutschen Reihen aus den zwei festen, per SHA-256 geprüften Destatis-Ausgaben.
Für die regelmäßige Aktualisierung genügt `--eurostat-only`. Der Befehl ruft
die gesamte Euroraum-Reihe erneut ab, damit auch rückwirkende Korrekturen
übernommen werden. Er prüft die Monatsabdeckung vor der Datenbanktransaktion
und speichert je Reihe und Monat genau einen Wert. `--dry-run` kann mit beiden
Varianten kombiniert werden. Für den Betrieb auf grfcloud den Aufruf unter
der Projektsperre ausführen:

```bash
flock -w 900 /run/lock/rainerapp-bars-deploy.lock \
  docker exec rainerapp-app-1 python manage.py sync_inflation --eurostat-only
```

Beim ersten Import den Aufruf ohne `--eurostat-only` verwenden. Die Quellen
erfordern HTTPS-Zugriff auf Eurostat und Destatis, aber keine Zugangsdaten.

## Quellen und Abdeckung

| Reihe | Zeitraum | Indexbasis | Vorjahresrate |
|---|---|---|---|
| Euroraum in jeweiliger Zusammensetzung | Seit 01/1999 | 2025 = 100 | Amtliche Eurostat-Rate |
| Deutschland, Verbraucherpreisindex | 01/1991–12/2001 | 2020 = 100 | Aus Monatsindizes berechnet |
| Früheres Bundesgebiet, alle privaten Haushalte | 01/1962–12/1999 | 1995 = 100 | Aus Monatsindizes berechnet |
| Neue Länder und Berlin-Ost, alle privaten Haushalte | 07/1990–12/1999 | 1995 = 100 | Aus Monatsindizes berechnet |
| Früheres Bundesgebiet, Vier-Personen-Haushalte mit mittlerem Einkommen | 06/1948–12/1999 | 1995 = 100 | Aus Monatsindizes berechnet |

Eurostat liefert Monatsdaten aus [prc_hicp_minr](https://ec.europa.eu/eurostat/databrowser/product/view/prc_hicp_minr)
mit `freq=M`, `geo=EA`, `coicop18=TOTAL`, `unit=I25` (Index) und `unit=RCH_A`
(Vorjahresrate). Eurostat beschreibt die Verkettung bei Beitritten und den
Wechsel der Klassifikation und Indexbasis mit Januar 2026 in den
[HVPI-Metadaten](https://ec.europa.eu/eurostat/cache/metadata/de/prc_hicp_esms.htm).

Die Destatis-Reihen stammen aus der [letzten Ausgabe der VPI-Langreihen](https://www.destatis.de/DE/Themen/Wirtschaft/Preise/Verbraucherpreisindex/Publikationen/Downloads-Verbraucherpreise/statistischer-bericht-verbraucherpreisindex-lange-reihen-5611103.html)
(Juni 2025, Blatt `csv-611xx-03`) und den
[Langreihen der Preisindizes für die Lebenshaltung](https://www.destatis.de/DE/Themen/Wirtschaft/Preise/Verbraucherpreisindex/Publikationen/Downloads-Verbraucherpreise/statistischer-bericht-preisindizes-lebenshaltung-lange-reihen-5611111999005.html)
(Blätter `csv-611xx-b03` und `csv-611xx-b06`). Die Gebietsänderungen des frühen
Westindex sind in den [langen Reihen der Bundesbank](https://www.bundesbank.de/resource/blob/802910/8693028629db51b40ee17b0d25b1aade/472B63F073F071307366337C94F8C870/lange-zeitreihen-data.pdf#page=34)
dokumentiert. Die Vorjahresraten der frühen Haushaltsreihe fehlen deshalb
1960 und 1962. Die übrigen historischen Vorjahresraten sind aus den gerundeten
Indexständen berechnet und können rundungsbedingt von amtlich veröffentlichten
Raten abweichen.
