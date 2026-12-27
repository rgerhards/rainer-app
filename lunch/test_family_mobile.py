from uuid import uuid4

from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import Account
from vacations.models import Vacation, VacationComment, VacationShare, VacationSource

from .mobile import _digest
from .models import MobileDevice


class SharedMobileTravelTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        create = get_user_model().objects.create_user
        cls.owner = create(username="family-owner")
        cls.reader = create(username="family-reader")
        cls.outside = create(username="family-outside")
        for user in (cls.owner, cls.reader, cls.outside):
            account = Account.objects.create(user=user, module_keys=["tasks", "vacations"])
            token = "p" * 36 + user.username[-7:]
            MobileDevice.objects.create(
                account=account, account_epoch=account.epoch, token_digest=_digest("token", token),
                expires_at=timezone.now(), paired_at=timezone.now(),
            )
        source = VacationSource.objects.create(owner=cls.owner, title="Private source", checksum="a" * 64)
        cls.trip = Vacation.objects.create(
            source=source, first_line=1, last_line=1, destination="Shared trip", status=Vacation.Status.CONFIRMED,
        )
        cls.share = VacationShare.objects.create(vacation=cls.trip, recipient=cls.reader, role=VacationShare.Role.READ)
        VacationComment.objects.create(vacation=cls.trip, author=cls.owner, text="Private journal")

    def mobile(self, user, *, shared=False, data=None):
        url = reverse("lunch:mobile_trips")
        if shared:
            url += "?shared=1"
        token = "p" * 36 + user.username[-7:]
        kwargs = {"headers": {"Authorization": f"Bearer {token}"}, "secure": True}
        client = Client(enforce_csrf_checks=True)
        if data is not None:
            return client.post(url, data, content_type="application/json", **kwargs)
        return client.get(url, **kwargs)

    def test_shared_trips_are_online_summaries_only(self):
        for user in (self.owner, self.reader, self.outside):
            self.assertEqual(self.mobile(user).json(), {"trips": []})
        for user in (self.owner, self.reader):
            response = self.mobile(user, shared=True)
            self.assertIn("no-store", response.headers["Cache-Control"])
            self.assertNotContains(response, "Private journal")
            self.assertEqual(response.json()["trips"][0]["id"], self.trip.pk)
        self.assertEqual(self.mobile(self.outside, shared=True).json(), {"trips": []})

    def test_notes_are_private_and_retain_author_on_revocation(self):
        note = {"id": self.trip.pk, "request_id": str(uuid4()), "private_note": True, "comment": "Reader journal"}
        self.assertEqual(self.mobile(self.reader, data=note).json()["id"], self.trip.pk)
        self.assertEqual(VacationComment.objects.get(text="Reader journal").author, self.reader)
        self.assertNotContains(self.mobile(self.owner, shared=True), "Reader journal")

        self.share.delete()
        note = {**note, "request_id": str(uuid4()), "comment": "Offline note"}
        for _ in range(2):
            self.assertEqual(self.mobile(self.reader, data=note).json(), {"ok": True, "id": 0})
        detached = VacationComment.objects.get(text="Offline note")
        self.assertEqual(detached.author, self.reader)
        self.assertIsNone(detached.vacation_id)
        self.assertEqual(self.mobile(self.reader, shared=True).json(), {"trips": []})
        self.assertNotContains(self.mobile(self.owner), "Reader journal")
