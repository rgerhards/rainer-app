from datetime import date
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse

from accounts.models import Account

from .models import LunchEntry


class LunchEntryTests(TestCase):
    today = date(2026, 12, 9)

    @classmethod
    def setUpTestData(cls):
        create = get_user_model().objects.create_user
        cls.owner = Account.objects.create(user=create(username="owner"))
        cls.other = Account.objects.create(user=create(username="other"))
        cls.emergency = Account.objects.create(user=create(username="not-admin"), emergency=True)

    def setUp(self):
        localdate = patch("lunch.forms.timezone.localdate", return_value=self.today)
        localdate.start()
        self.addCleanup(localdate.stop)
        self.overview_url = reverse("lunch:overview")
        self.create_url = reverse("lunch:create")
        self.sign_in(self.owner)

    def sign_in(self, account):
        self.client.force_login(account.user)
        session = self.client.session
        session["account_epoch"] = account.epoch
        session.save()

    def add_entry(self, day, meal, account=None, *, comment=""):
        return LunchEntry.objects.create(owner=(account or self.owner).user, date=day, meal=meal, comment=comment)

    def test_reminder_and_historical_entry(self):
        overview = self.client.get(self.overview_url)
        self.assertContains(overview, 'value="2026-12-09"')
        self.assertContains(overview, "Für heute fehlt noch ein Eintrag.")
        self.assertRedirects(
            self.client.post(self.create_url, {"date": "2026-11-18", "meal": "Suppe\nmit Brot"}),
            self.overview_url,
        )
        self.assertEqual(LunchEntry.objects.get().date, date(2026, 11, 18))
        self.assertEqual(LunchEntry.objects.get().meal, "Suppe\nmit Brot")
        self.assertEqual(LunchEntry.objects.get().comment, "")
        self.assertContains(self.client.get(self.overview_url), "Für heute fehlt noch ein Eintrag.")
        self.add_entry(self.today, "Pasta")
        overview = self.client.get(self.overview_url)
        self.assertNotContains(overview, "Für heute fehlt noch ein Eintrag.")
        self.assertContains(overview, "Heutigen Eintrag bearbeiten")
        self.assertEqual([entry.meal for entry in overview.context["page"]], ["Pasta", "Suppe\nmit Brot"])

    def test_create_edit_and_clear_optional_comment(self):
        comment = "Mit Brot\n<em>Vom Vortag</em>"
        data = {"date": self.today.isoformat(), "meal": "Suppe", "comment": comment}
        self.assertContains(self.client.get(self.overview_url), "Kommentar (optional)")
        self.assertRedirects(self.client.post(self.create_url, data), self.overview_url)
        entry = LunchEntry.objects.get()
        self.assertEqual(entry.comment, comment)
        overview = self.client.get(self.overview_url)
        self.assertContains(overview, 'class="lunch-comment">Mit Brot\n&lt;em&gt;Vom Vortag&lt;/em&gt;')
        self.assertNotContains(overview, "<em>Vom Vortag</em>")

        edit_url = reverse("lunch:edit", args=[entry.pk])
        self.assertEqual(self.client.get(edit_url).context["form"]["comment"].value(), comment)
        self.assertRedirects(self.client.post(edit_url, {**data, "comment": "Mit Reis"}), self.overview_url)
        entry.refresh_from_db()
        self.assertEqual((entry.meal, entry.comment), ("Suppe", "Mit Reis"))
        self.assertContains(self.client.get(self.overview_url), 'class="lunch-comment">Mit Reis')

        self.assertRedirects(self.client.post(edit_url, {**data, "comment": ""}), self.overview_url)
        entry.refresh_from_db()
        self.assertEqual(entry.comment, "")
        self.assertNotContains(self.client.get(self.overview_url), 'class="lunch-comment"')

    def test_duplicate_day_and_correction(self):
        existing = self.add_entry(self.today, "Pasta")
        self.add_entry(date(2026, 12, 8), "Kartoffeln")
        edit_url = reverse("lunch:edit", args=[existing.pk])
        duplicate = self.client.post(self.create_url, {"date": "2026-12-09", "meal": "Neuer Text"})
        self.assertContains(duplicate, "Für dieses Datum gibt es bereits einen Eintrag.")
        self.assertContains(duplicate, f'href="{edit_url}">Vorhandenen Eintrag bearbeiten')
        self.assertEqual(LunchEntry.objects.get(pk=existing.pk).meal, "Pasta")
        duplicate = self.client.post(edit_url, {"date": "2026-12-08", "meal": "Anderes Essen"})
        self.assertContains(duplicate, "Für dieses Datum gibt es bereits einen Eintrag.")
        self.assertRedirects(
            self.client.post(edit_url, {"date": "2026-12-07", "meal": "Spaghetti"}),
            self.overview_url,
        )
        existing.refresh_from_db()
        self.assertEqual((existing.date, existing.meal), (date(2026, 12, 7), "Spaghetti"))

    def test_database_enforces_one_entry_per_account_and_day(self):
        self.add_entry(self.today, "Pasta")
        self.add_entry(self.today, "Pizza", self.other)
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.add_entry(self.today, "Suppe")
        self.assertEqual(LunchEntry.objects.count(), 2)

    def test_future_date_and_empty_meal_are_rejected(self):
        response = self.client.post(self.create_url, {"date": "2026-12-10", "meal": "  "})
        self.assertContains(response, "Das Datum darf nicht in der Zukunft liegen.")
        self.assertContains(response, "Gib ein, was es zum Mittagessen gab.")
        self.assertFalse(LunchEntry.objects.exists())

    def test_other_accounts_cannot_view_or_edit_entries(self):
        other_entry = self.add_entry(self.today, "Geheimes Gericht", self.other, comment="Privater Kommentar")
        self.add_entry(date(2026, 12, 6), "Geheimes Gericht", self.other)
        edit_url = reverse("lunch:edit", args=[other_entry.pk])
        self.assertNotContains(self.client.get(self.overview_url), "Geheimes Gericht")
        self.assertNotContains(self.client.get(self.overview_url), "Privater Kommentar")
        self.assertNotContains(self.client.get(self.overview_url, {"ansicht": "lange-nicht"}), "Geheimes Gericht")
        self.assertContains(self.client.get(self.overview_url), "Für heute fehlt noch ein Eintrag.")
        self.assertEqual(self.client.get(edit_url).status_code, 404)
        self.assertEqual(self.client.post(edit_url, {"date": "2026-12-09", "meal": "Änderung"}).status_code, 404)
        self.assertRedirects(
            self.client.post(
                self.create_url,
                {"date": "2026-12-09", "meal": "Eigenes Gericht", "owner": self.other.user_id},
            ),
            self.overview_url,
        )
        self.assertEqual(LunchEntry.objects.get(owner=self.owner.user).meal, "Eigenes Gericht")
        other_entry.refresh_from_db()
        self.assertEqual(other_entry.meal, "Geheimes Gericht")

    def test_anonymous_and_emergency_accounts_are_blocked(self):
        entry = self.add_entry(self.today, "Pasta")
        edit_url = reverse("lunch:edit", args=[entry.pk])
        self.client.logout()
        self.assertRedirects(self.client.get(self.overview_url), reverse("accounts:login"))
        self.assertRedirects(self.client.get(edit_url), reverse("accounts:login"))
        self.assertRedirects(self.client.post(self.create_url), reverse("accounts:login"))
        self.sign_in(self.emergency)
        for url in (self.overview_url, edit_url):
            self.assertRedirects(
                self.client.get(url), reverse("accounts:emergency"), fetch_redirect_response=False,
            )
        self.assertEqual(self.client.post(self.create_url).status_code, 403)
        self.assertEqual(self.client.post(edit_url).status_code, 403)

    def test_history_filters_compare_complete_text_without_changing_originals(self):
        self.add_entry(date(2026, 11, 22), "Pizza", comment="Mit Freunden")
        self.add_entry(date(2026, 11, 28), "  PIZZA  ", comment="Beim Italiener")
        self.add_entry(date(2026, 11, 29), "Pizza mit Pilzen", comment="Beim Italiener")
        self.add_entry(date(2026, 11, 30), "Suppe")
        self.add_entry(date(2026, 12, 2), "Suppe")
        self.add_entry(date(2026, 12, 5), "Suppe")
        self.add_entry(date(2026, 12, 7), "PIZZA")

        def history(filter_key):
            return self.client.get(self.overview_url, {"ansicht": filter_key})

        longest = history("lange-nicht")
        self.assertEqual(
            [(item.meal, item.last_date, item.count) for item in longest.context["page"]],
            [("Suppe", date(2026, 12, 5), 3), ("PIZZA", date(2026, 12, 7), 3)],
        )
        self.assertNotContains(longest, "Pizza mit Pilzen")
        self.assertNotContains(longest, "Mit Freunden")
        self.assertNotContains(longest, "Beim Italiener")
        self.assertContains(longest, "Die Auswertung berücksichtigt nur erfasste Tage.")
        weekend = history("wochenende")
        self.assertEqual([(item.meal, item.weekend) for item in weekend.context["page"]], [("PIZZA", 2)])
        self.assertContains(weekend, "3 Einträge · 2 am Wochenende · 1 unter der Woche")
        weekday = history("werktage")
        self.assertEqual([(item.meal, item.weekday) for item in weekday.context["page"]], [("Suppe", 2)])
        self.assertEqual(LunchEntry.objects.get(date=date(2026, 11, 28)).meal, "  PIZZA  ")
        self.assertEqual(LunchEntry.objects.count(), 7)

    def test_overview_paginates_and_escapes_user_text(self):
        LunchEntry.objects.bulk_create(
            LunchEntry(owner=self.owner.user, date=date(2026, 10, day), meal=f"Essen {day}")
            for day in range(1, 32)
        )
        meal = "<script>alert(1)</script>"
        self.assertRedirects(
            self.client.post(self.create_url, {"date": "2026-12-09", "meal": meal}), self.overview_url,
        )
        first_page = self.client.get(self.overview_url, {"ansicht": "unknown"})
        self.assertNotContains(first_page, meal)
        self.assertContains(first_page, "&lt;script&gt;alert(1)&lt;/script&gt;")
        other_page = self.client.get(self.overview_url, {"seite": "2"})
        self.assertEqual([entry.meal for entry in other_page.context["page"]], ["Essen 2", "Essen 1"])
