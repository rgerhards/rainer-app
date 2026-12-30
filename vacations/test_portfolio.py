from datetime import date
from unittest import SkipTest
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse

from accounts.models import Account

if "vacations" not in settings.APP_MODULES:
    raise SkipTest("Reisen deaktiviert")

from .models import Destination, PlanningDraft, Vacation, VacationSource


class PortfolioTests(TestCase):
    def setUp(self):
        self.owner, self.guest = [
            Account.objects.create(user=get_user_model().objects.create_user(name), module_keys=["vacations"])
            for name in ("owner", "guest")
        ]
        self.draft = PlanningDraft.objects.create(space=Destination.objects.create(
            owner=self.owner.user, title="Reiseidee",
        ))
        self.itinerary = self.url("itinerary")
        self.login(self.owner)

    def login(self, account):
        self.client.force_login(account.user)
        session = self.client.session
        session["account_epoch"] = account.epoch
        session.save()

    def url(self, name, *args):
        return reverse(f"vacations:{name}", args=[self.draft.pk, *args])

    def test_owner_uploads_downloads_and_deletes_document(self):
        contents = b"<h1>Reiseunterlagen</h1>"
        upload = SimpleUploadedFile("Unterlagen.html", contents, content_type="text/html")
        self.assertRedirects(self.client.post(self.url("document_upload"), {"file": upload}), self.itinerary)
        document = self.draft.documents.get()
        self.assertContains(self.client.get(self.itinerary), "Unterlagen.html")

        response = self.client.get(self.url("document_download", document.pk))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["Content-Type"], "application/octet-stream")
        self.assertEqual(response.headers["Content-Disposition"], 'attachment; filename="Unterlagen.html"')
        self.assertEqual(response.headers["X-Content-Type-Options"], "nosniff")
        self.assertIn("no-store", response.headers["Cache-Control"])
        self.assertEqual(b"".join(response.streaming_content), contents)

        delete = self.url("document_delete", document.pk)
        self.assertContains(self.client.get(delete), "endgültig löschen?")
        self.assertTrue(self.draft.documents.exists())
        self.assertRedirects(self.client.post(delete), self.itinerary)
        self.assertFalse(self.draft.documents.exists())

    def test_oversized_document_is_rejected(self):
        upload = SimpleUploadedFile("Unterlagen.pdf", b"01234")
        with patch("vacations.portfolio.MAX_UPLOAD_BYTES", 4):
            response = self.client.post(self.url("document_upload"), {"file": upload})
        self.assertContains(response, "Wähle eine Datei mit höchstens 12 MB.")
        self.assertFalse(self.draft.documents.exists())

    def test_owner_creates_edits_completes_reopens_and_deletes_task(self):
        self.assertRedirects(self.client.post(self.url("planning_task_add"), {
            "title": "Bahn buchen", "due": "2027-01-03",
        }), self.itinerary)
        task = self.draft.planning_tasks.get()
        self.assertEqual(task.due, date(2027, 1, 3))
        self.assertFalse(task.done)
        self.assertContains(self.client.get(self.itinerary), task.title)

        done = self.url("planning_task_done", task.pk)
        self.assertEqual(self.client.get(done).status_code, 405)
        self.assertRedirects(self.client.post(done, {"done": "yes"}), self.itinerary)
        edit = self.url("planning_task_edit", task.pk)
        self.assertRedirects(self.client.post(edit, {
            "title": "Zugfahrt buchen", "due": "", "expected_version": task.version,
        }), self.itinerary)
        stale = self.client.post(edit, {"title": "Veralteter Titel", "expected_version": task.version})
        self.assertContains(stale, "Die Aufgabe wurde inzwischen geändert.")
        task.refresh_from_db()
        self.assertEqual(task.title, "Zugfahrt buchen")
        self.assertIsNone(task.due)
        self.assertTrue(task.done)
        self.assertRedirects(self.client.post(done, {"done": "no"}), self.itinerary)
        task.refresh_from_db()
        self.assertFalse(task.done)
        self.assertRedirects(self.client.post(self.url("planning_task_delete", task.pk)), self.itinerary)
        self.assertFalse(self.draft.planning_tasks.exists())

    def test_shared_draft_editor_can_access_portfolio(self):
        self.draft.shares.create(recipient=self.guest.user, role="write")
        document = self.draft.documents.create(filename="Bahn.pdf", content=b"Reiseunterlagen")
        self.login(self.guest)
        self.assertContains(self.client.get(self.itinerary), document.filename)
        response = self.client.get(self.url("document_download", document.pk))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(b"".join(response.streaming_content), b"Reiseunterlagen")
        self.assertRedirects(self.client.post(self.url("planning_task_add"), {
            "title": "Bahn buchen",
        }), self.itinerary)
        self.assertEqual(self.draft.planning_tasks.get().title, "Bahn buchen")

    def test_shared_draft_reader_cannot_access_portfolio(self):
        self.draft.shares.create(recipient=self.guest.user, role="read")
        document = self.draft.documents.create(filename="Privater Scan.pdf", content=b"privat")
        task = self.draft.planning_tasks.create(title="Private Aufgabe")
        self.login(self.guest)
        draft = self.client.get(reverse("vacations:atlas_goal", args=[self.draft.space_id]))
        self.assertContains(draft, self.draft.space.title)
        self.assertNotContains(draft, document.filename)
        self.assertNotContains(draft, task.title)

        for name, args in (
            ("document_upload", ()),
            ("document_download", (document.pk,)),
            ("document_delete", (document.pk,)),
            ("planning_task_add", ()),
            ("planning_task_edit", (task.pk,)),
            ("planning_task_delete", (task.pk,)),
        ):
            with self.subTest(route=name):
                self.assertEqual(self.client.get(self.url(name, *args)).status_code, 404)
                expected = 405 if name == "document_download" else 404
                self.assertEqual(self.client.post(self.url(name, *args)).status_code, expected)
        self.assertEqual(self.client.post(self.url("planning_task_done", task.pk), {"done": "yes"}).status_code, 404)

    def test_linked_plan_uses_trip_share_to_grant_portfolio_access(self):
        self.draft.shares.create(recipient=self.guest.user, role="write")
        trip = Vacation.objects.create(
            source=VacationSource.objects.create(owner=self.owner.user, checksum="trip"),
            first_line=1, last_line=1, destination="Reiseziel",
        )
        self.draft.vacation = trip
        self.draft.save(update_fields=["vacation"])
        document = self.draft.documents.create(filename="Bahn.pdf", content=b"Reiseunterlagen")
        download = self.url("document_download", document.pk)
        self.login(self.guest)
        self.assertEqual(self.client.get(download).status_code, 404)
        share = trip.shares.create(recipient=self.guest.user, role="write")
        response = self.client.get(download)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(b"".join(response.streaming_content), b"Reiseunterlagen")
        share.delete()
        self.assertEqual(self.client.get(download).status_code, 404)

    def test_convert_with_participant_and_edit_shared_timeline(self):
        self.draft.shares.create(recipient=self.guest.user, role="write")
        url = reverse("vacations:create") + f"?draft={self.draft.pk}"
        self.assertEqual(self.client.post(url, {
            "destination": "Reise", "participants": [self.guest.user.pk],
        }).status_code, 302)
        self.draft.refresh_from_db()
        trip = self.draft.vacation
        self.assertEqual(trip.participants.get().person, self.guest.user)
        self.login(self.guest)
        self.assertRedirects(self.client.post(reverse("vacations:start_plan", args=[trip.pk])), self.itinerary)
        new = {"action": "stage", "revision": "new", "title": "Bucht", "day": "2030-07-04"}
        self.assertRedirects(self.client.post(self.itinerary, new), self.itinerary)
        item = self.draft.stages.get()
        edit = self.client.get(self.itinerary, {"stage": item.pk})
        self.assertIn("tile.openstreetmap.org", edit["Content-Security-Policy"])
        update = dict(new, stage=item.pk, revision=edit.context["stage_revision"], title="Strand")
        self.assertRedirects(self.client.post(self.itinerary, update), self.itinerary)
        self.assertEqual(self.client.post(self.itinerary, update).status_code, 409)
        self.assertNotContains(self.client.get(self.itinerary, {"until": "2030-07-03"}), "Strand")
        self.assertContains(self.client.get(self.itinerary, {"since": "2030-07-04"}), "Strand")
        trip.shares.all().delete()
        self.assertEqual(self.client.get(self.itinerary).status_code, 404)

    def test_removed_planner_is_not_transferred_and_form_shows_error(self):
        url = reverse("vacations:create") + f"?draft={self.draft.pk}"
        share = self.draft.shares.create(recipient=self.guest.user, role="write")
        self.assertContains(self.client.get(url), "Als Mitreisende übernehmen")
        share.delete()
        response = self.client.post(url, {
            "destination": "Reise", "participants": [self.guest.user.pk],
        })
        self.assertContains(response, response.context["form"].errors["participants"][0])
        self.draft.refresh_from_db()
        self.assertIsNone(self.draft.vacation_id)
