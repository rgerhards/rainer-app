from unittest import SkipTest

from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from accounts.models import Account

if "vacations" not in settings.APP_MODULES:
    raise SkipTest("Reisen deaktiviert")

from .models import AtlasEntry, Destination, Vacation, VacationShare, VacationSource


class AtlasTests(TestCase):
    def login(self, account):
        self.client.force_login(account.user)
        session = self.client.session
        session["account_epoch"] = account.epoch
        session.save()

    def setUp(self):
        self.owner, self.other = [
            Account.objects.create(user=get_user_model().objects.create_user(name), module_keys=["vacations"])
            for name in ("owner", "guest")
        ]
        self.login(self.owner)
        self.index = reverse("vacations:atlas")
        self.trip = Vacation.objects.create(
            source=VacationSource.objects.create(owner=self.owner.user, checksum="one"),
            destination="Ausflug",
            first_line=1,
            last_line=1,
            notes="Geheim",
        )
        self.plan = reverse("vacations:atlas_plan", args=[self.trip.pk])
        self.goal = Destination.objects.create(owner=self.owner.user, title="Privates Ziel")
        self.url = reverse("vacations:atlas_goal", args=[self.goal.pk])
        self.entry = self.goal.entries.create(title="Wanderweg")
        self.link = {"action": "grant", "trip": self.trip.pk, "entry": self.entry.pk}

    def test_examples_are_private_and_repeatable(self):
        self.assertContains(self.client.get(self.index), "Beide Reiseziele")
        for _ in range(2):
            self.client.post(self.index, {"action": "seed"})
        self.assertEqual(Destination.objects.count(), 3)
        for goal in Destination.objects.exclude(example=""):
            page = self.client.get(reverse("vacations:atlas_goal", args=[goal.pk]))
            self.assertContains(page, "data-atlas-climate")
            self.assertContains(page, 'value="map" checked')
            self.assertContains(page, 'value="aerial"')
            self.assertContains(page, "js/map-background.js")
            self.assertNotContains(page, "data-atlas-map-toggle")
            for host in ("tile.openstreetmap.org", "tiles.maps.eox.at", "ibasemaps-api.arcgis.com"):
                self.assertIn(host, page["Content-Security-Policy"])
            self.assertContains(page, "data-lat=", count=6)
        self.login(self.other)
        self.assertNotContains(self.client.get(self.index), "Podgorica")
        self.assertEqual(self.client.get(self.url).status_code, 404)

    def test_link_permissions_and_revocation(self):
        self.trip.participants.create(person=self.other.user)
        self.client.post(self.url, dict(self.link, action="associate"))
        self.assertNotContains(self.client.get(self.plan), "Wanderweg")
        self.client.post(self.url, self.link)
        self.assertEqual(AtlasEntry.objects.count(), 1)
        self.entry.body = "Aktualisiert"
        self.entry.save()
        self.login(self.other)
        self.assertEqual(self.client.get(self.plan).status_code, 404)
        share = VacationShare.objects.create(vacation=self.trip, recipient=self.other.user, role="read")
        response = self.client.get(self.plan)
        self.assertContains(response, "Aktualisiert")
        self.assertNotContains(response, "Geheim")
        self.assertNotContains(response, "Privates Ziel")
        self.assertEqual(self.client.post(self.url, self.link).status_code, 404)
        edit = {"action": "entry", "title": "Gemeinsam", "kind": "idea"}
        self.assertEqual(self.client.post(self.plan, edit).status_code, 404)
        share.role = "write"
        share.save()
        self.assertEqual(self.client.post(self.plan, dict(edit, entry=self.entry.pk)).status_code, 404)
        self.assertEqual(self.client.post(self.plan, edit).status_code, 302)
        self.assertEqual(self.trip.plan_entries.count(), 1)
        self.client.post(
            self.plan, {"action": "schedule", "entry": self.entry.pk, "previous": "", "day": "2027-04-03"}
        )
        self.assertEqual(str(self.entry.links.get().day), "2027-04-03")
        share.delete()
        self.assertEqual(self.client.get(self.plan).status_code, 404)
        self.login(self.owner)
        self.client.post(self.url, dict(self.link, action="revoke"))
        self.assertNotContains(self.client.get(self.plan), "Aktualisiert")
        self.entry.refresh_from_db()
        self.assertEqual(self.entry.body, "Aktualisiert")

    def test_edit_conflict_and_markdown(self):
        payload = {
            "action": "entry",
            "entry": self.entry.pk,
            "version": 1,
            "kind": "idea",
            "title": "Neuer Titel",
            "body": "**Idee** <script>alert(1)</script>",
        }
        self.client.post(self.url, payload)
        self.client.post(self.url, dict(payload, title="Veraltet"))
        page = self.client.get(self.url)
        self.assertContains(page, "Neuer Titel")
        self.assertContains(page, "<strong>Idee</strong>")
        self.assertNotContains(page, "<script>alert")
        self.assertNotContains(page, "Veraltet")
