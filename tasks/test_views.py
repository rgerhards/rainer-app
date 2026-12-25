from datetime import datetime, time, timedelta
from unittest.mock import patch
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import Account

from . import services
from .models import Notification, Task


class TaskViewsTests(TestCase):
    def setUp(self):
        self.owner = get_user_model().objects.create_user("person")
        self.other = get_user_model().objects.create_user("andere")
        account = Account.objects.create(user=self.owner)
        self.client.force_login(self.owner)
        session = self.client.session
        session["account_epoch"] = account.epoch
        session.save()
        self.index_url = reverse("tasks:index")
        self.inbox_url = reverse("tasks:inbox")

    def section_url(self, section):
        return f"{self.index_url}?liste={section}"

    def test_today_surfaces_pending_work_without_counting_other_accounts_or_future_messages(self):
        Task.objects.create(owner=self.owner, title="Eingang")
        Task.objects.create(owner=self.owner, title="Frist", due=timezone.localdate() - timedelta(days=1))
        Task.objects.create(owner=self.other, title="Privat")
        services.notify(self.owner, "Heute")
        services.notify(self.owner, "Später", at=timezone.now() + timedelta(days=1))
        services.notify(self.other, "Fremd")
        response = self.client.get(self.index_url, secure=True)
        for label in ("Ungeplant (1)", "Überfällig (1)", "Benachrichtigungen (1 ungelesen)"):
            self.assertContains(response, label)

    def test_unplanned_preview_is_limited_and_distinct_from_today(self):
        for number in range(4):
            Task.objects.create(owner=self.owner, title=f"Notiz {number}")
        response = self.client.get(self.index_url, secure=True)
        self.assertContains(response, "Notiz 3")
        self.assertNotContains(response, "Notiz 0")
        self.assertContains(response, "Alle ungeplanten Aufgaben (4)")
        self.assertEqual(response.context["page"].paginator.count, 0)

    def test_optional_task_times(self):
        day = timezone.localdate()
        data = {"title": "Buch zurückgeben", "due_time": "18:00", "revisit_time": "14:00"}
        response = self.client.post(self.index_url, data, secure=True)
        self.assertEqual(set(response.context["form"].errors), {"due_time", "revisit_time"})
        data.update(due=day.isoformat(), revisit=day.isoformat())
        with patch("django.utils.timezone.now", return_value=timezone.make_aware(datetime.combine(day, time(13)))):
            response = self.client.post(self.index_url, data, secure=True)
            self.assertRedirects(response, self.section_url("upcoming"))
        self.assertFalse(Notification.objects.exists())
        for hour, section in [(13, "upcoming"), (14, "today"), (18, "overdue")]:
            with patch("django.utils.timezone.now", return_value=timezone.make_aware(datetime.combine(day, time(hour)))):
                for key in ("upcoming", "today", "overdue"):
                    page = self.client.get(self.section_url(key), secure=True)
                    self.assertContains(page, "18:00 Uhr", count=int(key == section))
        edit = reverse("tasks:edit", args=[Task.objects.get().pk])
        self.assertContains(self.client.get(edit, secure=True), 'value="14:00"')
        data.update(due_time="", revisit_time="")
        self.assertRedirects(self.client.post(edit, data, secure=True), self.section_url("today"))
        task = Task.objects.get()
        self.assertIsNone(task.due_time)
        self.assertIsNone(task.revisit_time)

    def test_quick_entry_and_edit(self):
        response = self.client.post(self.index_url, {"title": "Bücher holen"}, secure=True)
        self.assertRedirects(response, self.section_url("capture"))
        task = Task.objects.get(owner=self.owner)
        self.assertEqual(task.title, "Bücher holen")
        self.assertEqual(task.repeat_days, 0)
        self.assertIsNone(task.due)

        due = timezone.localdate() + timedelta(days=2)
        edit_url = reverse("tasks:edit", args=[task.pk])
        data = {
            "title": "Bücher abgeben",
            "due": due.isoformat(),
            "remind_at": f"{due.isoformat()}T14:30",
            "repeat_days": 7,
        }
        response = self.client.post(edit_url, data, secure=True)
        self.assertRedirects(response, self.section_url("upcoming"))
        task.refresh_from_db()
        self.assertEqual(task.due, due)
        self.assertEqual(task.title, data["title"])
        self.assertEqual(task.repeat_days, 7)
        self.assertEqual(timezone.localtime(task.remind_at).time(), time(14, 30))
        self.assertTrue(Notification.objects.filter(task=task, title=task.title).exists())
        self.assertContains(self.client.get(edit_url, secure=True), f'value="{data["remind_at"]}"')

    def test_task_lists_and_postpone(self):
        now = timezone.now()
        today = timezone.localdate(now)
        yesterday = today - timedelta(days=1)
        overdue = Task.objects.create(owner=self.owner, title="Seit gestern offen", due=yesterday)
        Task.objects.create(owner=self.owner, title="Heute fällig", due=today)
        Task.objects.create(owner=self.owner, title="Ohne Termin")
        Task.objects.create(owner=self.owner, title="Bereits erledigt", completed_at=now)
        Task.objects.create(owner=self.other, title="Fremde Aufgabe", due=today)
        for section, title in (
            ("today", "Heute fällig"),
            ("overdue", overdue.title),
            ("capture", "Ohne Termin"),
            ("completed", "Bereits erledigt"),
        ):
            page = self.client.get(self.section_url(section), secure=True)
            self.assertContains(page, title)
            self.assertNotContains(page, "Fremde Aufgabe")
        action_url = reverse("tasks:task_action", args=[overdue.pk])
        self.assertEqual(self.client.get(action_url, secure=True).status_code, 405)
        self.client.post(action_url, {"action": "tomorrow"}, secure=True)
        overdue.refresh_from_db()
        self.assertEqual(overdue.due, yesterday)
        self.assertEqual(overdue.revisit, today + timedelta(days=1))
        self.assertContains(self.client.get(self.section_url("upcoming"), secure=True), overdue.title)
        self.assertNotContains(self.client.get(self.section_url("overdue"), secure=True), overdue.title)

    def test_other_account_actions(self):
        task = Task.objects.create(owner=self.other, title="Fremde Aufgabe")
        edit_url = reverse("tasks:edit", args=[task.pk])
        action_url = reverse("tasks:task_action", args=[task.pk])
        self.assertEqual(self.client.get(edit_url, secure=True).status_code, 404)
        self.assertEqual(self.client.post(edit_url, {"title": "Geändert"}, secure=True).status_code, 404)
        self.assertEqual(self.client.post(action_url, {"action": "done"}, secure=True).status_code, 404)
        task.refresh_from_db()
        self.assertEqual(task.title, "Fremde Aufgabe")
        self.assertIsNone(task.completed_at)

    def test_inbox_and_notification_actions(self):
        now = timezone.now()
        today = timezone.localdate(now)
        reminder_at = timezone.make_aware(datetime.combine(today, time(9))) - timedelta(days=1)
        task = services.save_task(Task(owner=self.owner, title="Reifen wechseln", remind_at=reminder_at))
        note = Notification.objects.get(task=task)
        services.notify(self.owner, "Allgemeine Meldung", source="Kalender")
        services.notify(self.owner, "Noch nicht fällig", at=now + timedelta(days=2))
        services.notify(self.owner, "Abgelaufene Meldung", expires=now - timedelta(seconds=1))
        foreign = services.notify(self.other, "Fremde Meldung")

        page = self.client.get(self.inbox_url, secure=True)
        self.assertContains(page, task.title)
        self.assertContains(page, "Allgemeine Meldung")
        self.assertContains(page, "Kalender")
        self.assertNotContains(page, "Noch nicht fällig")
        self.assertNotContains(page, "Abgelaufene Meldung")
        self.assertNotContains(page, "Fremde Meldung")

        action_url = reverse("tasks:notification_action", args=[note.pk])
        foreign_url = reverse("tasks:notification_action", args=[foreign.pk])
        self.client.post(foreign_url, {"action": "read", "version": foreign.version}, secure=True)
        foreign.refresh_from_db()
        self.assertIsNone(foreign.read_at)
        self.client.post(action_url, {"action": "done", "version": uuid4()}, secure=True)
        task.refresh_from_db()
        self.assertIsNone(task.completed_at)

        response = self.client.post(action_url, {"action": "read", "version": note.version}, secure=True)
        self.assertRedirects(response, self.inbox_url)
        note.refresh_from_db()
        task.refresh_from_db()
        self.assertIsNotNone(note.read_at)
        self.assertIsNone(task.completed_at)
        self.assertContains(self.client.get(self.inbox_url, secure=True), "Gelesen")
        response = self.client.post(action_url, {"action": "done", "version": note.version}, secure=True)
        self.assertRedirects(response, self.inbox_url)
        task.refresh_from_db()
        self.assertIsNotNone(task.completed_at)
        self.assertNotContains(self.client.get(self.inbox_url, secure=True), task.title)
