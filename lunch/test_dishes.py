from datetime import date
from io import BytesIO
from random import Random
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from PIL import Image

from accounts.models import Account

from .models import Dish, LunchEntry


def _photo(color):
    content = BytesIO()
    image = Image.new("RGB", (4, 3), color)
    exif = image.getexif()
    exif[274] = 6
    exif[270] = "Private Beschreibung"
    image.save(content, "JPEG", exif=exif)
    return SimpleUploadedFile("foto.jpg", content.getvalue(), content_type="image/jpeg")


class DishPageTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        create = get_user_model().objects.create_user
        cls.owner = Account.objects.create(user=create(username="owner"))
        cls.other = Account.objects.create(user=create(username="other"))
        cls.emergency = Account.objects.create(user=create(username="not-admin"), emergency=True)

    def setUp(self):
        self.sign_in(self.owner)
        self.list_url = reverse("lunch:dishes")
        self.create_url = reverse("lunch:dish_create")

    def sign_in(self, account):
        self.client.force_login(account.user)
        session = self.client.session
        session["account_epoch"] = account.epoch
        session.save()

    def test_create_read_edit_and_clear_recipe(self):
        recipe = "2 Kartoffeln\n<script>alert(1)</script>"
        response = self.client.post(
            self.create_url, {"name": "  Suppe  ", "recipe": recipe, "owner": self.other.user_id},
        )
        dish = Dish.objects.get()
        detail_url = reverse("lunch:dish_detail", args=[dish.pk])
        edit_url = reverse("lunch:dish_edit", args=[dish.pk])
        self.assertRedirects(response, detail_url)
        self.assertEqual((dish.name, dish.owner, dish.recipe, dish.photo), ("Suppe", self.owner.user, recipe, None))
        self.assertContains(self.client.get(self.list_url), f'href="{detail_url}">Suppe</a>')
        detail = self.client.get(detail_url)
        self.assertContains(detail, "2 Kartoffeln\n&lt;script&gt;alert(1)&lt;/script&gt;")
        self.assertNotContains(detail, "<script>alert(1)</script>")
        self.assertNotContains(detail, "Fotos vom Mittagessen")
        self.assertEqual(self.client.get(edit_url).context["form"]["recipe"].value(), recipe)
        self.assertRedirects(
            self.client.post(edit_url, {"name": "Kartoffelsuppe", "recipe": ""}), detail_url,
        )
        dish.refresh_from_db()
        self.assertEqual((dish.name, dish.recipe), ("Kartoffelsuppe", ""))
        self.assertContains(self.client.get(detail_url), "Noch kein Rezept hinterlegt.")

    def test_duplicate_names_on_create_and_rename_are_owner_scoped(self):
        Dish.objects.create(owner=self.other.user, name="Pasta")
        self.assertEqual(self.client.post(self.create_url, {"name": "Pasta"}).status_code, 302)
        dish = Dish.objects.create(owner=self.owner.user, name="Suppe")
        response = self.client.post(self.create_url, {"name": " PASTA "})
        self.assertContains(response, "Unter diesem Namen gibt es bereits ein Gericht.")
        edit_url = reverse("lunch:dish_edit", args=[dish.pk])
        self.assertContains(
            self.client.post(edit_url, {"name": "pasta"}), "Unter diesem Namen gibt es bereits ein Gericht.",
        )
        dish.refresh_from_db()
        self.assertEqual(dish.name, "Suppe")
        self.assertEqual(self.client.post(edit_url, {"name": "SUPPE"}).status_code, 302)
        self.assertEqual(Dish.objects.count(), 3)

    def test_upload_preserve_replace_and_remove_photo(self):
        photo = _photo("red")
        original = photo.read()
        photo.seek(0)
        self.assertEqual(self.client.post(self.create_url, {"name": "Suppe", "upload": photo}).status_code, 302)
        dish = Dish.objects.get()
        entry = LunchEntry.objects.create(
            owner=self.owner.user, dish=dish, date=date(2026, 1, 1), meal="Suppe", photo=_photo("blue").read(),
        )
        LunchEntry.objects.create(owner=self.owner.user, dish=dish, date=date(2026, 1, 2), meal="Suppe")
        edit_url = reverse("lunch:dish_edit", args=[dish.pk])
        detail_url = reverse("lunch:dish_detail", args=[dish.pk])
        photo_url = reverse("lunch:dish_photo", args=[dish.pk])
        thumbnail_url = reverse("lunch:dish_thumbnail", args=[dish.pk])
        overview_url = reverse("lunch:overview")
        detail = self.client.get(detail_url)
        entry_photo_url = reverse("lunch:photo", args=[entry.pk])
        self.assertContains(detail, f'src="{photo_url}"')
        self.assertContains(detail, f'src="{entry_photo_url}"')
        self.assertContains(self.client.get(overview_url), f'src="{thumbnail_url}"')
        self.assertContains(self.client.get(edit_url), "Vorhandenes Foto entfernen")
        photo_response = self.client.get(photo_url)
        self.assertNotEqual(photo_response.content, original)
        self.assertEqual(photo_response.headers["Content-Type"], "image/jpeg")
        self.assertIn("no-store", photo_response.headers["Cache-Control"])
        self.assertEqual(photo_response.headers["X-Content-Type-Options"], "nosniff")
        with Image.open(BytesIO(photo_response.content)) as served:
            self.assertEqual((served.format, served.size), ("JPEG", (3, 4)))
            self.assertFalse(served.getexif())
        thumbnail = self.client.get(thumbnail_url)
        self.assertIn("no-store", thumbnail.headers["Cache-Control"])
        self.assertIn("private", thumbnail.headers["Cache-Control"])
        with Image.open(BytesIO(thumbnail.content)) as served:
            self.assertEqual((served.format, served.size), ("JPEG", (3, 4)))
        self.assertRedirects(self.client.post(edit_url, {"name": "Rote Suppe"}), detail_url)
        self.assertEqual(self.client.get(photo_url).content, photo_response.content)
        self.assertRedirects(self.client.post(edit_url, {"name": "Suppe", "upload": _photo("blue")}), detail_url)
        self.assertNotEqual(self.client.get(photo_url).content, photo_response.content)
        self.assertNotEqual(self.client.get(thumbnail_url).content, thumbnail.content)
        self.assertRedirects(self.client.post(edit_url, {"name": "Suppe", "remove_photo": "on"}), detail_url)
        self.assertEqual(self.client.get(photo_url).status_code, 404)
        self.assertEqual(self.client.get(thumbnail_url).status_code, 404)
        detail = self.client.get(detail_url)
        self.assertNotContains(detail, f'src="{photo_url}"')
        self.assertContains(detail, f'src="{entry_photo_url}"')
        self.assertNotContains(self.client.get(overview_url), f'src="{thumbnail_url}"')

    def test_detail_shows_photos_from_owned_entries_linked_to_dish_without_recipe(self):
        dish = Dish.objects.create(owner=self.owner.user, name="Suppe")
        other_dish = Dish.objects.create(owner=self.owner.user, name="Pizza")
        photo = _photo("red").read()
        older = LunchEntry.objects.create(
            owner=self.owner.user, dish=dish, date=date(2026, 1, 1), meal="Gemüsesuppe", photo=photo,
        )
        newer = LunchEntry.objects.create(
            owner=self.owner.user, dish=dish, date=date(2026, 1, 2), meal="Suppe", photo=photo,
        )
        LunchEntry.objects.bulk_create([
            LunchEntry(owner=self.owner.user, dish=dish, date=date(2026, 1, day), meal="Suppe")
            for day in range(3, 11)
        ])
        other_entry = LunchEntry.objects.create(
            owner=self.owner.user, dish=other_dish, date=date(2026, 1, 11), meal="Pizza", photo=photo,
        )
        foreign_entry = LunchEntry.objects.create(
            owner=self.other.user, dish=dish, date=date(2026, 1, 1), meal="Suppe", photo=photo,
        )

        detail = self.client.get(reverse("lunch:dish_detail", args=[dish.pk]))
        self.assertContains(detail, "Noch kein Rezept hinterlegt.")
        self.assertContains(detail, "Fotos vom Mittagessen")
        self.assertEqual(list(detail.context["photo_entries"]), [newer, older])
        for entry in (older, newer):
            photo_url = reverse("lunch:photo", args=[entry.pk])
            self.assertContains(detail, f'src="{photo_url}"')
            self.assertContains(detail, f'href="{photo_url}"')
        for entry in (other_entry, foreign_entry):
            self.assertNotContains(detail, reverse("lunch:photo", args=[entry.pk]))

    def test_existing_large_photo_is_optimized_on_request_and_retained_in_database(self):
        size = (2400, 2048)
        output = BytesIO()
        Image.frombytes("RGB", size, Random(42).randbytes(size[0] * size[1] * 3)).save(
            output, "JPEG", quality=88, optimize=True,
        )
        stored = output.getvalue()
        self.assertGreater(len(stored), 600_000)
        dish = Dish.objects.create(owner=self.owner.user, name="Pizza", photo=stored)
        LunchEntry.objects.create(owner=self.owner.user, dish=dish, date=date(2026, 1, 1), meal="Pizza")
        overview = self.client.get(reverse("lunch:overview"))
        thumbnail_url = reverse("lunch:dish_thumbnail", args=[dish.pk])
        self.assertContains(overview, f'src="{thumbnail_url}"')
        for route, max_edge in (("dish_photo", 2048), ("dish_thumbnail", 96)):
            response = self.client.get(reverse(f"lunch:{route}", args=[dish.pk]))
            self.assertEqual(response.status_code, 200)
            self.assertLessEqual(len(response.content), 600_000)
            with Image.open(BytesIO(response.content)) as served:
                self.assertEqual(served.format, "JPEG")
                self.assertLessEqual(max(served.size), max_edge)
        dish.refresh_from_db()
        self.assertEqual(bytes(dish.photo), stored)

        upload = SimpleUploadedFile("pizza.jpg", stored, content_type="image/jpeg")
        self.assertEqual(self.client.post(self.create_url, {"name": "Neue Pizza", "upload": upload}).status_code, 302)
        created = Dish.objects.get(name="Neue Pizza")
        self.assertLessEqual(len(created.photo), 600_000)
        with Image.open(BytesIO(created.photo)) as served:
            self.assertLessEqual(max(served.size), 2048)
        self.assertEqual(
            self.client.get(reverse("lunch:dish_photo", args=[created.pk])).content,
            bytes(created.photo),
        )

    def test_transparent_photo_is_flattened_without_enlarging_it(self):
        output = BytesIO()
        Image.new("RGBA", (30, 70), (0, 0, 0, 0)).save(output, "PNG")
        upload = SimpleUploadedFile("foto.png", output.getvalue(), content_type="image/png")
        self.assertEqual(self.client.post(self.create_url, {"name": "Pasta", "upload": upload}).status_code, 302)
        dish = Dish.objects.get()
        for route in ("dish_photo", "dish_thumbnail"):
            response = self.client.get(reverse(f"lunch:{route}", args=[dish.pk]))
            self.assertEqual(response.status_code, 200)
            with Image.open(BytesIO(response.content)) as served:
                self.assertEqual((served.format, served.size), ("JPEG", (30, 70)))
                self.assertEqual(served.getpixel((0, 0)), (255, 255, 255))

    def test_invalid_images_do_not_replace_photo(self):
        self.client.post(self.create_url, {"name": "Suppe", "upload": _photo("red")})
        dish = Dish.objects.get()
        edit_url = reverse("lunch:dish_edit", args=[dish.pk])
        invalid = SimpleUploadedFile("foto.jpg", b"keine Bilddatei", content_type="image/jpeg")
        self.assertContains(
            self.client.post(edit_url, {"name": "Suppe", "upload": invalid}), "lesbare JPEG-",
        )
        with patch("core.images.MAX_PIXELS", 8):
            self.assertContains(
                self.client.post(edit_url, {"name": "Suppe", "upload": _photo("blue")}), "50 Megapixel",
            )
        self.assertContains(
            self.client.post(edit_url, {"name": "Suppe", "upload": _photo("blue"), "remove_photo": "on"}),
            "Wähle ein neues Foto oder entferne das vorhandene.",
        )
        self.assertEqual(bytes(Dish.objects.get().photo), bytes(dish.photo))

    def test_other_accounts_cannot_view_or_change_dishes(self):
        dish = Dish.objects.create(owner=self.other.user, name="Privates Gericht", photo=b"jpeg")
        routes = ("dish_detail", "dish_photo", "dish_thumbnail", "dish_edit")
        urls = [reverse(f"lunch:{route}", args=[dish.pk]) for route in routes]
        self.assertNotContains(self.client.get(self.list_url), dish.name)
        LunchEntry.objects.create(owner=self.owner.user, dish=dish, date=date(2026, 1, 1), meal="Eigener Eintrag")
        self.assertNotContains(self.client.get(reverse("lunch:overview")), f'src="{urls[2]}"')
        for url in urls:
            self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.client.post(urls[-1], {"name": "Geändert"}).status_code, 404)
        self.assertEqual(Dish.objects.get(pk=dish.pk).name, "Privates Gericht")
        self.client.logout()
        for url in (self.list_url, self.create_url, *urls):
            self.assertRedirects(self.client.get(url), reverse("accounts:login"))
        self.sign_in(self.emergency)
        self.assertRedirects(self.client.get(self.list_url), reverse("accounts:emergency"), fetch_redirect_response=False)
        self.assertEqual(self.client.post(self.create_url, {"name": "Suppe"}).status_code, 403)
