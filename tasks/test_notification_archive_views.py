from datetime import timedelta
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import Account

from . import services
from .models import Notification, Task


class NotificationArchiveViewsTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        create = get_user_model().objects.create_user
        cls.owner = create(username="owner")
        cls.other = create(username="other")
        cls.account = Account.objects.create(user=cls.owner)

    def setUp(self):
        self.client.force_login(self.owner)
        session = self.client.session
        session["account_epoch"] = self.account.epoch
        session.save()
        self.inbox_url = reverse("tasks:inbox")
        self.archive_url = reverse("tasks:notification_archive")
        self.archive_read_url = reverse("tasks:archive_read_notifications")

    def post_archive(self, note, version=None):
        return self.client.post(
            reverse("tasks:notification_action", args=[note.pk]),
            {"action": "archive", "version": note.version if version is None else version},
            secure=True,
        )

    def test_archive_single_notice_and_remove_it_from_the_due_summary(self):
        note = services.notify(self.owner, "Speicherwarnung")
        inbox = self.client.get(self.inbox_url, secure=True)
        self.assertContains(inbox, 'aria-label="Erledigt – Speicherwarnung"')
        self.assertContains(inbox, f'href="{self.archive_url}"')
        self.assertRedirects(self.post_archive(note), self.inbox_url)
        summary = self.client.get(reverse("tasks:due_summary"), secure=True)
        self.assertEqual(summary.json(), {"total": 0})
        self.assertNotContains(self.client.get(self.inbox_url, secure=True), note.title)

        archive = self.client.get(self.archive_url, secure=True)
        self.assertContains(archive, note.title)
        self.assertContains(archive, "Erledigt am")
        self.assertContains(archive, "90 Tagen")
        self.assertContains(archive, f'href="{self.archive_url}" aria-current="page"')
        self.assertNotContains(archive, 'name="action"')
        self.assertIn("no-store", archive.headers["Cache-Control"])

    def test_archive_requires_current_version_and_ignores_foreign_and_task_notes(self):
        own = services.notify(self.owner, "Eigene Meldung")
        foreign = services.notify(self.other, "Fremde Meldung")
        task = services.save_task(Task(owner=self.owner, title="Offene Aufgabe", remind_at=timezone.now()))
        task_note = Notification.objects.get(task=task)
        for note, version in ((own, uuid4()), (foreign, foreign.version), (task_note, task_note.version)):
            with self.subTest(note=note.title):
                self.assertRedirects(self.post_archive(note, version), self.inbox_url)
                note.refresh_from_db()
                self.assertIsNone(note.archived_at)
        task.refresh_from_db()
        self.assertIsNone(task.completed_at)
        self.assertNotContains(self.client.get(self.inbox_url, secure=True), f'aria-label="Erledigt – {task.title}"')

    def test_archive_read_moves_read_notices_across_inbox_pages(self):
        now = timezone.now()
        read_notes = [
            Notification(owner=self.owner, title=f"Gelesene Meldung {index}", read_at=now, at=now)
            for index in range(31)
        ]
        Notification.objects.bulk_create(read_notes)
        unread = services.notify(self.owner, "Ungelesene Meldung")
        task = services.save_task(Task(owner=self.owner, title="Gelesene Aufgabenerinnerung", remind_at=now))
        task_note = Notification.objects.get(task=task)
        Notification.objects.filter(pk=task_note.pk).update(read_at=now)
        foreign = Notification.objects.create(owner=self.other, title="Fremde Meldung", read_at=now)
        expired = Notification.objects.create(owner=self.owner, title="Abgelaufene Meldung", read_at=now, expires=now)
        future = Notification.objects.create(
            owner=self.owner, title="Geplante Meldung", read_at=now, at=now + timedelta(days=1),
        )

        self.assertContains(
            self.client.get(self.inbox_url, secure=True), "Alle gelesenen Hinweise erledigen",
        )
        self.assertEqual(self.client.get(self.archive_read_url, secure=True).status_code, 405)
        result = self.client.post(self.archive_read_url, secure=True, follow=True)
        self.assertRedirects(result, self.inbox_url)
        self.assertContains(result, "31 gelesene Hinweise wurden ins Archiv verschoben.")
        self.assertContains(result, unread.title)
        self.assertContains(result, task.title)
        self.assertNotContains(result, "Alle gelesenen Hinweise erledigen")
        for note in (unread, task_note, foreign, expired, future):
            with self.subTest(note=note.title):
                note.refresh_from_db()
                self.assertIsNone(note.archived_at)
        archive = self.client.get(self.archive_url, secure=True)
        self.assertEqual(archive.context["page"].paginator.count, len(read_notes))
        self.assertContains(archive, '?seite=2')

    def test_archive_only_shows_own_notices_within_retention(self):
        now = timezone.now()
        for owner, title, archived_at in (
            (self.owner, "Archivmeldung", now - timedelta(days=89)),
            (self.owner, "Alte Archivmeldung", now - timedelta(days=90)),
            (self.other, "Fremde Archivmeldung", now),
        ):
            Notification.objects.create(owner=owner, title=title, read_at=archived_at, archived_at=archived_at)
        archive = self.client.get(self.archive_url, secure=True)
        self.assertContains(archive, "Archivmeldung")
        self.assertNotContains(archive, "Alte Archivmeldung")
        self.assertNotContains(archive, "Fremde Archivmeldung")
        self.client.logout()
        self.assertEqual(self.client.get(self.archive_url, secure=True).status_code, 302)
