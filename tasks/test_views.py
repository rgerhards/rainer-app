from datetime import UTC, date, datetime, time, timedelta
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
    @patch("tasks.voice.HTTPSConnection")
    def test_timing_answer_reaches_review_without_exposing_model_fields(self, connect):
        import json
        response = connect.return_value.getresponse.return_value
        response.status = 200
        for text, weeks, expected in (
            ("Jede Woche am Samstag um 15 Uhr Marlies anrufen", 1, 7),
            ("Samstags um 15 Uhr Marlies anrufen", 0, 7),
            ("Am Samstag um 15 Uhr Marlies anrufen", 1, 0),
        ):
            with self.subTest(text=text):
                response.read.return_value = json.dumps({
                    "text": text,
                    "task": {"titel": "Marlies anrufen",
                             "zeitplan": {"tag": "Samstag", "zeit": "15:00", "wochen": weeks}},
                }).encode()
                result = self.client.post(reverse("tasks:voice"), {"text": text}, secure=True).json()
                self.assertNotIn("zeitplan", result["task"])
                self.assertEqual(result["draft"]["repeat_days"], expected)
                self.assertEqual(result["draft"]["due_time"], "15:00")
                self.assertEqual(result["draft"]["reminder_mode"], "due")

    @patch.dict("os.environ", VOICE_DIAGNOSTIC_TOKEN="x" * 40)
    @patch("tasks.voice.HTTPSConnection")
    def test_voice_diagnostics_require_current_personal_consent(self, connect):
        import json
        from accounts.services import encryption
        from . import voice_debug
        from .models import VoiceDebugRecord

        url = reverse("tasks:voice")
        connection = connect.return_value
        response = connection.getresponse.return_value
        response.status = 200
        trace = {"request": {"messages": [{"role": "system", "content": "private prompt"}]},
                 "response": {"choices": [{"message": {"content": "raw reply"}}]}}
        response.read.return_value = json.dumps({
            "text": "Samstags um 15 Uhr Test", "task": {"titel": "Test"}, "_trace": trace,
        }).encode()
        def submit():
            return self.client.post(url, {"text": "Samstags um 15 Uhr Test"}, secure=True)

        voice_debug.set_enabled(self.other, True)
        self.assertNotContains(submit(), "private prompt")
        self.assertEqual(connection.request.call_args.args[1], "/")
        self.assertFalse(VoiceDebugRecord.objects.exists())
        voice_debug.set_enabled(self.owner, True)
        self.assertNotContains(submit(), "raw reply")
        self.assertEqual(connection.request.call_args.args[1], "/diagnostic")
        row = VoiceDebugRecord.objects.get()
        self.assertEqual(row.consent.owner, self.owner)
        payload = json.loads(encryption().decrypt(bytes(row.encrypted_data)))
        self.assertEqual(payload["trace"], trace)
        self.assertEqual(payload["draft"]["repeat_days"], 7)
        self.assertEqual(payload["source"], "web")
        old = row.consent
        voice_debug.set_enabled(self.owner, False)
        voice_debug.set_enabled(self.owner, True)
        voice_debug.record(old, "web", trace, {}, timezone.localdate())
        self.assertFalse(VoiceDebugRecord.objects.exists())
        response.status = 422
        self.assertNotContains(submit(), "raw reply", status_code=422)
        VoiceDebugRecord.objects.update(created_at=timezone.now() - timedelta(days=30))
        submit()
        from django.core.management import call_command
        from io import StringIO
        with patch("core.management.commands.refresh_energy.refresh_gas_storage"), \
             patch("core.management.commands.refresh_energy.refresh_electricity"), \
             patch("core.management.commands.refresh_energy.close_old_connections"), \
             patch("core.management.commands.refresh_energy.time.sleep", side_effect=KeyboardInterrupt), \
             self.assertRaises(KeyboardInterrupt):
            call_command("refresh_energy", watch=True, stdout=StringIO())
        self.assertEqual(VoiceDebugRecord.objects.count(), 1)

    def setUp(self):
        # Keep session creation and requests on the same clock, including after
        # tests temporarily advance the time to check task status transitions.
        noon = timezone.make_aware(datetime.combine(timezone.localdate(), time(12)))
        self.enterContext(patch("django.utils.timezone.now", return_value=noon))
        self.owner = get_user_model().objects.create_user("person")
        self.other = get_user_model().objects.create_user("andere")
        account = Account.objects.create(user=self.owner)
        self.client.force_login(self.owner)
        session = self.client.session
        session["account_epoch"] = account.epoch
        session.save()
        self.index_url = reverse("tasks:index")
        self.inbox_url = reverse("tasks:inbox")

    def test_global_notice_is_private_and_tracks_due_unread_items(self):
        now = timezone.now()
        url = reverse("tasks:due_summary")
        for owner, title, extra in (
            (self.other, "Fremd", {}),
            (self.owner, "Später", {"at": now + timedelta(minutes=1)}),
            (self.owner, "Gelesen", {"read_at": now}),
            (self.owner, "Abgelaufen", {"expires": now}),
        ):
            Notification.objects.create(owner=owner, title=title, **extra)
        self.assertEqual(self.client.get(url).json(), {"total": 0})
        Notification.objects.create(owner=self.owner, title="Erster Hinweis", at=now)
        note = Notification.objects.create(owner=self.owner, title="Notartermin", at=now)
        response = self.client.get(url)
        self.assertIn("no-store", response.headers["Cache-Control"])
        self.assertEqual(response.json(), {"total": 2, "title": "Notartermin"})
        for page in [reverse("app_settings"), self.inbox_url, self.index_url]:
            self.assertContains(self.client.get(page), f'data-summary="{url}"')
        note.read_at = now
        note.save()
        self.assertEqual(self.client.get(url).json(), {"total": 1, "title": "Erster Hinweis"})
        self.client.logout()
        self.assertNotEqual(self.client.get(url).status_code, 200)

    def section_url(self, section):
        return f"{self.index_url}?liste={section}"

    def create_scheduled_task(self):
        return services.save_task(Task(
            owner=self.owner,
            title="Wartung planen",
            due=date(2026, 8, 24),
            due_time=time(0),
            revisit=date(2026, 8, 21),
            revisit_time=time(7, 5),
            remind_at=datetime(2026, 8, 20, 22, 20, tzinfo=UTC),
            repeat_days=14,
        ))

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

    def test_linked_deadline_and_independent_reminder(self):
        day = timezone.localdate() + timedelta(days=3)
        data = {"title": "Buch", "due_at": f"{day}T16:30", "reminder_mode": "due"}
        self.assertEqual(self.client.post(self.index_url, data, secure=True).status_code, 302)
        task = Task.objects.get()
        edit = reverse("tasks:edit", args=[task.pk])
        self.assertEqual(task.due_time, time(16, 30))
        self.assertEqual(timezone.localtime(task.remind_at).time(), task.due_time)
        data.update(reminder_mode="custom", remind_at=f"{day}T14:00")
        self.client.post(edit, data, secure=True)
        task.refresh_from_db()
        self.assertEqual(timezone.localtime(task.remind_at).time(), time(14))
        self.assertEqual(task.due_time, time(16, 30))
        self.assertEqual(self.client.get(edit, secure=True).context["form"]["reminder_mode"].value(), "custom")
        self.client.post(edit, {**data, "reminder_mode": "off"}, secure=True)
        self.assertFalse(Notification.objects.exists())
        self.assertEqual(self.client.get(edit, secure=True).context["form"]["reminder_mode"].value(), "off")

    def test_date_only_reminder_and_past_default(self):
        day = timezone.localdate()
        data = {"title": "Anrufen", "due": str(day), "reminder_mode": "due"}
        with patch("django.utils.timezone.now", return_value=timezone.make_aware(datetime.combine(day, time(15)))):
            response = self.client.post(self.index_url, data, secure=True)
            self.assertContains(response, "09:00 Uhr liegt in der Vergangenheit")
            self.assertFalse(Task.objects.exists())
            self.client.post(self.index_url, {**data, "due": str(day + timedelta(days=1))}, secure=True)
            task = Task.objects.get()
            self.assertIsNone(task.due_time)
            self.assertEqual(timezone.localtime(task.remind_at).time(), time(9))
            self.client.post(self.index_url, {**data, "reminder_mode": "off"}, secure=True)
            self.assertIsNone(Task.objects.get(due=day).remind_at)

    def test_snooze_from_list_and_inbox(self):
        task = services.save_task(Task(owner=self.owner, title="Brief", due=timezone.localdate(),
                                      remind_at=timezone.now() - timedelta(hours=1)))
        note = Notification.objects.get(task=task)
        url = reverse("tasks:notification_action", args=[note.pk])
        self.assertContains(self.client.get(self.inbox_url, secure=True), "Später erinnern")
        self.client.post(url, {"action": "snooze_15", "version": note.version}, secure=True)
        task.refresh_from_db()
        self.assertGreater(task.remind_at, timezone.now())
        self.assertEqual(task.revisit_time, timezone.localtime(task.remind_at).time())
        url = reverse("tasks:task_action", args=[task.pk])
        self.client.post(url, {"action": "snooze_tomorrow"}, secure=True)
        task.refresh_from_db()
        self.assertEqual(task.revisit_time, time(9))
        self.assertEqual(task.due, timezone.localdate())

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

    def test_edit_renders_and_round_trips_populated_fields(self):
        task = self.create_scheduled_task()
        edit_url = reverse("tasks:edit", args=[task.pk])
        reminder = Notification.objects.get(task=task)
        values = {
            "title": "Wartung planen",
            "due": "2026-08-24",
            "due_time": "00:00",
            "revisit": "2026-08-21",
            "revisit_time": "07:05",
            "remind_at": "2026-08-21T00:20",
            "repeat_days": "14",
        }

        with timezone.override("Europe/Berlin"):
            response = self.client.get(edit_url, secure=True)
            for name, value in values.items():
                self.assertContains(response, f'name="{name}" value="{value}"')
            response = self.client.post(edit_url, values, secure=True)

        self.assertEqual(response.status_code, 302)
        saved = Task.objects.get(pk=task.pk)
        for field in services.TASK_FIELDS:
            self.assertEqual(getattr(saved, field), getattr(task, field), field)
        saved_reminder = Notification.objects.get(task=task)
        self.assertEqual(saved_reminder.pk, reminder.pk)
        self.assertEqual(saved_reminder.version, reminder.version)

    def test_edit_retains_submitted_fields_after_validation_error(self):
        task = self.create_scheduled_task()
        edit_url = reverse("tasks:edit", args=[task.pk])
        values = {
            "title": "Wartung verschieben",
            "due": "2026-09-10",
            "due_time": "23:45",
            "revisit": "2026-09-08",
            "revisit_time": "00:00",
            "remind_at": "2026-09-07T06:35",
            "repeat_days": "-1",
        }

        with timezone.override("Europe/Berlin"):
            response = self.client.post(edit_url, values, secure=True)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(set(response.context["form"].errors), {"repeat_days"})
        for name, value in values.items():
            self.assertContains(response, f'name="{name}" value="{value}"')
        saved = Task.objects.get(pk=task.pk)
        for field in services.TASK_FIELDS:
            self.assertEqual(getattr(saved, field), getattr(task, field), field)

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

    @patch("tasks.voice.HTTPSConnection")
    def test_daily_voice_reminder_is_reviewed_and_repeats_on_completion(self, connect):
        import json

        text = "Erinnere mich jeden Abend um 18.45 Uhr daran, dass ich ans Essen denken muss."
        response = connect.return_value.getresponse.return_value
        response.status = 200
        response.read.return_value = json.dumps({"text": text, "task": {"titel": "Ans Essen denken"}}).encode()
        draft = self.client.post(reverse("tasks:voice"), {"text": text}, secure=True).json()["draft"]
        today = timezone.localdate()
        self.assertEqual(draft["remind_at"], f"{today}T18:45")
        self.assertEqual(draft["repeat_days"], 1)
        self.assertFalse(Task.objects.exists())
        self.assertEqual(self.client.post(self.index_url, draft, secure=True).status_code, 302)
        task = Task.objects.get()
        self.assertEqual(task.repeat_days, 1)
        services.complete(task)
        following = Task.objects.get(completed_at__isnull=True)
        self.assertEqual(timezone.localtime(following.remind_at).date(), today + timedelta(days=1))
        self.assertEqual(timezone.localtime(following.remind_at).time(), time(18, 45))

    @patch("tasks.voice.HTTPSConnection")
    def test_voice_pilot_is_private_and_never_creates_tasks(self, connect):
        from django.core.files.uploadedfile import SimpleUploadedFile

        url = reverse("tasks:voice")
        page = self.client.get(url, secure=True)
        self.assertContains(page, "voice.js")
        self.assertIn("microphone=(self)", page["Permissions-Policy"])
        self.assertIn("microphone=()", self.client.get(self.index_url, secure=True)["Permissions-Policy"])
        self.assertIn("no-store", page["Cache-Control"])

        def post(**fields):
            return self.client.post(url, fields, secure=True)

        self.assertEqual(post(text=" ").status_code, 400)
        self.assertEqual(post(text="x" * 501).status_code, 400)
        self.assertEqual(post(audio=SimpleUploadedFile("test.wav", b"x" * 2097153)).status_code, 400)
        connect.assert_not_called()
        response = connect.return_value.getresponse.return_value
        response.status = 200
        response.read.return_value = b'{"text":"Test","task":{"titel":"Test","frist":null,"erinnerung":null}}'
        result = post(audio=SimpleUploadedFile("a.webm", b"sample"))
        self.assertEqual(result.json()["task"]["titel"], "Test")
        connect.return_value.request.assert_called_once_with(
            "POST", "/", b"sample", {"Content-Type": "application/octet-stream"})
        self.assertIn("no-store", result["Cache-Control"])
        self.assertEqual(post(text="Test", mode="transcribe").status_code, 400)
        result = post(audio=SimpleUploadedFile("a.webm", b"sample"), mode="transcribe")
        self.assertEqual(result.json(), {"text": "Test", "asr_ms": None})
        connect.return_value.request.assert_called_with(
            "PUT", "/transcribe", b"sample", {"Content-Type": "application/octet-stream"})
        self.assertEqual(post(text="Test").status_code, 200)
        self.assertEqual(post(text="Test", recorded_on="invalid").status_code, 400)
        response.read.return_value = b'{"text":"Morgen um halb elf","task":{"titel":"Praxis","frist":"2029"}}'
        proposal = post(text="Morgen um halb elf", recorded_on="2025-12-31").json()["draft"]
        self.assertEqual((proposal["due"], proposal["due_time"]), ("2026-01-01", "10:30"))
        response.status = 422
        self.assertEqual(post(text="Test").status_code, 422)
        connect.side_effect = TimeoutError
        self.assertEqual(post(text="Test").status_code, 503)
        self.client.logout()
        connect.reset_mock()
        self.assertEqual(post(text="Test").status_code, 302)
        connect.assert_not_called()
        self.assertFalse(Task.objects.exists())
