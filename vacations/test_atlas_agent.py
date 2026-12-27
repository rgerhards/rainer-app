from datetime import timedelta
from unittest import SkipTest

from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import Account
from core.agents import digest, new_token
from core.models import AgentToken

if "vacations" not in settings.APP_MODULES:
    raise SkipTest("Urlaubshistorie ist in diesem Lauf deaktiviert.")

from .atlas_agent import READ_SCOPE, WRITE_SCOPE
from .models import AtlasEntry, Destination, PlanningDraft, Vacation, VacationShare, VacationSource


class AtlasAgentTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        create = get_user_model().objects.create_user
        cls.owner = Account.objects.create(user=create(username="owner"), module_keys=["vacations"])
        cls.other = Account.objects.create(user=create(username="other"), module_keys=["vacations"])
        for account, prefix in ((cls.owner, "own"), (cls.other, "foreign")):
            destination = Destination.objects.create(owner=account.user, title=f"{prefix} destination")
            source = VacationSource.objects.create(
                owner=account.user, checksum=prefix, text=f"{prefix} source text",
            )
            trip = Vacation.objects.create(
                source=source, first_line=1, last_line=1, destination=f"{prefix} trip",
                hotel=f"{prefix} hotel", notes=f"{prefix} private notes",
            )
            goal_entry = AtlasEntry.objects.create(destination=destination, title=f"{prefix} goal entry")
            trip_entry = AtlasEntry.objects.create(vacation=trip, title=f"{prefix} trip entry")
            setattr(cls, f"{prefix}_destination", destination)
            setattr(cls, f"{prefix}_trip", trip)
            setattr(cls, f"{prefix}_goal_entry", goal_entry)
            setattr(cls, f"{prefix}_trip_entry", trip_entry)
        VacationShare.objects.create(
            vacation=cls.foreign_trip, recipient=cls.owner.user, role=VacationShare.Role.WRITE,
        )

    def agent(self, *scopes):
        token = new_token()
        AgentToken.objects.create(
            name="Atlas test", account=self.owner, account_epoch=self.owner.epoch,
            token_digest=digest(token), scopes=list(scopes), expires_at=timezone.now() + timedelta(days=1),
        )
        return Client(headers={"Authorization": f"Bearer {token}"}, enforce_csrf_checks=True)

    def test_scopes_are_independent_and_catalog_is_owner_only(self):
        catalog = reverse("vacations:atlas_agent_catalog")
        create = reverse("vacations:atlas_agent_create")
        update = reverse("vacations:atlas_agent_update", args=[self.own_goal_entry.pk])
        self.assertEqual(self.client.get(catalog).status_code, 401)
        self.assertEqual(self.agent(WRITE_SCOPE).get(catalog).status_code, 403)
        agent = self.agent(READ_SCOPE)
        self.assertEqual(agent.post(create, {}, content_type="application/json").status_code, 403)
        self.assertEqual(agent.patch(update, {}, content_type="application/json").status_code, 403)
        response = agent.get(catalog)
        self.assertEqual(response.status_code, 200)
        self.assertIn("no-store", response.headers["Cache-Control"])
        self.assertNotContains(response, "foreign")
        self.assertNotContains(response, "own private notes")
        self.assertNotContains(response, "own source text")
        self.assertNotContains(response, "own hotel")
        data = response.json()
        self.assertEqual([row["id"] for row in data["destinations"]], [self.own_destination.pk])
        self.assertEqual([row["id"] for row in data["vacations"]], [self.own_trip.pk])
        self.assertEqual([row["id"] for row in data["entries"]], [self.own_goal_entry.pk, self.own_trip_entry.pk])

    def test_idea_focus_is_owner_only(self):
        PlanningDraft.objects.create(space=self.own_destination, focus=["climate", "car"], show_as_guide=True)
        other = PlanningDraft.objects.create(space=self.foreign_destination, focus=["flight"])
        other.shares.create(recipient=self.owner.user, role="write")
        data = self.agent(READ_SCOPE).get(reverse("vacations:atlas_agent_catalog")).json()
        idea, = data["destinations"]
        self.assertTrue(idea["is_idea"])
        self.assertTrue(idea["as_guide"])
        self.assertEqual(idea["focus"], ["climate", "car"])

    def test_write_scope_cannot_modify_foreign_or_guest_entries(self):
        agent = self.agent(WRITE_SCOPE)
        create = reverse("vacations:atlas_agent_create")
        for field, parent in (("destination_id", self.foreign_destination), ("vacation_id", self.foreign_trip)):
            with self.subTest(field=field):
                response = agent.post(create, {field: parent.pk, "title": "New"}, content_type="application/json")
                self.assertEqual(response.status_code, 404)
        for entry in (self.foreign_goal_entry, self.foreign_trip_entry):
            with self.subTest(vacation_id=entry.vacation_id):
                url = reverse("vacations:atlas_agent_update", args=[entry.pk])
                response = agent.patch(url, {"version": entry.version, "title": "Altered"},
                                       content_type="application/json")
                self.assertEqual(response.status_code, 404)
        self.assertEqual(AtlasEntry.objects.count(), 4)

    def test_create_and_partial_update_with_version_check(self):
        agent = self.agent(WRITE_SCOPE)
        response = agent.post(reverse("vacations:atlas_agent_create"), {
            "destination_id": self.own_destination.pk, "title": "Reiseziel", "kind": self.own_goal_entry.kind,
            "body": "Planung", "latitude": 48.0, "longitude": 8.0,
        }, content_type="application/json")
        self.assertEqual(response.status_code, 201)
        data = response.json()
        self.assertEqual(set(data), {"id", "version"})
        update = reverse("vacations:atlas_agent_update", args=[data["id"]])
        for payload in ({"body": "Ohne Version"}, {"version": data["version"], "vacation_id": self.own_trip.pk}):
            self.assertEqual(agent.patch(update, payload, content_type="application/json").status_code, 400)
        response = agent.patch(update, {"version": data["version"], "body": "Geprüft"}, content_type="application/json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"id": data["id"], "version": data["version"] + 1})
        response = agent.patch(update, {"version": data["version"], "body": "Veraltet"}, content_type="application/json")
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json(), {"error": "version_conflict"})
        entry = AtlasEntry.objects.get(pk=data["id"])
        self.assertEqual(entry.body, "Geprüft")
        self.assertEqual(entry.title, "Reiseziel")
        self.assertEqual(entry.destination_id, self.own_destination.pk)
        self.assertEqual(entry.latitude, 48)
        self.assertEqual(entry.longitude, 8)

    def test_create_trip_entry_rejects_bad_json_and_ambiguous_parent(self):
        agent = self.agent(WRITE_SCOPE)
        url = reverse("vacations:atlas_agent_create")
        for data in ("{", {"vacation_id": self.own_trip.pk, "destination_id": self.own_destination.pk}):
            with self.subTest(data=data):
                self.assertEqual(agent.post(url, data, content_type="application/json").status_code, 400)
        response = agent.post(url, {
            "vacation_id": self.own_trip.pk, "title": "Planung", "kind": self.own_trip_entry.kind,
        }, content_type="application/json")
        self.assertEqual(response.status_code, 201)
        self.assertEqual(AtlasEntry.objects.get(pk=response.json()["id"]).vacation_id, self.own_trip.pk)
