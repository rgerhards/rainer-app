from unittest import SkipTest

from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from accounts.models import Account

if "vacations" not in settings.APP_MODULES:
    raise SkipTest("Reisen deaktiviert")

from .models import AtlasEntry, Destination, PlanningDraft, Vacation, VacationShare, VacationSource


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

    def test_long_lived_idea_becomes_guide_without_trip_or_copy(self):
        response = self.client.post(self.index, {"action": "new_draft", "title": "Roadtrip Iberien"}, follow=True)
        draft = PlanningDraft.objects.get()
        self.assertIsNone(draft.guide_id)
        url = reverse("vacations:atlas_goal", args=[draft.space_id])
        self.assertRedirects(response, reverse("vacations:itinerary", args=[draft.pk]), fetch_redirect_response=False)
        self.assertContains(response, f'<a href="{url}">Zum Atlas</a>', html=True)
        new = {"action": "quick_link", "source": "www.booking.com/hotel/es/example.html"}
        self.client.post(url, new)
        self.client.post(url, new)
        entry = draft.space.entries.get()
        self.assertEqual(entry.kind, "lodging")
        self.assertEqual(entry.source, "https://www.booking.com/hotel/es/example.html")
        self.client.post(url, {"action": "guide", "show": "yes"})
        draft.refresh_from_db()
        self.assertTrue(draft.show_as_guide)
        self.assertContains(self.client.get(url), "Reiseführer")
        self.assertIn(draft.space, self.client.get(self.index).context["goals"])
        self.assertEqual(draft.space.entries.get().pk, entry.pk)
        self.assertEqual(Vacation.objects.count(), 1)
        self.assertEqual(VacationSource.objects.count(), 1)

    def test_draft_access_and_explicit_conversion(self):
        response = self.client.post(self.url, {"action": "new_draft", "title": "Ausflug"}, follow=True)
        draft = PlanningDraft.objects.get()
        self.assertEqual(draft.guide, self.goal)
        url = reverse("vacations:atlas_goal", args=[draft.space_id])
        self.assertRedirects(response, reverse("vacations:itinerary", args=[draft.pk]), fetch_redirect_response=False)
        self.assertContains(response, f'<a href="{url}">Zum Atlas</a>', html=True)
        create = reverse("vacations:create") + f"?draft={draft.pk}"
        self.goal.entries.create(title="Privates Hotel")
        self.client.post(self.url, {"action": "select_draft", "draft": draft.pk, "entry": self.entry.pk})
        invite = {"action": "invite", "username": "guest", "role": "read"}
        self.client.post(url, invite)
        self.login(self.other)
        response = self.client.get(url)
        self.assertContains(response, "Wanderweg")
        self.assertNotContains(response, "Privates Hotel")
        self.assertNotContains(response, "Privates Ziel")
        self.assertNotContains(response, "Link speichern")
        payload = {"action": "quick_link", "source": "https://example.org/hike"}
        self.assertEqual(self.client.post(url, payload).status_code, 404)
        focus = {"action": "focus", "topic": "climate", "active": "yes"}
        self.assertEqual(self.client.post(url, focus).status_code, 404)
        self.assertEqual(self.client.get(create).status_code, 404)
        self.login(self.owner)
        self.client.post(url, dict(invite, role="write"))
        self.login(self.other)
        self.assertEqual(self.client.post(url, payload).status_code, 302)
        self.client.post(url, focus)
        self.client.post(url, dict(focus, topic="flight"))
        draft.refresh_from_db()
        self.assertEqual(draft.focus, ["climate", "flight"])
        self.assertEqual(self.client.post(url, {"action": "entry", "entry": self.entry.pk}).status_code, 404)
        self.assertEqual(self.client.post(url, {"action": "guide", "show": "yes"}).status_code, 404)
        self.assertEqual(self.client.post(url, invite).status_code, 404)
        self.login(self.owner)
        self.assertContains(self.client.get(create), "Ausflug")
        for _ in range(2):
            self.assertEqual(
                self.client.post(create, {"destination": "Ausflug", "links": [self.entry.pk]}).status_code,
                302,
            )
        draft.refresh_from_db()
        self.assertEqual(Vacation.objects.count(), 2)
        self.assertNotEqual(draft.vacation, self.trip)
        self.assertEqual(draft.vacation.atlas_destinations.count(), 2)
        self.assertFalse(draft.vacation.shares.exists())
        self.assertEqual(draft.vacation.atlas_links.get().entry, self.entry)
        self.client.post(url, {"action": "withdraw", "share": draft.shares.get().pk})
        self.login(self.other)
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.client.post(url, payload).status_code, 404)

    def test_quick_links_are_scoped_and_validated(self):
        self.login(self.other)
        payload = {"action": "quick_link", "source": "https://www.komoot.com/tour/42"}
        for target in (f"goal-{self.goal.pk}", f"trip-{self.trip.pk}"):
            self.client.post(self.index, dict(payload, target=target))
        for invalid in ("javascript:alert(1)", "ftp://example.org", "https://user:pass@example.com"):
            self.client.post(self.index, dict(payload, source=invalid))
        self.assertFalse(Destination.objects.filter(owner=self.other.user).exists())
        self.assertEqual(AtlasEntry.objects.count(), 1)
        self.client.post(self.index, payload)
        self.assertEqual(Destination.objects.get(owner=self.other.user).entries.get().kind, "outing")
        self.client.post(self.index, {"action": "seed"})
        self.assertNotContains(self.client.get(self.index), "Beide Reiseziele hinzufügen")

    def test_montenegro_regional_climates_and_supplement(self):
        self.client.post(self.index, {"action": "seed"})
        goal = Destination.objects.get(example="Montenegro")
        url = reverse("vacations:atlas_goal", args=[goal.pk])
        climates = goal.entries.filter(kind="climate")
        self.assertEqual(climates.count(), 3)
        for entry in climates:
            self.assertEqual(len(entry.climate), 12)
        climates.filter(title__contains="Kotor").delete()
        goal.entries.filter(kind="flight").update(body="Eigene Recherche", version=2)
        goal.entries.filter(kind="car").update(kind="route")
        for _ in range(2):
            self.client.post(url, {"action": "supplement"})
        self.assertEqual(climates.count(), 3)
        self.assertEqual(goal.entries.get(kind="flight").body, "Eigene Recherche")
        self.assertEqual(goal.entries.filter(kind="car").count(), 1)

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
