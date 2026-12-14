import json
from datetime import date
from fractions import Fraction

from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from accounts.models import Account

from .models import Dish, DishTag, LunchEntry
from .recipes import format_quantity, scale_ingredient, scaled_ingredients


class ScalingTests(SimpleTestCase):
    def scaled(self, line, factor):
        item = scale_ingredient(line, Fraction(factor))
        return f"{item.quantity} {item.rest}" if item.scaled else item.text

    def test_common_quantities(self):
        self.assertEqual(self.scaled("200 g Mehl", 2), "400 g Mehl")
        self.assertEqual(self.scaled("200g Mehl", Fraction(1, 2)), "100 g Mehl")
        self.assertEqual(self.scaled("1,5 l Milch", 2), "3 l Milch")
        self.assertEqual(self.scaled("1/2 TL Salz", 2), "1 TL Salz")
        self.assertEqual(self.scaled("½ Zitrone", 3), "1 ½ Zitrone")
        self.assertEqual(self.scaled("1 ½ EL Öl", 2), "3 EL Öl")
        self.assertEqual(self.scaled("2-3 Eier", 2), "4–6 Eier")
        self.assertEqual(self.scaled("1 Prise Salz", Fraction(1, 3)), "⅓ Prise Salz")
        self.assertEqual(self.scaled("3 Eier", Fraction(1, 4)), "¾ Eier")
        self.assertEqual(self.scaled("1 Ei", Fraction(3, 5)), "0,6 Ei")
        self.assertEqual(self.scaled("150 ml Sahne", Fraction(5, 4)), "188 ml Sahne")
        self.assertEqual(self.scaled("1 1/2 TL Salz", 2), "3 TL Salz")
        self.assertEqual(self.scaled("1.000 g Mehl", 2), "2000 g Mehl")
        self.assertEqual(self.scaled("1.5 l Wasser", 2), "3 l Wasser")
        self.assertEqual(self.scaled("1 Prise Salz", Fraction(1, 16)), "0,06 Prise Salz")
        self.assertEqual(self.scaled("9" * 5000 + " g", 2), "9" * 5000 + " g")

    def test_lines_without_leading_amount_are_kept(self):
        self.assertEqual(self.scaled("Salz und Pfeffer", 2), "Salz und Pfeffer")
        self.assertEqual(self.scaled("1/0 Unsinn", 2), "1/0 Unsinn")
        self.assertEqual(format_quantity(Fraction(0)), "0")

    def test_same_servings_does_not_rewrite(self):
        items = scaled_ingredients(["200 g Mehl"], 4, 4)
        self.assertFalse(items[0].scaled)


class RecipeLibraryTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        create = get_user_model().objects.create_user
        cls.owner = Account.objects.create(user=create(username="owner"))
        cls.other = Account.objects.create(user=create(username="other"))

    def setUp(self):
        self.client.force_login(self.owner.user)
        session = self.client.session
        session["account_epoch"] = self.owner.epoch
        session.save()

    def create(self, **data):
        payload = {"name": "Linsensuppe", "servings": "4", "total_minutes": "45",
                   "ingredients": "200 g Linsen\n- 1 Zwiebel\nSalz",
                   "steps": "1. Zwiebel schneiden\n\n2) Linsen kochen", "tag_names": "Suppe, vegetarisch, suppe",
                   "source": "https://example.org/linsen", "recipe": "Mit Essig abschmecken."}
        payload.update(data)
        response = self.client.post(reverse("lunch:dish_create"), payload)
        self.assertEqual(response.status_code, 302, getattr(response, "context", None) and response.context["form"].errors)
        return Dish.objects.get(owner=self.owner.user, name=payload["name"])

    def test_create_structured_recipe_and_show_it(self):
        dish = self.create()
        self.assertEqual((dish.servings, dish.total_minutes), (4, 45))
        self.assertEqual(sorted(t.name for t in dish.tags.all()), ["Suppe", "vegetarisch"])
        self.assertEqual(dish.ingredient_lines, ["200 g Linsen", "1 Zwiebel", "Salz"])
        self.assertEqual(dish.step_lines, ["Zwiebel schneiden", "Linsen kochen"])
        detail = self.client.get(reverse("lunch:dish_detail", args=[dish.pk]))
        self.assertContains(detail, "<li>Zwiebel schneiden</li>", html=True)
        self.assertContains(detail, 'href="https://example.org/linsen" rel="noopener noreferrer nofollow"')
        self.assertContains(detail, "Mit Essig abschmecken.")
        self.assertContains(detail, "Noch nicht als Mittagessen eingetragen.")

    def test_scaling_on_detail_and_cook_mode(self):
        dish = self.create()
        detail = self.client.get(reverse("lunch:dish_detail", args=[dish.pk]), {"portionen": "2"})
        self.assertContains(detail, "<strong>100</strong> g Linsen", html=True)
        self.assertContains(detail, "<strong>½</strong> Zwiebel", html=True)
        self.assertContains(detail, "Umgerechnet von 4 auf 2 Portionen.")
        self.assertEqual(
            self.client.get(reverse("lunch:dish_detail", args=[dish.pk]), {"portionen": "999"}).context["servings"], 99,
        )
        self.assertEqual(
            self.client.get(reverse("lunch:dish_detail", args=[dish.pk]), {"portionen": "x"}).context["servings"], 4,
        )
        cook = self.client.get(reverse("lunch:dish_cook", args=[dish.pk]), {"portionen": "8"})
        self.assertContains(cook, "Zutaten für 8 Portionen")
        self.assertContains(cook, "<strong>400</strong>", html=True)
        self.assertContains(cook, "Schritt 2")

    def test_invalid_servings_and_too_many_tags(self):
        response = self.client.post(reverse("lunch:dish_create"), {
            "name": "X", "servings": "0", "tag_names": ",".join(f"t{i}" for i in range(13)),
        })
        self.assertEqual(response.status_code, 200)
        self.assertIn("servings", response.context["form"].errors)
        self.assertIn("tag_names", response.context["form"].errors)
        self.assertFalse(Dish.objects.exists())

    def test_editing_tags_removes_unused_tags(self):
        dish = self.create()
        edit_url = reverse("lunch:dish_edit", args=[dish.pk])
        self.assertEqual(self.client.get(edit_url).context["form"]["tag_names"].value(), "Suppe, vegetarisch")
        self.client.post(edit_url, {"name": dish.name, "tag_names": "schnell"})
        self.assertEqual(list(DishTag.objects.filter(owner=self.owner.user).values_list("name", flat=True)), ["schnell"])

    def test_search_tags_favorites_and_isolation(self):
        soup = self.create()
        self.create(name="Pfannkuchen", ingredients="250 g Mehl\n3 Eier", tag_names="süß", favorite="on", steps="")
        foreign = Dish.objects.create(owner=self.other.user, name="Linsensalat", ingredients="Linsen")
        foreign_tag = DishTag.objects.create(owner=self.other.user, name="Suppe")
        foreign.tags.add(foreign_tag)
        url = reverse("lunch:dishes")

        def names(**params):
            return [d.name for d in self.client.get(url, params).context["page"]]

        self.assertEqual(names(q="linsen"), ["Linsensuppe"])
        self.assertEqual(names(q="MEHL"), ["Pfannkuchen"])
        self.assertEqual(names(q="vegetarisch"), ["Linsensuppe"])
        self.assertEqual(names(q="suppe linsen"), ["Linsensuppe"])
        self.assertEqual(names(q="nichts"), [])
        self.assertEqual(names(ansicht="favoriten"), ["Pfannkuchen"])
        tag = soup.tags.get(name="Suppe")
        self.assertEqual(names(schlagwort=tag.pk), ["Linsensuppe"])
        self.assertEqual(names(schlagwort=foreign_tag.pk), ["Linsensuppe", "Pfannkuchen"])
        self.assertEqual(names(ansicht="unbekannt"), ["Linsensuppe", "Pfannkuchen"])
        self.assertEqual(names(schlagwort="²"), ["Linsensuppe", "Pfannkuchen"])
        self.assertEqual(self.client.get(reverse("lunch:overview"), {"gericht": "²"}).status_code, 200)
        response = self.client.get(url)
        self.assertNotContains(response, "Linsensalat")
        self.assertEqual(self.client.get(reverse("lunch:dish_detail", args=[foreign.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse("lunch:dish_cook", args=[foreign.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse("lunch:dish_export", args=[foreign.pk])).status_code, 404)
        self.assertEqual(self.client.post(reverse("lunch:dish_favorite", args=[foreign.pk]), {"favorit": "1"}).status_code, 404)
        self.assertEqual(self.client.post(reverse("lunch:dish_delete", args=[foreign.pk])).status_code, 404)
        self.assertTrue(Dish.objects.filter(pk=foreign.pk).exists())

    def test_history_order_and_counts(self):
        soup = self.create()
        cake = self.create(name="Kuchen", tag_names="")
        never = self.create(name="Nie gegessen", tag_names="")
        for day in (date(2026, 1, 1), date(2026, 3, 1)):
            LunchEntry.objects.create(owner=self.owner.user, date=day, meal="Linsensuppe", dish=soup)
        LunchEntry.objects.create(owner=self.owner.user, date=date(2026, 2, 1), meal="Kuchen", dish=cake)
        page = self.client.get(reverse("lunch:dishes"), {"ansicht": "lange-nicht"}).context["page"]
        self.assertEqual([d.name for d in page], ["Nie gegessen", "Kuchen", "Linsensuppe"])
        self.assertEqual({d.name: d.eaten_count for d in page}, {"Nie gegessen": 0, "Kuchen": 1, "Linsensuppe": 2})
        detail = self.client.get(reverse("lunch:dish_detail", args=[soup.pk]))
        self.assertContains(detail, "2-mal, zuletzt am")
        self.assertContains(detail, reverse("lunch:overview") + f"?gericht={soup.pk}")
        self.assertEqual(never.pk, self.client.get(reverse("lunch:dishes"), {"ansicht": "neu"}).context["page"][0].pk)

    def test_prefill_lunch_entry_from_dish(self):
        dish = self.create()
        foreign = Dish.objects.create(owner=self.other.user, name="Fremd")
        form = self.client.get(reverse("lunch:overview"), {"gericht": dish.pk}).context["form"]
        self.assertEqual(form["meal"].value(), "Linsensuppe")
        form = self.client.get(reverse("lunch:overview"), {"gericht": foreign.pk}).context["form"]
        self.assertFalse(form["meal"].value())

    def test_favorite_toggle(self):
        dish = self.create()
        url = reverse("lunch:dish_favorite", args=[dish.pk])
        self.assertEqual(self.client.get(url).status_code, 405)
        self.client.post(url, {"favorit": "1"})
        dish.refresh_from_db()
        self.assertTrue(dish.favorite)
        self.client.post(url, {"favorit": "0"})
        dish.refresh_from_db()
        self.assertFalse(dish.favorite)

    def test_export_schema_org(self):
        dish = self.create()
        response = self.client.get(reverse("lunch:dish_export", args=[dish.pk]))
        self.assertEqual(response["Content-Disposition"], 'attachment; filename="linsensuppe.json"')
        data = json.loads(response.content)
        self.assertEqual(data["@type"], "Recipe")
        self.assertEqual(data["recipeYield"], "4 Portionen")
        self.assertEqual(data["totalTime"], "PT45M")
        self.assertEqual(data["recipeIngredient"], ["200 g Linsen", "1 Zwiebel", "Salz"])
        self.assertEqual(data["recipeInstructions"][1], {"@type": "HowToStep", "text": "Linsen kochen"})
        self.assertEqual(data["keywords"], "Suppe, vegetarisch")
        self.assertEqual(data["url"], "https://example.org/linsen")
        Dish.objects.create(owner=self.other.user, name="Fremd")
        everything = json.loads(self.client.get(reverse("lunch:dish_export_all")).content)
        self.assertEqual([item["name"] for item in everything], ["Linsensuppe"])

    def test_non_url_source_is_not_linked(self):
        dish = self.create(source="javascript:alert(1)")
        detail = self.client.get(reverse("lunch:dish_detail", args=[dish.pk]))
        self.assertNotContains(detail, 'href="javascript:')
        self.assertContains(detail, "Quelle: javascript:alert(1)")

    def test_delete_keeps_lunch_entries(self):
        dish = self.create()
        entry = LunchEntry.objects.create(owner=self.owner.user, date=date(2026, 1, 1), meal="Linsensuppe", dish=dish)
        url = reverse("lunch:dish_delete", args=[dish.pk])
        self.assertContains(self.client.get(url), "Mittagessen-Einträge mit diesem Gericht (1)")
        self.assertRedirects(self.client.post(url), reverse("lunch:dishes"))
        entry.refresh_from_db()
        self.assertIsNone(entry.dish)
        self.assertFalse(DishTag.objects.exists())
