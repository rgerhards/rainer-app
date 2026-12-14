import base64
import gzip
import io
import json
import socket
import zipfile
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, TestCase
from django.urls import reverse
from PIL import Image

from accounts.models import Account

from . import recipe_fetch
from .models import Dish, RecipeImport
import gzip as gzip_module
import time

from .recipe_import import ImportError_, finish, minutes, parse_file, parse_text, read_file, read_text


def _jpeg():
    content = io.BytesIO()
    Image.new("RGB", (8, 6), "orange").save(content, "JPEG")
    return content.getvalue()


SCHEMA = {
    "@context": "https://schema.org",
    "@graph": [
        {"@type": "WebPage", "name": "Seite"},
        {
            "@type": ["Recipe"], "name": "Kartoffelsuppe &amp; Speck",
            "recipeYield": ["4", "4 Portionen"], "prepTime": "PT15M", "cookTime": "PT30M",
            "recipeIngredient": ["1 kg Kartoffeln", "100 g <b>Speck</b>"],
            "recipeInstructions": [
                {"@type": "HowToSection", "name": "Vorbereitung", "itemListElement": [
                    {"@type": "HowToStep", "text": "Kartoffeln schälen."},
                ]},
                {"@type": "HowToStep", "text": "Kochen.<br>Pürieren."},
            ],
            "keywords": "Suppe, Winter", "recipeCategory": "Hauptgericht",
            "description": "Omas Rezept.", "image": {"url": "/bild.jpg"},
        },
    ],
}

PAPRIKA = {
    "name": "Pfannkuchen", "ingredients": "250 g Mehl\n3 Eier", "directions": "Verrühren.\n\nAusbacken.",
    "servings": "2 Personen", "total_time": "25 min", "categories": ["Süß"], "notes": "Mit Zimt.",
    "source_url": "https://example.org/pfannkuchen", "photo_data": base64.b64encode(_jpeg()).decode(),
}

TANDOOR = {
    "name": "Gulasch", "description": "Deftig.", "servings": 6, "working_time": 30, "waiting_time": 90,
    "keywords": [{"name": "Rind"}], "source_url": "",
    "steps": [
        {"instruction": "Fleisch anbraten.", "ingredients": [
            {"food": {"name": "Rindfleisch"}, "unit": {"name": "g"}, "amount": 800.0, "note": "gewürfelt"},
            {"food": {"name": "Salz"}, "unit": None, "amount": 0, "no_amount": True},
        ]},
        {"instruction": "Schmoren.", "ingredients": []},
    ],
}

MEALIE = {
    "name": "Tomatensoße", "recipeYield": "4 servings", "totalTime": "1 hour 15 minutes",
    "recipeIngredient": [{"display": "500 g Tomaten", "note": "x"}, {"quantity": 1, "unit": {"name": "EL"},
                                                                     "food": {"name": "Zucker"}}],
    "recipeInstructions": [{"text": "Einkochen."}], "tags": [{"name": "Basis"}], "orgURL": "https://example.org/t",
}

MEAL_MASTER = """MMMMM----- Recipe via Meal-Master (tm) v8.05

      Title: Apple Crumble
 Categories: Desserts, Baking
      Yield: 6 servings

    500 g  Äpfel
      1 c  Flour
      2 T  Butter
           -softened
      1 pn Salt

  Preheat oven.
  Mix everything
  and bake.

MMMMM
"""

COOKLANG = """---
title: Spiegelei
servings: 1
tags: [schnell, Frühstück]
---
>> time: 10 min
Erhitze @Butter{1%EL} in einer #Pfanne{}.

Schlage @Eier{2} hinein und brate sie ~{4%Minuten}. -- Kommentar
Mit @Salz würzen.
"""

TEXT = """Linsensalat
für 4 Personen
Zutaten
- 200 g Linsen
- 1 rote Zwiebel
Zubereitung
1. Linsen kochen.
2. Mit Zwiebel mischen.
Tipp
Schmeckt auch warm.
"""


def _zip(files):
    content = io.BytesIO()
    with zipfile.ZipFile(content, "w") as archive:
        for name, data in files.items():
            archive.writestr(name, data)
    return content.getvalue()


