from dataclasses import dataclass
from datetime import date


EUROSTAT = "https://ec.europa.eu/eurostat/databrowser/product/view/prc_hicp_minr"
DESTATIS = (
    "https://www.destatis.de/DE/Themen/Wirtschaft/Preise/Verbraucherpreisindex/"
    "Publikationen/Downloads-Verbraucherpreise/"
)
GERMANY_REPORT = DESTATIS + "statistischer-bericht-verbraucherpreisindex-lange-reihen-5611103"
HISTORICAL_REPORT = (
    DESTATIS + "statistischer-bericht-preisindizes-lebenshaltung-lange-reihen-5611111999005"
)


@dataclass(frozen=True)
class Series:
    label: str
    territory: str
    basis: str
    source_name: str
    source_url: str
    notes: tuple[str, ...]
    index_breaks: tuple[date, ...] = ()
    status_url: str = ""


HISTORICAL_RATES = (
    "Vorjahresrate aus den veröffentlichten Monatsindizes derselben Reihe berechnet, "
    "auf eine Nachkommastelle gerundet. Ohne passenden Vorjahresmonat bleibt die Rate leer."
)
HISTORICAL_SOURCE = "Destatis · Preisindizes für die Lebenshaltung · Lange Reihen 1948–1999"

SERIES = {
    "euro_area": Series(
        "Euroraum · Harmonisierter Verbraucherpreisindex",
        "Euroraum in seiner jeweiligen Zusammensetzung",
        "2025 = 100",
        "Eurostat · prc_hicp_minr · EA / TOTAL / I25 und RCH_A",
        EUROSTAT,
        (
            "Monatlicher Gesamtindex und amtliche Vorjahresrate ab Januar 1999, "
            "ohne Saison- oder Kalenderbereinigung.",
            "Eurostat verkettet die Indizes bei Beitritten. Jeweils ab Januar: "
            "EA11 (1999), EA12 (2001), EA13 (2007), EA15 (2008), EA16 (2009), "
            "EA17 (2011), EA18 (2014), EA19 (2015), EA20 (2023), EA21 (2026).",
            "Mit Januar 2026 wechselte Eurostat die Klassifikation auf ECOICOP Version 2 "
            "und die Indexbasis auf 2025. Die hier verwendete Veröffentlichung enthält "
            "auch die auf dieser Basis ausgewiesenen früheren Werte.",
        ),
        status_url="https://ec.europa.eu/eurostat/data/database?node_code=prc_hicp_fpd",
    ),
    "germany": Series(
        "Deutschland · Verbraucherpreisindex (D-Mark-Zeit)",
        "Deutschland nach der Wiedervereinigung",
        "2020 = 100",
        "Destatis · VPI für Deutschland, Lange Reihen · Juni 2025 · 611xx-03",
        GERMANY_REPORT + ".html",
        (
            "Gesamtdeutscher VPI von Januar 1991 bis Dezember 2001. Der Ausschnitt reicht "
            "bis zum letzten Monat vor Einführung des Euro-Bargelds.",
            "Destatis hat die älteren Indexstände auf die spätere Basis 2020 umgerechnet.",
            HISTORICAL_RATES,
        ),
    ),
    "west_germany": Series(
        "Früheres Bundesgebiet · Alle privaten Haushalte",
        "Früheres Bundesgebiet einschließlich Berlin-West",
        "1995 = 100",
        HISTORICAL_SOURCE + " · 611xx-b03",
        HISTORICAL_REPORT + ".html",
        ("Januar 1962 bis Dezember 1999. Berechnung für diesen Gebietsstand eingestellt.",
         HISTORICAL_RATES),
    ),
    "east_germany": Series(
        "Neue Länder und Berlin-Ost · Alle privaten Haushalte",
        "Neue Länder einschließlich Berlin-Ost",
        "1995 = 100",
        HISTORICAL_SOURCE + " · 611xx-b06",
        HISTORICAL_REPORT + ".html",
        ("Juli 1990 (Währungsunion) bis Dezember 1999. Berechnung für diesen Gebietsstand eingestellt.",
         HISTORICAL_RATES),
    ),
    "west_middle_income": Series(
        "Früheres Bundesgebiet · Vier-Personen-Haushalte mit mittlerem Einkommen",
        "Früheres Bundesgebiet, bis 1959 ohne Saarland und bis 1961 ohne Berlin-West",
        "1995 = 100",
        HISTORICAL_SOURCE + " · 611xx-b03",
        HISTORICAL_REPORT + ".html",
        (
            "Juni 1948 bis Dezember 1999. Erfasst Vier-Personen-Haushalte von Arbeitern "
            "und Angestellten mit mittlerem Einkommen.",
            "Gebietswechsel im Januar 1960 und Januar 1962. Für diese beiden Jahre "
            "bleibt die Vorjahresrate wegen des geänderten Gebietsstands leer.",
            HISTORICAL_RATES,
        ),
        index_breaks=(date(1960, 1, 1), date(1962, 1, 1)),
    ),
}
