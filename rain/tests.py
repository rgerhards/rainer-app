from datetime import datetime, timedelta
from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from core.tests.profiles import full_account
from rain.models import Measurement


def moment(text):
    return timezone.make_aware(datetime.fromisoformat(text))


class MeasurementViewTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        create = get_user_model().objects.create_user
        cls.owner = full_account(user=create(username="regen"))
        cls.other = full_account(user=create(username="anderer-regen"))

    def setUp(self):
        self.client.force_login(self.owner.user)
        session = self.client.session
        session["account_epoch"] = self.owner.epoch
        session.save()

    def measure(self, at="2026-12-30 08:00", amount="4.2", account=None, **values):
        return Measurement.objects.create(owner=(account or self.owner).user, measured_at=moment(at),
                                          amount=Decimal(amount), **values)

    def test_empty_overview_and_form_default(self):
        self.assertContains(self.client.get(reverse("rain:overview")), "Noch keine Messungen")
        page = self.client.get(reverse("rain:create"))
        self.assertNotContains(page, "Letzte Messung")
        self.assertLess(timezone.now() - page.context["form"].instance.measured_at, timedelta(minutes=2))

    def test_chart_sums_local_rain_days_and_keeps_gaps(self):
        self.measure("2026-03-29 00:01", "1.25")
        self.measure("2026-03-29 23:59", "2.75")
        self.measure("2026-03-30 00:00", "0")
        self.measure("2026-03-31 08:00", deleted=True)
        self.measure("2026-03-31 09:00", account=self.other)
        self.measure("2026-04-04 00:00", "100")
        self.measure("2026-04-03 08:00", "2")
        with patch("rain.daily.timezone", wraps=timezone) as clock:
            clock.localdate.return_value = moment("2026-04-03 10:00").date()
            response = self.client.get(reverse("rain:overview"))
        bars = response.context["chart"]
        self.assertEqual([bar["amount"] for bar in bars], [None, 4, 0, None, None, None, 2])
        self.assertEqual([bar["height"] for bar in bars], [0, 100, 0, 0, 0, 0, 50])
        self.assertContains(response, "Regen pro Tag in mm")

    def test_create_accepts_comma_point_and_zero(self):
        for at, text, amount in (("2026-12-28T08:00", "4,2", "4.2"), ("2026-12-29T08:00", "10.25", "10.25"),
                                 ("2026-12-30T08:00", "0", "0")):
            with self.subTest(text=text):
                response = self.client.post(reverse("rain:create"), {"measured_at": at, "amount": text, "note": "Hagel"})
                self.assertRedirects(response, reverse("rain:overview"))
                saved = Measurement.objects.get(measured_at=moment(at))
                self.assertEqual((saved.owner, saved.amount, saved.note), (self.owner.user, Decimal(amount), "Hagel"))
        page = self.client.get(reverse("rain:overview"))
        for text in ("4,2 mm", "10,25 mm", "0 mm"):
            self.assertContains(page, f"<td>{text}</td>", html=True)
        self.assertContains(self.client.get(reverse("rain:create")), "am 30.12.2026, 08:00 Uhr")

    def test_invalid_input_is_not_saved(self):
        self.measure()
        future = (timezone.localtime() + timedelta(days=3)).strftime("%Y-%m-%dT%H:%M")
        for at, amount, field in (
            ("2026-12-29T08:00", "-1", "amount"), ("2026-12-29T08:00", "501", "amount"),
            ("2026-12-29T08:00", "", "amount"), ("2026-12-29T08:00", "1,234", "amount"),
            ("2021-12-29T08:00", "1", "measured_at"), (future, "1", "measured_at"),
            ("2026-12-30T08:00", "1", "measured_at"),
        ):
            with self.subTest(at=at, amount=amount):
                response = self.client.post(reverse("rain:create"), {"measured_at": at, "amount": amount})
                self.assertEqual(response.status_code, 200)
                self.assertIn(field, response.context["form"].errors)
        self.assertEqual(Measurement.objects.count(), 1)

    def test_amount_counts_for_the_local_day_before(self):
        # 00:30 Ortszeit liegt in UTC noch am Vortag.
        self.assertEqual(self.measure("2026-12-30 00:30").rain_day.isoformat(), "2026-12-29")
        self.assertEqual(self.measure("2026-03-30 08:00").rain_day.isoformat(), "2026-03-29")

    def test_snow_is_optional_and_depth_implies_cover(self):
        for at, values, expected, text in (
            ("2026-12-28T08:00", {}, (None, False), "–"),
            ("2026-12-29T08:00", {"snow_cover": "on"}, (None, True), "liegt"),
            ("2026-12-30T08:00", {"snow_depth": "3,5"}, (Decimal("3.5"), True), "3,5 cm"),
        ):
            with self.subTest(at=at):
                self.client.post(reverse("rain:create"), {"measured_at": at, "amount": "1", **values})
                row = Measurement.objects.get(measured_at=moment(at))
                self.assertEqual((row.snow_depth, row.snow_cover), expected)
                self.assertContains(self.client.get(reverse("rain:overview")), f"<td>{text}</td>", html=True)
        response = self.client.post(reverse("rain:create"), {
            "measured_at": "2026-12-27T08:00", "amount": "1", "snow_depth": "301", "note": "x" * 2001})
        self.assertEqual(set(response.context["form"].errors), {"snow_depth", "note"})

    def test_old_snow_cover_needs_a_depth(self):
        data = {"measured_at": "2023-06-30T08:00", "amount": "1", "snow_cover": "on"}
        response = self.client.post(reverse("rain:create"), data)
        self.assertEqual(set(response.context["form"].errors), {"snow_depth"})
        self.assertRedirects(self.client.post(reverse("rain:create"), {**data, "snow_depth": "2"}), reverse("rain:overview"))

    def test_new_snow_is_only_offered_for_old_measurements(self):
        self.assertNotContains(self.client.get(reverse("rain:create")), "Neuschnee")
        row = self.measure("2023-01-20 08:00", new_snow=Decimal("4"))
        self.assertContains(self.client.get(reverse("rain:edit", args=[row.pk])), "Neuschnee in cm")

    def test_edit_and_delete_needs_post(self):
        row = self.measure("2026-12-30 08:00:17")
        page = self.client.get(reverse("rain:edit", args=[row.pk]))
        self.assertContains(page, 'value="4,20"')
        self.assertContains(page, "2026-12-30T08:00:17")
        self.client.post(reverse("rain:edit", args=[row.pk]), {"measured_at": "2026-12-30T08:00:17", "amount": "5"})
        row.refresh_from_db()
        self.assertEqual((row.amount, row.measured_at), (5, moment("2026-12-30 08:00:17")))
        url = reverse("rain:delete", args=[row.pk])
        self.assertContains(self.client.get(url), "5 mm endgültig löschen")
        self.assertTrue(Measurement.objects.exists())
        self.assertRedirects(self.client.post(url), reverse("rain:overview"))
        self.assertFalse(Measurement.objects.exists())

    def test_other_accounts_are_private(self):
        row = self.measure(account=self.other, amount="77.7", note="fremd")
        self.client.post(reverse("dashboard_settings"), {"options": ["rain.latest"], "layout": "full"})
        for name in ("rain:overview", "rain:create", "home"):
            self.assertNotContains(self.client.get(reverse(name)), "77,7")
        self.assertContains(self.client.get(reverse("home")), "Noch keine Messung")
        for name in ("rain:edit", "rain:delete"):
            for call in (self.client.get, self.client.post):
                self.assertEqual(call(reverse(name, args=[row.pk])).status_code, 404)
        # Derselbe Zeitpunkt ist in einem anderen Konto frei.
        self.client.post(reverse("rain:create"), {"measured_at": "2026-12-30T08:00", "amount": "1"})
        self.assertEqual(Measurement.objects.filter(owner=self.owner.user).count(), 1)

    def test_pagination(self):
        for day in range(1, 32):
            self.measure(f"2026-10-{day:02} 08:00")
        self.assertContains(self.client.get(reverse("rain:overview")), "Seite 1 von 2")
        self.assertContains(self.client.get(reverse("rain:overview") + "?seite=2"), "01.10.2026, 08:00")

    def test_home_offers_module_action_and_card(self):
        self.measure()
        self.client.post(reverse("dashboard_settings"), {
            "modules": ["rain"], "options": ["rain.create", "rain.latest"], "layout": "full"})
        home = self.client.get(reverse("home"))
        self.assertContains(home, f'href="{reverse("rain:create")}"')
        self.assertContains(home, "4,2 mm")

    def test_module_can_be_switched_off(self):
        self.owner.module_keys = ["water"]
        self.owner.save(update_fields=["module_keys"])
        self.assertEqual(self.client.get(reverse("rain:overview")).status_code, 404)