class FormatTests(SimpleTestCase):
    def one(self, drafts):
        drafts = finish(drafts)
        self.assertEqual(len(drafts), 1)
        return drafts[0]

    def test_schema_org_json_and_html(self):
        draft = self.one(parse_file("rezept.json", json.dumps(SCHEMA).encode()))
        self.assertEqual(draft.name, "Kartoffelsuppe & Speck")
        self.assertEqual((draft.servings, draft.total_minutes), (4, 45))
        self.assertEqual(draft.ingredients, ["1 kg Kartoffeln", "100 g Speck"])
        self.assertEqual(draft.steps, ["Vorbereitung:", "Kartoffeln schälen.", "Kochen.", "Pürieren."])
        self.assertEqual(draft.tags, ["Suppe", "Winter", "Hauptgericht"])
        self.assertEqual(draft.notes, "Omas Rezept.")
        self.assertEqual(draft.image_url, "/bild.jpg")
        page = f'<html><head><script type="application/ld+json">{json.dumps(SCHEMA)}</script></head></html>'
        self.assertEqual(self.one(parse_file("seite.html", page.encode())).name, "Kartoffelsuppe & Speck")
        self.assertEqual(self.one(parse_text(page)).servings, 4)

    def test_own_export_round_trip(self):
        exported = [{"@context": "https://schema.org", "@type": "Recipe", "name": "A",
                     "recipeIngredient": ["1 Ei"], "recipeInstructions": [{"@type": "HowToStep", "text": "x"}],
                     "totalTime": "PT5M", "recipeYield": "2 Portionen", "keywords": "k"}]
        draft = self.one(parse_file("rezepte.json", json.dumps(exported).encode()))
        self.assertEqual((draft.name, draft.total_minutes, draft.servings, draft.tags), ("A", 5, 2, ["k"]))

    def test_paprika_single_and_archive(self):
        single = gzip.compress(json.dumps(PAPRIKA).encode())
        draft = self.one(parse_file("x.paprikarecipe", single))
        self.assertEqual((draft.name, draft.servings, draft.total_minutes), ("Pfannkuchen", 2, 25))
        self.assertEqual(draft.steps, ["Verrühren.", "Ausbacken."])
        self.assertEqual((draft.tags, draft.notes, draft.source), (["Süß"], "Mit Zimt.", "https://example.org/pfannkuchen"))
        self.assertTrue(draft.photo.startswith(b"\xff\xd8"))
        archive = _zip({"a.paprikarecipe": single, "b.paprikarecipe": gzip.compress(json.dumps(
            {**PAPRIKA, "name": "Waffeln", "photo_data": None}).encode())})
        names = [d.name for d in finish(parse_file("export.paprikarecipes", archive))]
        self.assertEqual(sorted(names), ["Pfannkuchen", "Waffeln"])

    def test_tandoor_nested_zip(self):
        inner = _zip({"recipe.json": json.dumps(TANDOOR), "image.jpg": _jpeg()})
        draft = self.one(parse_file("tandoor.zip", _zip({"1.zip": inner})))
        self.assertEqual(draft.ingredients, ["800 g Rindfleisch, gewürfelt", "Salz"])
        self.assertEqual((draft.servings, draft.total_minutes, draft.tags), (6, 120, ["Rind"]))
        self.assertEqual(draft.steps, ["Fleisch anbraten.", "Schmoren."])
        self.assertIsNotNone(draft.photo)

    def test_mealie_json_and_zip(self):
        draft = self.one(parse_file("t.json", json.dumps(MEALIE).encode()))
        self.assertEqual(draft.ingredients, ["500 g Tomaten", "1 EL Zucker"])
        self.assertEqual((draft.servings, draft.total_minutes, draft.source), (4, 75, "https://example.org/t"))
        archive = _zip({"recipes/t/t.json": json.dumps(MEALIE), "recipes/t/images/original.webp": _jpeg()})
        self.assertIsNotNone(self.one(parse_file("mealie.zip", archive)).photo)

    def test_meal_master(self):
        draft = self.one(parse_file("dessert.mmf", MEAL_MASTER.encode("cp1252")))
        self.assertEqual(draft.name, "Apple Crumble")
        self.assertEqual(draft.servings, 6)
        self.assertEqual(draft.tags, ["Desserts", "Baking"])
        self.assertEqual(draft.ingredients, ["500 g Äpfel", "1 Tasse Flour", "2 EL Butter softened", "1 Prise Salt"])
        self.assertEqual(draft.steps, ["Preheat oven.", "Mix everything and bake."])

    def test_cooklang(self):
        draft = self.one(parse_file("spiegelei.cook", COOKLANG.encode()))
        self.assertEqual((draft.name, draft.servings, draft.total_minutes), ("Spiegelei", 1, 10))
        self.assertEqual(draft.ingredients, ["1 EL Butter", "2 Eier", "Salz"])
        self.assertEqual(draft.steps, ["Erhitze Butter in einer Pfanne.",
                                       "Schlage Eier hinein und brate sie 4 Minuten. Mit Salz würzen."])
        self.assertEqual(draft.tags, ["schnell", "Frühstück"])

    def test_plain_text(self):
        draft = self.one(parse_text(TEXT))
        self.assertEqual((draft.name, draft.servings), ("Linsensalat", 4))
        self.assertEqual(draft.ingredients, ["200 g Linsen", "1 rote Zwiebel"])
        self.assertEqual(draft.steps, ["Linsen kochen.", "Mit Zwiebel mischen."])
        self.assertEqual(draft.notes, "Schmeckt auch warm.")
        loose = self.one(parse_text("Rührei\n2 Eier\n1 Prise Salz\nEier verquirlen und stocken lassen."))
        self.assertEqual(loose.ingredients, ["2 Eier", "1 Prise Salz"])
        self.assertEqual(loose.steps, ["Eier verquirlen und stocken lassen."])

    def test_durations(self):
        self.assertEqual(minutes("PT1H30M"), 90)
        self.assertEqual(minutes("P1DT2H"), 1560)
        self.assertEqual(minutes("1 Std. 20 Min."), 80)
        self.assertEqual(minutes("1,5 Stunden"), 90)
        self.assertEqual(minutes("bald"), None)

    def test_broken_and_hostile_input(self):
        with self.assertRaises(ImportError_):
            parse_file("x.json", b"{kaputt")
        with self.assertRaises(ImportError_):
            parse_file("x.zip", b"PK\x03\x04kaputt")
        self.assertEqual(finish(parse_file("leer.html", b"<html><script type='application/ld+json'>[</script>")), [])
        bomb = io.BytesIO()
        with zipfile.ZipFile(bomb, "w", zipfile.ZIP_DEFLATED) as archive:
            for index in range(8):
                archive.writestr(f"{index}.json", b" " * (30 * 1024 * 1024))
        with self.assertRaises(ImportError_):
            parse_file("bombe.zip", bomb.getvalue())
        bomb = gzip_module.compress(b"\0" * (64 * 1024 * 1024))
        with self.assertRaises(ImportError_):
            read_file("bombe.json.gz", bomb)
        hostile = [
            '{"@type": 5, "name": "x"}',
            '{"@type": "Recipe", "name": "x", "recipeIngredient": 5, "notes": 5, "recipeYield": Infinity}',
            '{"@type": "Recipe", "name": "x", "totalTime": NaN, "image": [[[[{"url": {"a": 1}}]]]]}',
            '{"name": "x", "steps": [], "working_time": "5", "servings": 2}',
            '{"name": "x", "ingredients": "1 Ei", "directions": "x", "photo_data": 5}',
            "[" * 100000,
        ]
        for text in hostile:
            with self.subTest(text=text[:40]):
                try:
                    read_text(text)
                except ImportError_:
                    pass
        self.assertEqual(read_file("x.paprikarecipes", _zip({"a.paprikarecipe": b"[1, 2]"})), [])
        for payload in ("[-" * 50000, "@a" * 50000, "<" * 500000):
            started = time.monotonic()
            try:
                read_text(payload)
            except ImportError_:
                pass
            self.assertLess(time.monotonic() - started, 2, payload[:4])
        long = finish(parse_text("X\nZutaten\n" + "\n".join(f"{i} g Mehl" for i in range(500))))[0]
        self.assertEqual(len(long.ingredients), 200)


