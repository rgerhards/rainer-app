from datetime import UTC, date, datetime, time, timedelta
from unittest.mock import patch
from uuid import uuid4

from django.apps import apps
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import Account

from .models import Notification, Task
from .services import act, archived_notifications, complete, notify, save_task, snooze, tomorrow


NOW = datetime(2026, 3, 28, 12, tzinfo=UTC)


class TaskServicesTests(TestCase):
    def test_archive_retention_starts_at_completion_and_cannot_be_extended_by_replay(self):
        note = notify(self.owner, "Hinweis", expires=NOW + timedelta(hours=1))
        future = notify(self.owner, "Später", at=NOW + timedelta(days=1))
        self.assertFalse(act(self.owner, future.pk, future.version, "archive"))
        self.assertFalse(act(self.other, note.pk, note.version, "archive"))
        self.assertFalse(act(self.owner, note.pk, uuid4(), "archive"))
        self.assertTrue(act(self.owner, note.pk, note.version, "archive"))
        end = NOW + timedelta(days=90)
        with patch("tasks.services.timezone.now", return_value=end - timedelta(seconds=1)):
            self.assertFalse(act(self.owner, note.pk, note.version, "archive"))
            call_command("purge_notification_archive")
            self.assertEqual(archived_notifications(self.owner).get(), note)
        with patch("tasks.services.timezone.now", return_value=end):
            self.assertFalse(archived_notifications(self.owner).exists())
            call_command("purge_notification_archive")
            self.assertEqual(list(Notification.objects.all()), [future])

    @classmethod
    def setUpTestData(cls):
        create = get_user_model().objects.create_user
        cls.owner = create(username="task-owner")
        cls.other = create(username="other-task-owner")

    def setUp(self):
        now = patch("tasks.services.timezone.now", return_value=NOW)
        now.start()
        self.addCleanup(now.stop)

    def test_edit_invalidates_old_reminder_version(self):
        task = save_task(Task(owner=self.owner, title="Wartung", remind_at=NOW))
        original = Notification.objects.get(task=task)
        save_task(task)
        self.assertEqual(Notification.objects.get(task=task).version, original.version)
        self.assertTrue(act(self.owner, original.pk, original.version, "read"))

        task.title = "Jährliche Wartung"
        save_task(task)
        edited = Notification.objects.get(task=task)
        self.assertEqual(edited.pk, original.pk)
        self.assertEqual(edited.title, task.title)
        self.assertIsNone(edited.read_at)
        self.assertNotEqual(edited.version, original.version)
        self.assertFalse(act(self.owner, original.pk, original.version, "done"))
        self.assertFalse(act(self.other, edited.pk, edited.version, "done"))

        task.remind_at = None
        save_task(task)
        self.assertFalse(Notification.objects.filter(task=task).exists())

    def test_repeat_after_late_completion_creates_one_next_occurrence(self):
        task = save_task(Task(
            owner=self.owner, title="Wartung", due=date(2026, 3, 26), due_time=time(10, 30),
            revisit=date(2026, 3, 25), revisit_time=time(13),
            remind_at=datetime(2026, 3, 26, 8, tzinfo=UTC),
            repeat_days=7,
        ))
        reminder = Notification.objects.get(task=task)
        self.assertTrue(act(self.owner, reminder.pk, reminder.version, "read"))
        self.assertTrue(act(self.owner, reminder.pk, reminder.version, "done"))
        self.assertFalse(act(self.owner, reminder.pk, reminder.version, "done"))
        self.assertIsNone(complete(task))
        task.refresh_from_db()
        self.assertEqual(task.completed_at, NOW)
        self.assertFalse(Notification.objects.filter(task=task).exists())

        next_task = Task.objects.get(owner=self.owner, completed_at__isnull=True)
        self.assertEqual(next_task.due, date(2026, 4, 4))
        self.assertEqual(next_task.due_time, time(10, 30))
        self.assertEqual(next_task.revisit, date(2026, 4, 3))
        self.assertEqual(next_task.revisit_time, time(13))
        new_reminder = Notification.objects.get(task=next_task)
        self.assertEqual(new_reminder.at, datetime(2026, 4, 4, 7, tzinfo=UTC))
        self.assertEqual(new_reminder.title, task.title)

    def test_tomorrow_preserves_due_and_local_reminder_time(self):
        task = save_task(Task(
            owner=self.owner, title="Wartung", due=date(2026, 3, 28), due_time=time(11),
            revisit=date(2026, 3, 28), revisit_time=time(10),
            remind_at=datetime(2026, 3, 28, 8, tzinfo=UTC),
        ))
        original = Notification.objects.get(task=task)
        self.assertTrue(act(self.owner, original.pk, original.version, "tomorrow"))
        self.assertFalse(act(self.owner, original.pk, original.version, "tomorrow"))
        task.refresh_from_db()
        self.assertEqual(task.due, date(2026, 3, 28))
        self.assertEqual(task.due_time, time(11))
        self.assertEqual(task.revisit, date(2026, 3, 29))
        self.assertIsNone(task.revisit_time)
        self.assertEqual(task.remind_at, datetime(2026, 3, 29, 7, tzinfo=UTC))

        without_reminder = save_task(Task(owner=self.owner, title="Prüfen"))
        postponed = tomorrow(without_reminder)
        self.assertEqual(postponed.revisit, task.revisit)
        self.assertEqual(Notification.objects.get(task=postponed).at, task.remind_at)

    def test_snooze_uses_elapsed_minutes_across_berlin_clock_change(self):
        now = datetime(2026, 3, 29, 0, 50, 35, tzinfo=UTC)
        task = save_task(Task(owner=self.owner, title="Prüfen"))
        for action, elapsed, local_time in (
            ("snooze_15", 15, time(3, 5)),
            ("snooze_60", 60, time(3, 50)),
            ("snooze_180", 180, time(5, 50)),
        ):
            with self.subTest(action=action), patch("tasks.services.timezone.now", return_value=now):
                updated = snooze(task, action)
                expected = now.replace(second=0) + timedelta(minutes=elapsed)

                self.assertEqual(updated.revisit, date(2026, 3, 29))
                self.assertEqual(updated.revisit_time, local_time)
                self.assertEqual(updated.remind_at, expected)
                self.assertEqual(Notification.objects.get(task=task).at, expected)
        complete(task)
        self.assertIsNone(snooze(task, "snooze_15"))
        self.assertFalse(Notification.objects.filter(task=task).exists())

    def test_notification_snooze_tomorrow_preserves_deadline_and_changes_version(self):
        task = save_task(Task(
            owner=self.owner, title="Wartung", due=date(2026, 3, 30), due_time=time(10),
            remind_at=NOW,
        ))
        original = Notification.objects.get(task=task)
        manual = notify(self.owner, "Hinweis")
        action = "snooze_tomorrow"
        self.assertFalse(act(self.owner, manual.pk, manual.version, action))
        self.assertFalse(act(self.other, original.pk, original.version, action))
        self.assertTrue(act(self.owner, original.pk, original.version, "read"))
        self.assertTrue(act(self.owner, original.pk, original.version, action))
        self.assertFalse(act(self.owner, original.pk, original.version, action))

        task.refresh_from_db()
        self.assertEqual(task.due, date(2026, 3, 30))
        self.assertEqual(task.due_time, time(10))
        self.assertEqual(task.revisit, date(2026, 3, 29))
        self.assertEqual(task.revisit_time, time(9))
        self.assertEqual(task.remind_at, datetime(2026, 3, 29, 7, tzinfo=UTC))
        reminder = Notification.objects.get(task=task)
        self.assertEqual(reminder.pk, original.pk)
        self.assertEqual(reminder.at, task.remind_at)
        self.assertIsNone(reminder.read_at)
        self.assertNotEqual(reminder.version, original.version)

    def test_completion_after_snooze_creates_next_occurrence(self):
        task = save_task(Task(
            owner=self.owner, title="Wartung", due=date(2026, 3, 28), due_time=time(18),
            remind_at=NOW, repeat_days=7,
        ))
        snooze(task, "snooze_15")
        complete(task)

        next_task = Task.objects.get(owner=self.owner, completed_at__isnull=True)
        self.assertEqual(next_task.due, date(2026, 4, 4))
        self.assertEqual(next_task.due_time, time(18))
        self.assertEqual(next_task.revisit, date(2026, 4, 4))
        self.assertEqual(next_task.revisit_time, time(13, 15))
        self.assertEqual(next_task.remind_at, datetime(2026, 4, 4, 11, 15, tzinfo=UTC))
        self.assertEqual(Notification.objects.get(task=next_task).at, next_task.remind_at)

    def test_completion_with_date_beyond_next_possible_occurrence(self):
        task = save_task(Task(owner=self.owner, title="Aufgabe", due=date.max, repeat_days=1))
        complete(task)
        self.assertFalse(Task.objects.filter(owner=self.owner, completed_at__isnull=True).exists())


class TaskMobileTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        if not apps.is_installed("lunch"):
            return
        from lunch.mobile import _digest
        from lunch.models import MobileDevice

        create = get_user_model().objects.create_user
        cls.token = "T" * 43
        cls.account = Account.objects.create(user=create(username="task-mobile"))
        cls.other = create(username="other-task-mobile")
        cls.device = MobileDevice.objects.create(
            account=cls.account, account_epoch=cls.account.epoch, paired_at=timezone.now(),
            expires_at=timezone.now() + timedelta(minutes=10), token_digest=_digest("token", cls.token),
        )

    def setUp(self):
        if not apps.is_installed("lunch"):
            self.skipTest("Mittagessen-Modul nicht installiert")
        self.api = Client(enforce_csrf_checks=True)
        self.url = reverse("tasks:mobile")
        self.headers = {"Authorization": f"Bearer {self.token}"}

    def _post(self, payload, *, include_tasks=False):
        url = f"{self.url}?tasks=1" if include_tasks else self.url
        return self.api.post(
            url, payload, content_type="application/json", headers=self.headers, secure=True,
        )

    def test_archive_is_opt_in_and_never_completes_tasks(self):
        owner = self.account.user
        note = notify(owner, "Meldung")
        task = save_task(Task(owner=owner, title="Offen", remind_at=timezone.now()))
        reminder = Notification.objects.get(task=task)
        self.headers["X-Rainer-App-Version"] = "test"
        def archive(item):
            return self.api.post(
                self.url + "?tasks=1&archive=1",
                {"id": item.pk, "version": str(item.version), "action": "archive"},
                content_type="application/json", headers=self.headers, secure=True,
            ).json()

        self.assertFalse(archive(reminder)["applied"])
        snapshot = archive(note)
        self.assertTrue(snapshot["archive_supported"])
        self.assertTrue(snapshot["applied"])
        self.assertEqual(snapshot["tasks"][0]["id"], task.pk)
        archived = next(i for i in snapshot["items"] if i["id"] == note.pk)
        self.assertTrue(archived["read"])
        self.assertEqual(archived["expires"] - archived["archived_at"], 90 * 86400)
        legacy = self.api.get(self.url, headers=self.headers, secure=True).json()
        self.assertEqual([i["id"] for i in legacy["items"]], [reminder.pk])

    def test_mobile_snapshot_and_versioned_actions(self):
        now = timezone.now()
        owner = self.account.user
        task = save_task(Task(owner=owner, title="Wartung", remind_at=now + timedelta(days=1)))
        reminder = Notification.objects.get(task=task)
        memo = notify(owner, "Hinweis", at=now, expires=now + timedelta(days=1))
        notify(owner, "Abgelaufen", at=now - timedelta(days=1), expires=now)
        hidden = notify(self.other, "Privat")

        response = self.api.get(self.url, headers=self.headers, secure=True)
        self.assertIn("no-store", response.headers["Cache-Control"])
        self.assertEqual(response.json(), {"items": [
            {"id": memo.pk, "version": str(memo.version), "title": memo.title, "at": int(now.timestamp()),
             "expires": int(memo.expires.timestamp()), "task": False, "read": False},
            {"id": reminder.pk, "version": str(reminder.version), "title": task.title,
             "at": int(reminder.at.timestamp()), "expires": None, "task": True, "read": False},
        ]})

        payload = {"id": reminder.pk, "version": str(reminder.version), "action": "read"}
        self.assertEqual(self._post({**payload, "version": str(uuid4())}).json(), response.json())
        self.assertEqual(self._post({
            "id": hidden.pk, "version": str(hidden.version), "action": "read",
        }).json(), response.json())
        hidden.refresh_from_db()
        self.assertIsNone(hidden.read_at)
        self.assertTrue(self._post(payload).json()["items"][1]["read"])
        self.assertEqual(len(self._post({**payload, "action": "done"}).json()["items"]), 1)
        self.assertEqual(len(self._post({**payload, "action": "done"}).json()["items"]), 1)

    def test_mobile_opt_in_lists_only_open_tasks_owned_by_the_device_account(self):
        now = timezone.now()
        owner = self.account.user
        scheduled = save_task(Task(
            owner=owner, title="Wartung", due=date(2026, 3, 29), due_time=time(10, 30, 45),
            revisit=date(2026, 3, 28), revisit_time=time(9), remind_at=now + timedelta(days=1),
        ))
        reminder = Notification.objects.get(task=scheduled)
        unscheduled = save_task(Task(owner=owner, title="Prüfen"))
        Task.objects.create(owner=owner, title="Erledigt", completed_at=now)
        save_task(Task(owner=self.other, title="Privat", remind_at=now))

        default = self.api.get(self.url, headers=self.headers, secure=True)
        disabled = self.api.get(f"{self.url}?tasks=0", headers=self.headers, secure=True)
        enabled = self.api.get(f"{self.url}?tasks=1", headers=self.headers, secure=True)

        self.assertNotIn("tasks", default.json())
        self.assertEqual(disabled.json(), default.json())
        self.assertEqual(enabled.json(), {**default.json(), "tasks": [
            {
                "id": scheduled.pk, "title": "Wartung", "due": "2026-03-29", "due_time": "10:30",
                "revisit": "2026-03-28", "revisit_time": "09:00", "reminder_id": reminder.pk,
            },
            {
                "id": unscheduled.pk, "title": "Prüfen", "due": None, "due_time": None,
                "revisit": None, "revisit_time": None, "reminder_id": None,
            },
        ]})

    def test_mobile_opt_in_post_returns_tasks_after_notification_action(self):
        owner = self.account.user
        scheduled = save_task(Task(owner=owner, title="Wartung", remind_at=timezone.now()))
        reminder = Notification.objects.get(task=scheduled)
        unscheduled = save_task(Task(owner=owner, title="Prüfen"))
        payload = {"id": reminder.pk, "version": str(reminder.version), "action": "done"}

        response = self._post(payload, include_tasks=True)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"items": [], "tasks": [
            {
                "id": unscheduled.pk, "title": "Prüfen", "due": None, "due_time": None,
                "revisit": None, "revisit_time": None, "reminder_id": None,
            },
        ]})

    def test_mobile_rejects_bad_requests_and_revoked_token(self):
        self.assertEqual(self.api.get(self.url, secure=True).status_code, 401)
        self.assertEqual(self._post({"id": True, "version": str(uuid4()), "action": "read"}).status_code, 400)
        self.assertEqual(self._post({"id": 1, "version": str(uuid4()), "action": []}).status_code, 400)
        self.device.delete()
        self.assertEqual(self.api.get(self.url, headers=self.headers, secure=True).status_code, 401)
