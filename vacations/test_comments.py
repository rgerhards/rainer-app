from datetime import date
from unittest import SkipTest

from django.apps import apps
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from accounts.models import Account

if not apps.is_installed("vacations"):
    raise SkipTest("Urlaubshistorie ist in diesem Lauf deaktiviert.")

from .models import Vacation, VacationSource


class VacationCommentTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        users = get_user_model().objects
        cls.owner = Account.objects.create(user=users.create_user("reisen"))
        cls.other = Account.objects.create(user=users.create_user("andere-reisen"))
        cls.source = VacationSource.objects.create(
            owner=cls.owner.user, title="Quelle", text="Reise", checksum="a" * 64,
        )
        cls.vacation = Vacation.objects.create(
            source=cls.source, first_line=1, last_line=1, destination="Rundreise",
            start_date=date(2025, 6, 12), end_date=date(2025, 6, 15),
            notes="Importierte Originalnotiz",
        )
        cls.detail_url = reverse("vacations:detail", args=[cls.vacation.pk])

    def login(self, account):
        self.client.force_login(account.user)
        session = self.client.session
        session["account_epoch"] = account.epoch
        session.save()

    def save_comment(self, text, day="", **data):
        return self.client.post(self.detail_url, {
            "action": "save-comment", "text": text, "day": day, **data,
        })

    def test_general_and_multiple_daily_comments_leave_original_notes_intact(self):
        self.login(self.owner)
        for text, day in (
            ("Kommentar zur ganzen Reise", ""),
            ("Wanderung am Vormittag", "2025-06-13"),
            ("Später am See <Test>", "2025-06-13"),
        ):
            self.assertRedirects(self.save_comment(text, day), f"{self.detail_url}#reisetagebuch")
        comments = self.vacation.comments
        self.assertEqual(comments.filter(day=None).get().text, "Kommentar zur ganzen Reise")
        self.assertEqual(comments.filter(day=date(2025, 6, 13)).count(), 2)
        self.vacation.refresh_from_db()
        self.assertEqual(self.vacation.notes, "Importierte Originalnotiz")
        page = self.client.get(self.detail_url)
        self.assertContains(page, 'id="reisetagebuch"')
        self.assertContains(page, "Kommentar zur ganzen Reise")
        self.assertContains(page, "Wanderung am Vormittag")
        self.assertContains(page, "Später am See &lt;Test&gt;")

    def test_comment_can_be_edited_and_removed(self):
        self.login(self.owner)
        self.assertRedirects(self.save_comment("Ein erster Eintrag"), f"{self.detail_url}#reisetagebuch")
        comment = self.vacation.comments.get()
        self.assertRedirects(
            self.save_comment("Korrigierter Eintrag", "2025-06-14", comment_id=comment.pk),
            f"{self.detail_url}#reisetagebuch",
        )
        self.assertEqual(self.vacation.comments.count(), 1)
        comment.refresh_from_db()
        self.assertEqual(comment.text, "Korrigierter Eintrag")
        self.assertEqual(comment.day, date(2025, 6, 14))
        self.assertRedirects(
            self.client.post(self.detail_url, {"action": "remove-comment", "comment_id": comment.pk}),
            f"{self.detail_url}#reisetagebuch",
        )
        self.assertFalse(self.vacation.comments.exists())

    def test_invalid_comment_is_not_saved(self):
        self.login(self.owner)
        for text, day in (
            ("Zu früh", "2025-06-11"),
            ("Zu spät", "2025-06-16"),
            ("Ungültiges Datum", "2025-06-31"),
            (" ", "2025-06-12"),
            ("a" * 5001, "2025-06-15"),
        ):
            with self.subTest(day=day, text_length=len(text)):
                response = self.save_comment(text, day)
                self.assertEqual(response.status_code, 200)
                self.assertTrue(response.context["comment_form"].errors)
        self.assertFalse(self.vacation.comments.exists())

    def test_optional_comment_date_on_trip_of_unknown_dates(self):
        self.login(self.owner)
        undated = Vacation.objects.create(source=self.source, first_line=2, last_line=2)
        url = reverse("vacations:detail", args=[undated.pk])
        self.assertRedirects(
            self.client.post(url, {"action": "save-comment", "text": "Spontaner Ausflug", "day": ""}),
            f"{url}#reisetagebuch",
        )
        self.assertIsNone(undated.comments.get().day)
        self.assertRedirects(
            self.client.post(url, {
                "action": "save-comment", "text": "Besuch am See", "day": "2025-06-13",
            }),
            f"{url}#reisetagebuch",
        )
        self.assertEqual(undated.comments.get(text="Besuch am See").day, date(2025, 6, 13))

    def test_comment_belongs_to_its_trip_and_owner(self):
        second = Vacation.objects.create(source=self.source, first_line=2, last_line=2)
        comment = self.vacation.comments.create(text="Persönlicher Eintrag")
        actions = (
            {"action": "save-comment", "text": "Geändert", "day": "", "comment_id": comment.pk},
            {"action": "remove-comment", "comment_id": comment.pk},
        )
        self.login(self.owner)
        second_url = reverse("vacations:detail", args=[second.pk])
        for payload in actions:
            self.assertEqual(self.client.post(second_url, payload).status_code, 404)
        self.login(self.other)
        self.assertEqual(self.client.get(self.detail_url).status_code, 404)
        self.assertEqual(self.save_comment("Fremder Eintrag").status_code, 404)
        for payload in actions:
            self.assertEqual(self.client.post(self.detail_url, payload).status_code, 404)
        comment.refresh_from_db()
        self.assertEqual(comment.text, "Persönlicher Eintrag")
        self.assertFalse(second.comments.exists())