class FetchGuardTests(SimpleTestCase):
    def resolve(self, *addresses):
        return patch.object(socket, "getaddrinfo", return_value=[
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, 443)) for address in addresses
        ])

    def test_rejects_unsafe_targets(self):
        for url in ("ftp://example.org/", "https://user:pw@example.org/", "https://example.org:8443/", "example.org"):
            with self.subTest(url=url), self.assertRaises(recipe_fetch.FetchError):
                recipe_fetch.fetch(url)
        for address in ("127.0.0.1", "10.0.0.5", "192.168.1.1", "169.254.169.254", "::1", "fd00::1", "::ffff:10.0.0.1",
                        "64:ff9b::a00:1", "::127.0.0.1", "fec0::1", "2002:a00:1::1"):
            with self.subTest(address=address), self.resolve(address), self.assertRaises(recipe_fetch.FetchError):
                recipe_fetch.fetch("https://example.org/")
        with self.resolve("93.184.215.14", "10.0.0.1"), self.assertRaises(recipe_fetch.FetchError):
            recipe_fetch.fetch("https://example.org/")

    def test_redirect_to_internal_address_is_checked(self):
        class Response:
            status = 302

            def getheader(self, name, default=None):
                return "http://intern.local/admin" if name == "Location" else default

        calls = []

        def resolve(host, port, **kwargs):
            calls.append(host)
            address = "93.184.215.14" if host == "example.org" else "10.1.2.3"
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, port))]

        with patch.object(socket, "getaddrinfo", side_effect=resolve), \
                patch.object(recipe_fetch._PinnedHTTPSConnection, "request"), \
                patch.object(recipe_fetch._PinnedHTTPSConnection, "getresponse", return_value=Response()), \
                self.assertRaises(recipe_fetch.FetchError):
            recipe_fetch.fetch("https://example.org/rezept")
        self.assertEqual(calls, ["example.org", "intern.local"])


class ImportViewTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        create = get_user_model().objects.create_user
        cls.owner = Account.objects.create(user=create(username="owner"))
        cls.other = Account.objects.create(user=create(username="other"))

    def setUp(self):
        self.sign_in(self.owner)
        self.url = reverse("lunch:dish_import")

    def sign_in(self, account):
        self.client.force_login(account.user)
        session = self.client.session
        session["account_epoch"] = account.epoch
        session.save()

    def test_text_import_goes_through_review_form(self):
        response = self.client.post(self.url, {"art": "text", "text": TEXT})
        draft = RecipeImport.objects.get()
        edit_url = reverse("lunch:dish_import_edit", args=[draft.pk])
        self.assertRedirects(response, edit_url)
        self.assertFalse(Dish.objects.exists())
        form = self.client.get(edit_url).context["form"]
        self.assertEqual(form["ingredients"].value(), "200 g Linsen\n1 rote Zwiebel")
        data = {key: form[key].value() or "" for key in ("name", "servings", "ingredients", "steps", "recipe", "tag_names")}
        data["name"] = "Linsensalat lauwarm"
        response = self.client.post(edit_url, data)
        dish = Dish.objects.get()
        self.assertRedirects(response, reverse("lunch:dish_detail", args=[dish.pk]))
        self.assertEqual((dish.name, dish.servings), ("Linsensalat lauwarm", 4))
        self.assertFalse(RecipeImport.objects.exists())

    def test_file_import_review_handles_duplicates_and_photos(self):
        Dish.objects.create(owner=self.owner.user, name="Pfannkuchen")
        archive = _zip({
            "a.paprikarecipe": gzip.compress(json.dumps(PAPRIKA).encode()),
            "b.paprikarecipe": gzip.compress(json.dumps({**PAPRIKA, "name": "Waffeln"}).encode()),
            "c.paprikarecipe": gzip.compress(json.dumps({**PAPRIKA, "name": "Crêpes", "photo_data": None}).encode()),
        })
        response = self.client.post(self.url, {"art": "datei", "datei": SimpleUploadedFile("e.paprikarecipes", archive)})
        batch = RecipeImport.objects.first().batch
        review_url = reverse("lunch:dish_import_review", args=[batch])
        self.assertRedirects(response, review_url)
        page = self.client.get(review_url)
        rows = {row["draft"].data["name"]: row for row in page.context["rows"]}
        self.assertIsNotNone(rows["Pfannkuchen"]["duplicate"])
        self.assertContains(page, f'value="{rows["Waffeln"]["draft"].pk}" id="auswahl-{rows["Waffeln"]["draft"].pk}" checked')
        self.assertNotContains(page, f'id="auswahl-{rows["Pfannkuchen"]["draft"].pk}" checked')
        photo = self.client.get(reverse("lunch:dish_import_photo", args=[rows["Waffeln"]["draft"].pk]))
        self.assertEqual(photo["Content-Type"], "image/jpeg")
        response = self.client.post(review_url, {"aktion": "uebernehmen", "auswahl": [
            rows["Waffeln"]["draft"].pk, rows["Pfannkuchen"]["draft"].pk, "x²",
        ]})
        self.assertRedirects(response, reverse("lunch:dishes"))
        names = sorted(Dish.objects.filter(owner=self.owner.user).values_list("name", flat=True))
        self.assertEqual(names, ["Pfannkuchen", "Pfannkuchen (Import)", "Waffeln"])
        waffles = Dish.objects.get(name="Waffeln")
        self.assertTrue(bytes(waffles.photo).startswith(b"\xff\xd8"))
        self.assertEqual([t.name for t in waffles.tags.all()], ["Süß"])
        self.assertFalse(RecipeImport.objects.exists())

    def test_drafts_are_private(self):
        self.client.post(self.url, {"art": "text", "text": TEXT})
        draft = RecipeImport.objects.get()
        self.sign_in(self.other)
        self.assertEqual(self.client.get(reverse("lunch:dish_import_edit", args=[draft.pk])).status_code, 404)
        self.assertEqual(self.client.post(reverse("lunch:dish_import_discard", args=[draft.pk])).status_code, 404)
        self.assertRedirects(self.client.get(reverse("lunch:dish_import_review", args=[draft.batch])), reverse("lunch:dishes"))
        self.client.post(reverse("lunch:dish_import_review", args=[draft.batch]), {"aktion": "verwerfen"})
        self.assertTrue(RecipeImport.objects.filter(pk=draft.pk).exists())

    def test_discard_and_errors(self):
        response = self.client.post(self.url, {"art": "datei", "datei": SimpleUploadedFile("x.json", b"{kaputt")})
        self.assertContains(response, "Die JSON-Datei ist nicht lesbar.", status_code=400)
        response = self.client.post(self.url, {"art": "text", "text": "   "})
        self.assertEqual(response.status_code, 400)
        self.client.post(self.url, {"art": "text", "text": TEXT})
        draft = RecipeImport.objects.get()
        self.assertRedirects(self.client.post(reverse("lunch:dish_import_discard", args=[draft.pk])), reverse("lunch:dishes"))
        self.assertFalse(RecipeImport.objects.exists())

    def test_url_import_uses_page_address_and_image(self):
        page = f'<script type="application/ld+json">{json.dumps(SCHEMA)}</script>'.encode()

        def fake_fetch(url, **kwargs):
            if url.endswith("/bild.jpg"):
                return url, "image/jpeg", _jpeg()
            return "https://example.org/suppe", "text/html; charset=utf-8", page

        with patch.object(recipe_fetch, "fetch", side_effect=fake_fetch) as fetch:
            response = self.client.post(self.url, {"art": "adresse", "adresse": "https://example.org/s"})
        self.assertEqual(fetch.call_args_list[1].args[0], "https://example.org/bild.jpg")
        draft = RecipeImport.objects.get()
        self.assertRedirects(response, reverse("lunch:dish_import_edit", args=[draft.pk]))
        self.assertEqual(draft.data["source"], "https://example.org/suppe")
        self.assertIsNotNone(draft.photo)

        with patch.object(recipe_fetch, "fetch", side_effect=recipe_fetch.FetchError("Diese Adresse ist nicht öffentlich erreichbar und wird nicht abgerufen.")):
            response = self.client.post(self.url, {"art": "adresse", "adresse": "http://127.0.0.1/"})
        self.assertContains(response, "nicht öffentlich erreichbar", status_code=400)
