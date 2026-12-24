from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone

from accounts.models import Account
from core.agents import digest, new_token
from core.models import AgentToken

from .models import Notification, Task


class AgentTests(TestCase):
    def setUp(self):
        self.owner = get_user_model().objects.create_user(username="synthetic")
        self.account = Account.objects.create(user=self.owner)

    def send(self, route, payload, scope="tasks.create"):
        raw = new_token()
        AgentToken.objects.create(
            account=self.account, account_epoch=self.account.epoch, name="Test",
            token_digest=digest(raw), scopes=[scope],
            expires_at=timezone.now() + timedelta(hours=1),
        )
        return self.client.post(f"/tasks/agent/{route}/", payload, content_type="application/json",
                                HTTP_AUTHORIZATION=f"Bearer {raw}")

    def test_create(self):
        response = self.send("tasks", {"title": "Buch zurückgeben", "remind_at": "2030-01-02T12:00+01:00"})
        self.assertEqual(response.status_code, 201)
        task = Task.objects.get(owner=self.owner, pk=response.json()["id"])
        self.assertEqual(Notification.objects.get(task=task).at, task.remind_at)
        self.assertEqual(self.send("tasks", {"title": "Anrufen"}).status_code, 201)

    def test_general_notification(self):
        payload = {"title": "Bericht fertig"}
        self.assertEqual(self.send("notifications", payload).status_code, 403)
        self.assertEqual(self.send("notifications", payload, "tasks.notify").status_code, 201)
        self.assertEqual(Notification.objects.get(owner=self.owner).source, "agent")
        self.assertFalse(Task.objects.exists())

    def test_invalid_requests(self):
        self.assertEqual(self.client.post("/tasks/agent/tasks/").status_code, 401)
        self.assertEqual(self.send("tasks", {"title": "Test", "owner": 42}).status_code, 400)
        self.assertEqual(self.send("tasks", {"title": "   "}).status_code, 400)
        self.assertEqual(self.send("notifications", {"title": "Alt", "expires": "2000-01-01"},
                                   "tasks.notify").status_code, 400)
        self.assertFalse(Notification.objects.exists())
