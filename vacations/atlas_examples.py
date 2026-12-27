"""Kuratierte Reisebeispiele mit öffentlichen Quellen."""

EXAMPLES = [
    {
        "title": "Montenegro",
        "description": (
            "Von der Bucht von Kotor über den Skutarisee bis ins Durmitor-Gebirge. "
            "Ideen für eine Rundreise mit eigener Anfahrt oder Flug."
        ),
        "entries": [
            {
                "title": "Anreise mit dem Auto",
                "kind": "car",
                "body": (
                    "Für den Start an der Bucht von Kotor bietet sich ab Süddeutschland "
                    "die Route über Österreich, Slowenien und Kroatien an. Ab Dalmatien "
                    "führt die Küstenroute über die Pelješac-Brücke Richtung Dubrovnik und "
                    "weiter über den Grenzübergang Debeli Brijeg nach Herceg Novi. "
                    "Ab dort erreicht man Kotor über Risan und Perast am Nordufer der Bucht. "
                    "Für die Anfahrt einen Zwischenstopp in Slowenien oder Kroatien einplanen.\n\n"
                    "Vor der Abfahrt die Maut und Vignetten der Transitländer, die aktuelle "
                    "Grenzlage sowie [Einreisepapiere](https://www.gov.me/en/article/visas) "
                    "und Kfz-Versicherungsschutz prüfen. "
                    "Für den Grenzübergang Zeit einplanen."
                ),
                "source": "https://www.montenegro.travel/de/plane-deinen-aufenthalt-in-montenegro/wie-kannst-du-anreisen",
            },
            {
                "title": "Anreise per Flug",
                "kind": "flight",
                "body": (
                    "**Tivat (TIV)** bietet sich für den Einstieg an der Bucht von Kotor "
                    "an. Für Kotor und Perast zuerst Flug und Transfer zur Unterkunft "
                    "vergleichen. **Podgorica (TGD)** bietet sich für den Skutarisee "
                    "und als Startpunkt für eine Rundreise mit dem Mietwagen an.\n\n"
                    "Für eine Rundreise Abholung und Rückgabe am selben Flughafen mit "
                    "einer Rückgabe am jeweils anderen Flughafen vergleichen. Bei später "
                    "Ankunft die Übergabe bestätigen lassen. Für Abstecher über die Grenze "
                    "vorab die Erlaubnis des Vermieters und den Versicherungsschutz klären."
                ),
                "source": "https://montenegroairports.com/en/",
            },
            {
                "title": "Ortsrecherche",
                "kind": "guide",
                "body": (
                    "- **Kotor und Perast:** Die [Tourist-Information Kotor](https://kotor.travel/) "
                    "ist die erste Anlaufstelle für die Bucht und Veranstaltungen.\n"
                    "- **Cetinje:** Beim [Nationalmuseum](https://en.narodnimuzej.me/kako-do-nas/) "
                    "die Lage der einzelnen Häuser und die Anreise prüfen.\n"
                    "- **Žabljak:** Die Stadt eignet sich als Standort für Ausflüge in den "
                    "[Durmitor-Nationalpark](https://www.montenegro.travel/en/unique-montenegro/national-parks-of-montenegro/durmitor-national-park). "
                    "Vor Ort Auskunft zu den Wegen am Schwarzen See einholen."
                ),
                "source": "https://kotor.travel/",
            },
            {
                "title": "Reisezeit und Klima in Podgorica",
                "kind": "climate",
                "body": (
                    "Die Kurve zeigt die mittleren Tageshöchstwerte von Januar bis Dezember "
                    "für die Rasterzelle um Podgorica (Klimanormal 1991–2020). "
                    "Im Mai und September liegen sie bei etwa 23 bis 25 °C, im Juli und "
                    "August um 30 °C. Für den Durmitor zusätzlich die Bedingungen "
                    "in der Höhe und den Zustand der ausgewählten Wege prüfen."
                ),
                "source": "https://cities.ginc.org/city/podgorica/",
                "climate": [9.1, 10.6, 14.2, 18.1, 22.6, 27.1, 30.1, 30.5, 24.9, 20.0, 14.8, 10.2],
            },
            {
                "title": "Reisezeit und Klima an der Bucht von Kotor",
                "kind": "climate",
                "body": (
                    "Mittlere Tageshöchstwerte von Januar bis Dezember für die "
                    "Küstenregion um Kotor (1991–2020). Die Werte beruhen auf "
                    "ERA5-Rasterdaten. Im Juli und August liegen sie um 30 °C, "
                    "im Mai und Oktober bei rund 22 bis 23 °C."
                ),
                "source": "https://montenegrofacts.org/destinations/kotor",
                "climate": [10.9, 12.1, 15.2, 18.8, 23.3, 27.4, 30.1, 30.6, 25.8, 21.5, 16.5, 12.1],
            },
            {
                "title": "Reisezeit und Klima im Durmitor bei Žabljak",
                "kind": "climate",
                "body": (
                    "Mittlere Tageshöchstwerte von Januar bis Dezember an der "
                    "Wetterstation Žabljak auf 1.450 m (WMO-Klimanormal 1991–2020). "
                    "Im Juli und August liegen sie bei 21 bis 22 °C. Höher gelegene "
                    "Wege nach den aktuellen Bedingungen vor Ort auswählen."
                ),
                "source": "https://www.nodc.noaa.gov/archive/arc0216/0253808/2.2/data/0-data/Region-6-WMO-Normals-9120/Montenegro/CSV/Zabljak_13361.csv",
                "climate": [2.2, 2.6, 5.5, 9.7, 14.7, 18.8, 21.4, 22.1, 16.5, 12.8, 7.8, 3.2],
            },
            {
                "title": "Was tun?",
                "kind": "activity",
                "body": (
                    "- **Ein kurzer Besuch in der Bucht:** Altstadtgassen in Kotor und ein "
                    "Spaziergang am Wasser in Perast. Bei Regen bietet sich in Kotor das "
                    "[Maritime Museum](https://www.kotor.me/en/culture-institutions/) an.\n"
                    "- **Ein halber Tag auf dem Wasser:** Ab Virpazar eine Bootsfahrt "
                    "oder eine Kajaktour auf dem Skutarisee wählen.\n"
                    "- **Ein Tag in den Bergen:** Ab Žabljak den Schwarzen See besuchen "
                    "und bei guter Sicht Zeit für einen längeren Spaziergang einplanen."
                ),
                "source": "https://www.montenegro.travel/en/inspiration-for-a-dream-trip/en167/top-10-attractions-of-montenegro",
            },
            {
                "title": "Kotor · Altstadt am Seetor",
                "kind": "place",
                "body": (
                    "Am Seetor beginnt der Rundgang durch die befestigte Altstadt. "
                    "Vom Waffenplatz geht es durch die Gassen zur Kathedrale des "
                    "heiligen Tryphon. Die Altstadt gehört zur UNESCO-Welterbestätte "
                    "der Bucht von Kotor."
                ),
                "source": "https://whc.unesco.org/en/list/125/",
                "latitude": 42.42474,
                "longitude": 18.76970,
            },
            {
                "title": "Perast · Uferpromenade und Inselbesuch",
                "kind": "outing",
                "body": (
                    "An der Uferpromenade von Perast liegen die Anlegestellen für die Boote "
                    "zur Kircheninsel Gospa od Škrpjela. Für den Ausflug am Ort nach "
                    "Überfahrten fragen und Zeit für den Spaziergang entlang der Bucht lassen."
                ),
                "source": "https://www.montenegro.travel/en/inspiration-for-a-dream-trip/en167/top-10-attractions-of-montenegro",
                "latitude": 42.48694,
                "longitude": 18.69917,
            },
            {
                "title": "Lovćen · Njegoš-Mausoleum",
                "kind": "place",
                "body": (
                    "Auf dem Jezerski Vrh liegt das Mausoleum für den Dichter, Bischof "
                    "und Herrscher Petar II. Petrović-Njegoš. Vom Zugang führt eine "
                    "Treppe hinauf. Für die Aussicht über das Gebirge und je nach Wetter "
                    "bis zur Küste lohnt sich ein Tag mit klarer Sicht."
                ),
                "source": "https://www.montenegro.travel/en/unique-montenegro/national-parks-of-montenegro/lovcen-national-park",
                "latitude": 42.3989,
                "longitude": 18.8378,
            },
            {
                "title": "Cetinje · Palast von König Nikola",
                "kind": "place",
                "body": (
                    "Im ehemaligen Königspalast in der historischen Hauptstadt Cetinje "
                    "zeigt ein Museum die Wohnräume und Sammlungen des Herrscherhauses. "
                    "Der Besuch lässt sich mit einem Spaziergang durch das Zentrum "
                    "oder einem Abstecher in den Lovćen-Nationalpark verbinden."
                ),
                "source": "https://srpskispomenici.rs/en/monument/palata-kralja-nikole/",
                "latitude": 42.38750,
                "longitude": 18.92444,
            },
            {
                "title": "Virpazar · Bootsfahrt auf dem Skutarisee",
                "kind": "outing",
                "body": (
                    "Virpazar ist ein Ausgangspunkt für Boots- und Kajaktouren im "
                    "Nationalpark Skutarisee. Für einen ruhigen Vormittag bietet sich "
                    "eine Fahrt durch die schilfgesäumten Wasserarme an. Fernglas für "
                    "die Vogelbeobachtung einpacken und die Abfahrt vor Ort abstimmen."
                ),
                "source": "https://www.montenegro.travel/en/unique-montenegro/national-parks-of-montenegro/skadar-lake-national-park",
                "latitude": 42.24556,
                "longitude": 19.09250,
            },
            {
                "title": "Durmitor · Rundgang am Schwarzen See",
                "kind": "outing",
                "body": (
                    "Der Crno jezero liegt bei Žabljak im Durmitor-Nationalpark. "
                    "Die markierten Wege am Gletschersee eignen sich für einen ersten "
                    "Besuch des Gebirges. Wer den See umrunden möchte, erkundigt sich "
                    "am Parkeingang nach dem Zustand der Uferwege."
                ),
                "source": "https://www.montenegro.travel/en/unique-montenegro/national-parks-of-montenegro/durmitor-national-park",
                "latitude": 43.14333,
                "longitude": 19.08750,
            },
            {
                "title": "Übernachten in Kotor · Hotel Cattaro",
                "kind": "lodging",
                "body": (
                    "Das Hotel liegt in der Altstadt am Waffenplatz, nahe dem Seetor. "
                    "Wer mit dem Auto anreist, klärt den nächsten Parkplatz und den "
                    "kurzen Fußweg mit Gepäck vorab mit dem Haus."
                ),
                "source": "https://cattarohotel.com/",
            },
            {
                "title": "Rundreise mit zwei Standorten",
                "kind": "idea",
                "body": (
                    "- **Bucht von Kotor:** Kotor und Perast auf kurze Ausflüge verteilen.\n"
                    "- **Ins Landesinnere:** Lovćen und Cetinje verbinden. Für Virpazar "
                    "und die Bootsfahrt einen eigenen Vormittag vorsehen.\n"
                    "- **Žabljak:** Für den Durmitor im Norden übernachten und nach dem "
                    "Wetter entscheiden, an welchem Tag es zum Schwarzen See geht."
                ),
                "source": "https://www.montenegro.travel/en/explore-montenegro/nature-and-adventure/panoramic-roads-of-montenegro",
            },
        ],
    },
    {
        "title": "Großrinderfeld & Taubertal",
        "description": (
            "Wandern ab Großrinderfeld, Fachwerk und Klosterkultur im Taubertal "
            "sowie Ideen für einen Tagesausflug."
        ),
        "entries": [
            {
                "title": "Ausgangspunkt und Anreise",
                "kind": "route",
                "body": (
                    "Für die Panorama-Tour liegt der Start am Marktplatz in Großrinderfeld. "
                    "Für Ausflüge ins Tal bietet sich der Bahnhof Tauberbischofsheim an. "
                    "Wer eine Radetappe mit der Bahn kombinieren möchte, prüft vorab "
                    "Abfahrtszeiten und Fahrradmitnahme der konkreten Verbindung. "
                    "Die [Tourenbeschreibung](https://www.frankentourismus.de/wege/lt_8_grossrinderfelder_panoram-4151/) "
                    "enthält die Karte und eine GPX-Datei für den Start in Großrinderfeld."
                ),
                "source": "https://www.tourismus-tauberbischofsheim.de/natur--aktiv/radfahren",
            },
            {
                "title": "Reisezeit und Klima in Tauberbischofsheim",
                "kind": "climate",
                "body": (
                    "Die Kurve zeigt die mittleren Tageshöchstwerte für Tauberbischofsheim "
                    "von Januar bis Dezember (1991–2021). Im Mai und September liegen "
                    "sie bei 18 bis 19 °C. Im Sommer bieten sich die offenen Abschnitte "
                    "der Wanderung für den Vormittag und die Klosteranlagen für den "
                    "Nachmittag an."
                ),
                "source": "https://de.climate-data.org/europa/deutschland/baden-wuerttemberg/tauberbischofsheim-12644/",
                "climate": [3.4, 4.9, 9.3, 14.4, 18.2, 21.7, 23.5, 23.3, 19.1, 14.0, 8.0, 4.3],
            },
            {
                "title": "Großrinderfelder Panorama-Tour (LT 8)",
                "kind": "outing",
                "body": (
                    "Die rund 16 km lange Rundwanderung startet am Rathaus. Sie führt "
                    "über den Häusemer Berg ins Welzbachtal und über den Lindenberg "
                    "zurück. Unterwegs lohnt sich der kurze Abstecher zum Tauberblick. "
                    "Für die ganze Runde einen halben bis ganzen Tag mit Pausen einplanen."
                ),
                "source": "https://www.frankentourismus.de/wege/lt_8_grossrinderfelder_panoram-4151/",
                "latitude": 49.66606,
                "longitude": 9.73319,
            },
            {
                "title": "Werbach · Kapelle Liebfrauenbrunn",
                "kind": "place",
                "body": (
                    "Die Wallfahrtskapelle liegt im Welzbachtal bei Werbach. Sie ist "
                    "ein Zwischenhalt auf der Panorama-Tour und eignet sich auch "
                    "als kurzer Abstecher bei einem Ausflug durch das untere Taubertal."
                ),
                "source": "https://www.kath-grossrinderfeld.de/kirchen-und-kapellen/werbach-liebfrauenbrunnkapelle/",
                "latitude": 49.67062,
                "longitude": 9.66561,
            },
            {
                "title": "Tauberbischofsheim · Türmersturm und Altstadt",
                "kind": "place",
                "body": (
                    "Vom Schlossplatz mit dem Türmersturm führt ein kurzer Spaziergang "
                    "zum Marktplatz und in die historischen Gassen. Wer den Turm von "
                    "innen sehen möchte, erkundigt sich bei der Tourist-Information "
                    "nach einer Führung."
                ),
                "source": "https://www.tourismus-tauberbischofsheim.de/kunst--kultur/sehenswertes/digitaler-rundgang-durch-die-historische-altstadt/tuermersturm",
                "latitude": 49.62128,
                "longitude": 9.66175,
            },
            {
                "title": "Kloster Bronnbach · Kirche und Kreuzgang",
                "kind": "place",
                "body": (
                    "In der ehemaligen Zisterzienserabtei lohnt sich der Rundgang "
                    "durch Klosterkirche und Kreuzgang. Mit einer Führung lässt sich "
                    "der Besuch vertiefen. Je nach Saison vorab Öffnungszeiten und "
                    "Zugang zu den einzelnen Räumen prüfen."
                ),
                "source": "https://www.kloster-bronnbach.de/Kloster/Kreuzgang.html",
                "latitude": 49.71250,
                "longitude": 9.54722,
            },
            {
                "title": "Wertheim · Burg über Tauber und Main",
                "kind": "place",
                "body": (
                    "Von der Altstadt zur Burgruine hinaufgehen. Oben öffnet sich der "
                    "Blick auf die Altstadt und die Landschaft am Zusammenfluss von "
                    "Tauber und Main. Den Burgbesuch mit einem Spaziergang am Wasser "
                    "verbinden."
                ),
                "source": "https://tourismus-wertheim.de/entdecken-und-erleben/kultur/burgen-und-schloesser/",
                "latitude": 49.75887,
                "longitude": 9.51991,
            },
            {
                "title": "Weikersheim · Schloss und Barockgarten",
                "kind": "place",
                "body": (
                    "Zum Renaissanceschloss gehören der Rittersaal und der barocke "
                    "Schlossgarten mit Orangerie. Bei der Planung Zeit für den Garten "
                    "einrechnen und vorab prüfen, wann Schlossführungen stattfinden."
                ),
                "source": "https://www.schloss-weikersheim.de/",
                "latitude": 49.48056,
                "longitude": 9.89583,
            },
            {
                "title": "Radeln auf dem Klassiker · ab Tauberbischofsheim",
                "kind": "outing",
                "body": (
                    "Der Radweg Liebliches Taubertal führt von Rothenburg ob der Tauber "
                    "bis Wertheim. Als Tagesetappe ab Tauberbischofsheim kann man dem "
                    "Tal flussabwärts in Richtung Bronnbach und Wertheim folgen. "
                    "Den Rückweg je nach Kondition per Rad oder mit der Bahn planen."
                ),
                "source": "https://visit.bad-mergentheim.de/de/rad-wandern-aktiv/touren/5-sterne-radweg-liebliches-taubertal-der-klassiker/",
            },
            {
                "title": "Übernachten am Bahnhof · Hotel Adlerhof",
                "kind": "lodging",
                "body": (
                    "Das Hotel Adlerhof liegt in der Bahnhofstraße 18 in "
                    "Tauberbischofsheim. Die Lage eignet sich für einen Besuch "
                    "der Altstadt zu Fuß und für eine Weiterfahrt durch das Tal."
                ),
                "source": "https://hotel-adlerhof.de/",
            },
            {
                "title": "Tagesausflug · Tauberbischofsheim, Bronnbach und Wertheim",
                "kind": "outing",
                "body": (
                    "- **Vormittags:** In Tauberbischofsheim vom Marktplatz zum "
                    "Schlossplatz und Türmersturm spazieren.\n"
                    "- **Mittags:** Nach Bronnbach weiterfahren und Klosterkirche "
                    "und Kreuzgang ansehen.\n"
                    "- **Nachmittags:** In Wertheim am Mainufer entlanggehen und "
                    "bei guter Sicht zur Burg hinauf."
                ),
                "source": "https://tourismus-wertheim.de/entdecken-und-erleben/kultur/burgen-und-schloesser/",
            },
        ],
    },
]
