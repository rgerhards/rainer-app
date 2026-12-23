from datetime import date
from hashlib import sha256
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import SkipTest

from django.apps import apps
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from accounts.models import Account

if not apps.is_installed("vacations"):
    raise SkipTest("Urlaubshistorie ist in diesem Lauf deaktiviert.")

from .import_history import read_history
from .models import Vacation, VacationSource


class VacationParserTests(SimpleTestCase):
    def test_entire_source_is_partitioned_without_guessing_doubtful_dates(self):
        raw = (
            "\ufeff\r\n"
            "1983 Beispielort\r\n\r\n"
            "24.3.1993 - 28.3.1993 Testregion\r\n"
            "2004-12-27\r\nbis\r\n2005-01-03\r\n"
            "Beschreibung für den Jahreswechsel\r\n"
            "2007-09-11 bis -20 Testdorf\r\n"
            "2020-03??? Ungefähre Reise\r\n"
            "2021-08-20 bis 2021-08-03 Widerspruch\r\n\r\n"
            "Undatierte Randnotiz\r\n"
            "2024-07-14? Vielleicht\r\n"
            "2025-01-01 bis 2025-01-03 Teststadt\r\n"
            "2025-01-01 bis 2025-01-03 Teststadt\r\n"
        ).encode("utf-8")
        text, checksum, entries = read_history(raw)
        lines = text.splitlines(keepends=True)
        rebuilt = "".join(
            "".join(lines[entry.first_line - 1:entry.last_line]) for entry in entries
        ).encode("utf-8")
        self.assertEqual(rebuilt, raw)
        self.assertEqual(checksum, sha256(raw).hexdigest())
        self.assertEqual(len(entries), 10)
        self.assertEqual(entries[0].year, 1983)
        self.assertIsNone(entries[0].start_date)
        self.assertEqual(entries[1].end_date, date(1993, 3, 28))
        self.assertEqual(entries[2].end_date, date(2005, 1, 3))
        self.assertEqual(entries[3].end_date, date(2007, 9, 20))
        self.assertEqual(entries[4].period, "2020-03???")
        self.assertIsNone(entries[4].start_date)
        self.assertIn("vor dem Beginn", entries[5].import_note)
        self.assertIsNone(entries[5].end_date)
        self.assertIsNone(entries[6].year)
        self.assertIsNone(entries[7].start_date)
        self.assertIn("Identischer Quellabschnitt", entries[8].import_note)
        self.assertIn("Identischer Quellabschnitt", entries[9].import_note)


class VacationImportTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        users = get_user_model().objects
        cls.owner = Account.objects.create(user=users.create_user("person"))
        cls.other = Account.objects.create(user=users.create_user("andere-person"))

    def login(self, account):
        self.client.force_login(account.user)
        session = self.client.session
        session["account_epoch"] = account.epoch
        session.save()

    def test_overview_sorts_trips_and_preserves_the_status_filter(self):
        source = VacationSource.objects.create(
            owner=self.owner.user, title="Testquelle", text="", checksum="a" * 64,
        )
        undated, recent, earlier, oldest, year_only = Vacation.objects.bulk_create([
            Vacation(source=source, first_line=1, last_line=1),
            Vacation(source=source, first_line=2, last_line=2, year=2025, start_date=date(2025, 6, 1)),
            Vacation(source=source, first_line=3, last_line=3, year=2025, start_date=date(2025, 2, 1)),
            Vacation(source=source, first_line=4, last_line=4, year=2005, status=Vacation.Status.CONFIRMED),
            Vacation(source=source, first_line=5, last_line=5, year=2025),
        ])
        self.login(self.owner)
        overview = reverse("vacations:overview")

        for query in ({}, {"sort": "invalid"}):
            response = self.client.get(overview, query)
            self.assertEqual(response.context["entries"], [recent, earlier, year_only, oldest, undated])
            self.assertEqual(response.context["active_sort"], "newest")

        response = self.client.get(overview, {"sort": "oldest"})
        self.assertEqual(response.context["entries"], [oldest, earlier, recent, year_only, undated])

        response = self.client.get(overview, {"sort": "oldest", "status": "pending"})
        self.assertEqual(response.context["entries"], [earlier, recent, year_only, undated])
        self.assertContains(response, "Alle (5)")
        self.assertContains(response, "Bestätigt (1)")
        self.assertContains(response, "Zu prüfen (4)")
        self.assertContains(response, f'href="{overview}?sort=newest&amp;status=pending"')
        self.assertContains(response, f'href="{overview}?sort=oldest&amp;status=confirmed"')
        self.assertContains(response, f'href="{overview}?sort=oldest"')

        response = self.client.get(overview, {"status": "note"})
        self.assertContains(response, "Für diesen Status sind keine Einträge vorhanden.")
        self.assertContains(response, "Alle (5)")

    def test_preview_repeat_review_and_private_original_download(self):
        raw = (
            "2005-04-03 bis 2005-04-04 Beispielreise\r\n"
            "Originaltext mit <em>Markup</em>\r\n"
        ).encode()
        with TemporaryDirectory() as directory:
            fixture = Path(directory) / "fixture.txt"
            fixture.write_bytes(raw)
            output = StringIO()
            call_command("import_vacation_history", self.owner.user.username, str(fixture), stdout=output)
            self.assertIn("2/2 Quellzeilen", output.getvalue())
            self.assertFalse(VacationSource.objects.exists())
            for _ in range(2):
                call_command(
                    "import_vacation_history", self.owner.user.username, str(fixture), "--apply", stdout=output,
                )
        self.assertEqual(VacationSource.objects.count(), 1)
        entry = Vacation.objects.get()
        self.assertEqual(entry.status, Vacation.Status.PENDING)
        overview = reverse("vacations:overview")
        review = reverse("vacations:review", args=[entry.pk])
        original = reverse("vacations:original", args=[entry.source_id])

        self.login(self.other)
        self.assertNotContains(self.client.get(overview), "Beispielreise")
        self.assertEqual(self.client.get(review).status_code, 404)
        self.assertEqual(self.client.post(review, {"status": Vacation.Status.DUPLICATE}).status_code, 404)
        self.assertEqual(self.client.get(original).status_code, 404)

        self.login(self.owner)
        self.assertContains(self.client.get(review), "Originaltext mit &lt;em&gt;Markup&lt;/em&gt;")
        self.assertEqual(b"".join(self.client.get(original).streaming_content), raw)
        data = {
            "destination": "Korrigierter Titel",
            "start_date": "2005-04-03",
            "end_date": "2005-04-02",
            "status": Vacation.Status.CONFIRMED,
        }
        self.assertContains(self.client.post(review, data), "darf nicht davor liegen")
        entry.refresh_from_db()
        self.assertEqual(entry.status, Vacation.Status.PENDING)
        self.assertRedirects(
            self.client.post(review, {**data, "end_date": "2005-04-04"}),
            f"{overview}#reise-{entry.pk}",
        )
        entry.refresh_from_db()
        self.assertEqual(entry.year, 2005)
        self.assertEqual(entry.status, Vacation.Status.CONFIRMED)
        self.assertContains(self.client.get(f"{overview}?status=confirmed"), "Korrigierter Titel")
        self.assertNotContains(self.client.get(f"{overview}?status=pending"), "Korrigierter Titel")
        self.assertEqual(b"".join(self.client.get(original).streaming_content), raw)

    def test_additional_trip_retains_source_excerpt_and_survives_retry(self):
        source = VacationSource.objects.create(
            owner=self.owner.user,
            title="Testquelle",
            text="Erste Reise und zweite Reise im selben Abschnitt\n",
            checksum="a" * 64,
        )
        entry = Vacation.objects.create(source=source, first_line=1, last_line=1, destination="Erste Reise")
        additional = reverse("vacations:additional", args=[entry.pk])
        self.login(self.other)
        self.assertEqual(self.client.get(additional).status_code, 404)
        self.assertEqual(self.client.post(additional, {"destination": "Zweite Reise"}).status_code, 404)
        self.login(self.owner)
        self.assertContains(self.client.get(additional), source.text)
        self.assertEqual(Vacation.objects.count(), 1)

        data = {"destination": "Zweite Reise", "year": 2008, "status": Vacation.Status.CONFIRMED}
        self.assertEqual(self.client.post(additional, data).status_code, 302)
        extra = Vacation.objects.get(destination="Zweite Reise")
        self.assertEqual((extra.source_id, extra.first_line, extra.last_line), (source.pk, 1, 1))
        self.assertEqual(extra.status, Vacation.Status.CONFIRMED)
        self.assertRedirects(
            self.client.post(additional, data),
            f"{reverse('vacations:overview')}#reise-{extra.pk}",
        )
        self.assertEqual(Vacation.objects.count(), 2)
