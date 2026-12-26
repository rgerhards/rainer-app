from datetime import datetime, time, timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import Account

from .models import Task


class DayPreviewTests(TestCase):
    def setUp(self):
        self.owner = get_user_model().objects.create_user("preview-owner")
        self.other = get_user_model().objects.create_user("another-account")
        account = Account.objects.create(user=self.owner)
        self.client.force_login(self.owner)
        session = self.client.session
        session["account_epoch"] = account.epoch
        session.save()
        self.url = reverse("tasks:day_preview")
        self.now = timezone.make_aware(datetime(2026, 12, 26, 10))
        self.today = self.now.date()
        clock = patch("django.utils.timezone.now", return_value=self.now)
        clock.start()
        self.addCleanup(clock.stop)

    def test_today_limits_preview_and_respects_deferrals_and_owners(self):
        Task.objects.create(owner=self.other, title="Fremdtitel", due=self.today - timedelta(days=3))
        Task.objects.create(owner=self.owner, title="Snooze", due=self.today, revisit=self.today, revisit_time=time(11))
        late = Task.objects.create(owner=self.owner, title="Frist gestern", due=self.today - timedelta(days=1))
        Task.objects.create(owner=self.owner, title="Frist abgelaufen", due=self.today, due_time=time(9))
        Task.objects.create(owner=self.owner, title="Frist später", due=self.today, due_time=time(16))
        Task.objects.create(owner=self.owner, title="Frist ohne Uhrzeit", due=self.today)

        response = self.client.get(self.url, {"tag": "ungültig"}, secure=True)
        self.assertIn("no-store", response.headers["Cache-Control"])
        self.assertEqual(response.headers["X-Rainer-Task-Preview"], "1")
        self.assertContains(response, 'class="day-row"', count=3)
        self.assertContains(response, f'{reverse("tasks:edit", args=[late.pk])}?liste=overdue')
        self.assertContains(response, "Frist abgelaufen")
        self.assertContains(response, "Überfällig · 09:00")
        self.assertContains(response, "Fällig · 16:00")
        self.assertContains(response, "Weitere Aufgaben")
        for title in ("Fremdtitel", "Snooze", "Frist ohne Uhrzeit"):
            self.assertNotContains(response, title)

        home = self.client.get(reverse("home"), secure=True)
        self.assertNotContains(home, "Frist abgelaufen")

    def test_past_shows_due_and_completed_future_shows_due_and_revisit(self):
        yesterday = self.today - timedelta(days=1)
        tomorrow = self.today + timedelta(days=1)
        done_at = timezone.make_aware(datetime.combine(yesterday, time(11, 15)))
        Task.objects.create(owner=self.owner, title="Damals fällig", due=yesterday)
        Task.objects.create(owner=self.owner, title="Gestern abgeschlossen", completed_at=done_at)
        Task.objects.create(owner=self.owner, title="Morgen fällig", due=tomorrow, due_time=time(16))
        Task.objects.create(owner=self.owner, title="Erneut ansehen", revisit=tomorrow, revisit_time=time(8))

        past = self.client.get(self.url, {"tag": yesterday.isoformat()}, secure=True)
        self.assertContains(past, "Damals fällig")
        self.assertContains(past, "Gestern abgeschlossen")
        self.assertContains(past, "Erledigt · 11:15")
        self.assertContains(past, f'{reverse("tasks:index")}?liste=completed')
        self.assertNotContains(past, "Morgen fällig")

        future = self.client.get(self.url, {"tag": tomorrow.isoformat()}, secure=True)
        self.assertContains(future, "Morgen fällig")
        self.assertContains(future, "Erneut ansehen")
        self.assertContains(future, "Wiedervorlage · 08:00")
        self.assertNotContains(future, "Gestern abgeschlossen")

    def test_anonymous_requests_redirect(self):
        self.client.logout()
        response = self.client.get(self.url, secure=True)
        self.assertEqual(response.status_code, 302)
        self.assertNotIn("X-Rainer-Task-Preview", response.headers)
