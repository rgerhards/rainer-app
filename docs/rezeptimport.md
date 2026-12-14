# Rezeptimport

Unter **Mittagessen → Gerichte → Importieren** lassen sich Rezepte aus
Dateien, eingefügtem Text oder einer Internetadresse übernehmen. Jeder Import
landet zuerst in einer Prüfansicht (`RecipeImport`, wird nach einem Tag
gelöscht). Erst mit „Übernehmen“ entsteht ein Gericht.

## Unterstützte Formate

| Quelle | Dateien | Hinweise |
| --- | --- | --- |
| schema.org `Recipe` (JSON-LD) | `.json`, `.jsonld`, `.html` | Auch `@graph`, Listen und der eigene Export der App |
| Paprika | `.paprikarecipes`, `.paprikarecipe` | Mit Fotos und Kategorien |
| Mealie | Rezept-JSON oder Export-ZIP | Fotos aus dem `images`-Ordner |
| Tandoor | Export-ZIP (auch verschachtelt) | Zutaten mit Menge, Einheit und Notiz |
| Meal-Master | `.mmf`, `.mm`, `.txt` | Einheiten werden ins Deutsche übertragen |
| Cooklang | `.cook` | Front Matter und `>>`-Metadaten |
| Text | eingefügt oder `.txt` | Name in Zeile 1, Abschnitte „Zutaten“, „Zubereitung“, „Tipp“ |
| Internetadresse | – | Liest das schema.org-Markup der Seite, übernimmt Quelle und Bild |

Grenzen: Datei höchstens 50 MB, entpackt höchstens 200 MB, 500 Rezepte, 200
Zutaten oder Schritte je Rezept. Gleichnamige Gerichte und gleiche Quellen
werden als Dublette markiert und nicht vorausgewählt.

## Internetadressen

`lunch/recipe_fetch.py` ruft nur `http`/`https` auf den Standardports ab, ohne
Zugangsdaten in der Adresse. Jede Weiterleitung wird neu geprüft. Der Server
verbindet sich nur mit öffentlich routbaren Adressen und genau mit der
geprüften IP (Schutz vor DNS-Rebinding). Seiten höchstens 5 MB, Bilder 12 MB,
10 Sekunden Zeitlimit. Ein Proxy wird bewusst nicht verwendet.

## Scans aus Zeitung oder Kochbuch per Agent

Die App erkennt keinen Text in Bildern. Scans gibt man einem Coding-Agenten,
der daraus eine schema.org-Datei erzeugt. Die Datei wird dann hochgeladen.
Vorlage für den Agenten:

> Lies das Rezept aus dem Scan und gib es als JSON-LD im schema.org-Format
> `Recipe` aus. Übernimm den Text wörtlich, auf Deutsch und ohne Ergänzungen.
> `recipeIngredient` enthält eine Zutat je Eintrag, die Menge steht vorn
> („200 g Mehl“). `recipeInstructions` ist eine Liste von `HowToStep`.
> `recipeYield` gibt die Portionen an, `totalTime` die Zeit als ISO-8601-Dauer.
> `isBasedOn` nennt die Quelle (Zeitung, Ausgabe, Seite). Unsicheres kommt in
> `description`. Mehrere Rezepte gehören in eine JSON-Liste.

Beispiel:

```json
{
  "@context": "https://schema.org",
  "@type": "Recipe",
  "name": "Zwiebelkuchen",
  "recipeYield": "8 Stücke",
  "totalTime": "PT1H30M",
  "recipeIngredient": ["500 g Mehl", "1 Würfel Hefe", "1 kg Zwiebeln"],
  "recipeInstructions": [
    {"@type": "HowToStep", "text": "Hefeteig zubereiten und 30 Minuten gehen lassen."},
    {"@type": "HowToStep", "text": "Zwiebeln in Streifen schneiden und andünsten."}
  ],
  "keywords": "herzhaft, Herbst",
  "isBasedOn": "Main-Post, 12.10.2026, S. 24"
}
```

Den Scan selbst kann man danach als Foto am Gericht hinterlegen.
