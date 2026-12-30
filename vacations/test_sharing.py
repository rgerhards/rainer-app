from datetime import date
from importlib import import_module
from types import SimpleNamespace
from unittest import SkipTest

from django.apps import apps
from django.contrib.auth import get_user_model
from django.db import connection
from django.test import TestCase
from django.urls import reverse

from accounts.models import Account

if not apps.is_installed("vacations"):
    raise SkipTest("Urlaubshistorie ist in diesem Lauf deaktiviert.")

from .models import Vacation, VacationComment, VacationShare, VacationSharedText, VacationSource
from .sharing import visible_comments


class SharedTripTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        for username in ("rainer", "ulrike", "jan", "lea"):
            account = Account.objects.create(
                user=get_user_model().objects.create_user(username), module_keys=["tasks", "vacations"],
            )
            setattr(cls, username, account)
        cls.trip = Vacation.objects.create(
            source=VacationSource.objects.create(
                owner=cls.rainer.user, title="Private Quelle", text="Privater Originaltext", checksum="a" * 64,
            ),
            destination="Rundreise", hotel="Private Unterkunft", first_line=1, last_line=1,
            start_date=date(2026, 8, 24), end_date=date(2026, 8, 26),
        )
        cls.trip.stops.create(name="Private Station", latitude=48, longitude=10)
        cls.trip.comments.create(text="Private Bestandsnotiz")

    def login(self, account):
        self.client.force_login(account.user)
        session = self.client.session
        session["account_epoch"] = account.epoch
        session.save()

    def url(self, name, *args):
        return reverse(f"vacations:{name}", args=args)

    def share(self, account, role):
        self.client.post(self.url("grant_share", self.trip.pk), {"username": account.user.username, "role": role})
        return self.trip.shares.get(recipient=account.user)

    def test_four_accounts_have_separate_roles_and_private_details(self):
        overview = self.url("overview")
        shared = self.url("shared_detail", self.trip.pk)
        self.login(self.rainer)
        self.assertContains(self.client.get(self.url("detail", self.trip.pk)), shared)
        writer_share = self.share(self.ulrike, "write")
        self.share(self.jan, "read")
        self.trip.participants.create(person=self.lea.user)
        self.client.post(self.url("grant_share", self.trip.pk), {"username": "rainer", "role": "write"})
        self.assertFalse(self.trip.shares.filter(recipient=self.rainer.user).exists())
        self.login(self.ulrike)
        self.assertContains(self.client.get(overview, {"q": "Rundreise"}), "Von rainer geteilt")
        self.assertNotContains(self.client.get(overview, {"q": "Private Unterkunft"}), "Von rainer geteilt")
        page = self.client.get(shared)
        self.assertContains(page, "Lesen und Bearbeiten")
        for text in ("Private Unterkunft", "Private Station", "Private Bestandsnotiz", "Privater Originaltext"):
            self.assertNotContains(page, text)
        self.assertEqual(self.client.get(self.url("detail", self.trip.pk)).status_code, 404)
        self.assertEqual(self.client.get(self.url("original", self.trip.source_id)).status_code, 404)
        self.assertEqual(self.client.post(self.url("delete_trip", self.trip.pk)).status_code, 404)
        title = self.url("edit_trip", self.trip.pk, "titel")
        self.assertRedirects(self.client.post(title, {"destination": "Neuer Titel", "version": 1}), shared)
        self.login(self.jan)
        self.assertContains(self.client.get(shared), "Neuer Titel")
        self.assertEqual(self.client.post(title, {"destination": "Verboten", "version": 2}).status_code, 404)
        self.login(self.lea)
        self.assertEqual(self.client.get(shared).status_code, 404)
        self.assertNotContains(self.client.get(overview), "Neuer Titel")
        self.login(self.rainer)
        self.client.post(self.url("grant_share", self.trip.pk), {"share_id": writer_share.pk, "role": "read"})
        self.login(self.ulrike)
        self.assertEqual(self.client.post(title, {"destination": "Nach Herabstufung", "version": 2}).status_code, 404)
        self.login(self.rainer)
        self.client.post(self.url("revoke_share", writer_share.pk))
        stale = self.client.post(self.url("grant_share", self.trip.pk), {"share_id": writer_share.pk, "role": "write"})
        self.assertEqual(stale.status_code, 404)
        self.assertFalse(self.trip.shares.filter(recipient=self.ulrike.user).exists())

    def test_new_participant_can_edit_shared_trip_without_access_to_private_entries(self):
        manage = self.url("manage_participants", self.trip.pk)
        shared = self.url("shared_detail", self.trip.pk)
        title = self.url("edit_trip", self.trip.pk, "titel")
        self.login(self.rainer)
        self.assertRedirects(self.client.post(manage, {"username": "lea"}), f"{shared}#mitreisende")
        self.assertTrue(self.trip.participants.filter(person=self.lea.user).exists())
        share = self.trip.shares.get(recipient=self.lea.user)
        self.assertEqual(share.role, VacationShare.Role.WRITE)
        self.login(self.lea)
        page = self.client.get(shared)
        self.assertContains(page, "Lesen und Bearbeiten")
        self.assertNotContains(page, "Private Bestandsnotiz")
        self.assertRedirects(self.client.post(title, {"destination": "Neuer Titel", "version": 1}), shared)
        self.assertEqual(self.client.post(manage, {"username": "jan"}).status_code, 404)

        self.login(self.rainer)
        self.client.post(self.url("grant_share", self.trip.pk), {"share_id": share.pk, "role": "read"})
        self.client.post(manage, {"username": "lea"})
        share.refresh_from_db()
        self.assertEqual(share.role, VacationShare.Role.READ)
        self.login(self.lea)
        self.assertEqual(self.client.post(title, {"destination": "Verboten", "version": 2}).status_code, 404)
        self.login(self.rainer)
        self.client.post(self.url("revoke_share", share.pk))
        self.client.post(manage, {"username": "lea"})
        self.login(self.lea)
        self.assertEqual(self.client.get(shared).status_code, 404)

    def test_adding_participant_respects_existing_read_share(self):
        self.login(self.rainer)
        share = self.share(self.jan, VacationShare.Role.READ)
        self.client.post(self.url("manage_participants", self.trip.pk), {"username": "jan"})
        self.assertTrue(self.trip.participants.filter(person=self.jan.user).exists())
        share.refresh_from_db()
        self.assertEqual(share.role, VacationShare.Role.READ)

    def test_removing_participant_revokes_trip_and_text_access(self):
        self.login(self.rainer)
        manage = self.url("manage_participants", self.trip.pk)
        shared = self.url("shared_detail", self.trip.pk)
        self.client.post(manage, {"username": "lea"})
        participant = self.trip.participants.get(person=self.lea.user)
        entry = self.trip.comments.get()
        entry.shares.create(recipient=self.lea.user)
        self.login(self.lea)
        self.assertContains(self.client.get(shared), entry.text)

        self.login(self.rainer)
        self.assertRedirects(self.client.post(manage, {"remove": participant.pk}), f"{shared}#mitreisende")
        self.assertFalse(self.trip.participants.filter(person=self.lea.user).exists())
        self.assertFalse(self.trip.shares.filter(recipient=self.lea.user).exists())
        self.assertFalse(entry.shares.exists())
        entry.refresh_from_db()
        self.assertEqual(entry.text, "Private Bestandsnotiz")
        self.login(self.lea)
        self.assertEqual(self.client.get(shared).status_code, 404)

    def test_individual_text_sharing_revocation_and_retention(self):
        self.login(self.rainer)
        writer_share = self.share(self.ulrike, "write")
        self.share(self.jan, "read")
        self.login(self.ulrike)
        new_entry = self.url("private_entry_new", self.trip.pk)
        payload = {"kind": "journal", "version": 1, "day": "2026-08-25"}
        self.assertEqual(self.client.post(new_entry, {
            **payload, "text": "Nur für Jan", "recipients": [str(self.jan.user_id)],
        }).status_code, 302)
        self.assertEqual(self.client.post(new_entry, {**payload, "text": "Nur für mich"}).status_code, 302)
        entry = VacationComment.objects.get(text="Nur für Jan")
        self.assertIsNone(entry.vacation_id)  # Legacy readers see only owner-authored records.
        self.assertEqual(entry.trip_id, self.trip.pk)
        self.login(self.rainer)
        self.assertNotContains(self.client.get(self.url("shared_detail", self.trip.pk)), "Nur für Jan")
        self.assertEqual(self.client.get(self.url("private_entry", entry.pk)).status_code, 404)
        self.login(self.jan)
        self.assertEqual(list(visible_comments(self.trip, self.jan.user).values_list("text", flat=True)), ["Nur für Jan"])
        self.assertContains(self.client.get(self.url("shared_detail", self.trip.pk)), "Nur für Jan")
        self.assertEqual(self.client.get(self.url("private_entry", entry.pk)).status_code, 404)
        self.login(self.ulrike)
        self.assertEqual(self.client.post(self.url("private_entry", entry.pk), {
            **payload, "text": "Neue private Fassung",
        }).status_code, 302)
        self.assertFalse(entry.shares.exists())
        payload["version"] = 2
        self.client.post(self.url("private_entry", entry.pk), {
            **payload, "text": "Erneut für Jan", "recipients": [str(self.jan.user_id)],
        })
        self.login(self.rainer)
        self.client.post(self.url("revoke_share", writer_share.pk))
        self.assertFalse(entry.shares.exists())
        self.share(self.ulrike, "read")
        self.assertFalse(visible_comments(self.trip, self.jan.user).exists())
        self.client.post(self.url("delete_trip", self.trip.pk))
        self.assertFalse(Vacation.objects.filter(pk=self.trip.pk).exists())
        entry.refresh_from_db()
        self.assertIsNone(entry.trip_id)
        self.assertEqual(entry.author, self.ulrike.user)
        self.login(self.ulrike)
        self.assertContains(self.client.get(self.url("private_journal")), "Erneut für Jan")

    def test_old_editor_and_stale_tabs_do_not_change_grants(self):
        self.login(self.rainer)
        membership = self.share(self.jan, "read")
        entry = self.trip.comments.get()
        grant = entry.shares.create(recipient=self.jan.user)
        page = self.url("private_entry", entry.pk)
        old = self.url("detail", self.trip.pk)
        self.assertRedirects(self.client.get(old, {"kommentar": entry.pk}), page)
        self.client.post(old, {"action": "save-comment", "comment_id": entry.pk, "text": "Entwurf"})
        self.assertTrue(entry.shares.exists())
        self.client.post(self.url("revoke_comment_share", grant.pk))
        draft = {"kind": "note", "version": entry.version, "text": "Entwurf", "recipients": [self.jan.user_id]}
        self.assertEqual(self.client.post(page, draft).status_code, 409)
        self.assertFalse(entry.shares.exists())
        entry.refresh_from_db()
        draft["version"] = entry.version
        entry.shares.create(recipient=self.jan.user)
        self.client.post(self.url("revoke_share", membership.pk))
        self.share(self.jan, "read")
        self.assertEqual(self.client.post(page, draft).status_code, 409)
        self.assertFalse(entry.shares.exists())

    def test_independent_shared_fields_and_revision_conflicts(self):
        self.login(self.rainer)
        self.share(self.ulrike, "write")
        self.share(self.jan, "read")
        title_url = self.url("edit_trip", self.trip.pk, "titel")
        dates_url = self.url("edit_trip", self.trip.pk, "daten")
        comment_url = self.url("shared_entry_new", self.trip.pk, "comment")
        self.client.post(title_url, {"destination": "Bahnreise", "version": 1})
        self.client.post(comment_url, {"text": "Wir fahren mit der Bahn", "version": 1})
        entry = self.trip.shared_texts.get(kind=VacationSharedText.Kind.COMMENT)
        self.login(self.ulrike)
        self.assertEqual(self.client.post(dates_url, {
            "start_date": "2026-08-24", "end_date": "2026-08-27", "version": 1,
        }).status_code, 302)
        self.assertContains(self.client.post(title_url, {
            "destination": "Alter Titelentwurf", "version": 1,
        }), "Bahnreise", status_code=409)
        edit = self.url("shared_entry_edit", self.trip.pk, entry.pk)
        self.assertEqual(self.client.post(edit, {"text": "Umstieg in Köln", "version": 1}).status_code, 302)
        self.login(self.rainer)
        response = self.client.post(edit, {"text": "Entwurf aus dem alten Tab", "version": 1})
        self.assertContains(response, "Umstieg in Köln", status_code=409)
        self.assertContains(response, "Entwurf aus dem alten Tab", status_code=409)
        self.assertEqual(list(entry.revisions.values_list("text", flat=True)), [
            "Umstieg in Köln", "Wir fahren mit der Bahn",
        ])
        self.login(self.jan)
        self.assertEqual(self.client.post(edit, {"text": "Nur lesen", "version": 2}).status_code, 404)
        self.assertContains(self.client.get(self.url("shared_detail", self.trip.pk)), "Umstieg in Köln")

    def test_authorless_legacy_rows_are_owner_only_and_survive_trip_deletion(self):
        with connection.cursor() as cursor:
            cursor.execute(
                "INSERT INTO vacations_vacationcomment (vacation_id, day, text) VALUES (%s, NULL, %s)",
                [self.trip.pk, "Legacy"],
            )
        entry = VacationComment.objects.get(text="Legacy")
        self.trip.shares.create(recipient=self.jan.user, role=VacationShare.Role.READ)
        self.assertFalse(visible_comments(self.trip, self.jan.user).exists())
        self.assertIn(entry, list(visible_comments(self.trip, self.rainer.user)))
        self.trip.delete()
        entry.refresh_from_db()
        self.assertEqual(entry.author, self.rainer.user)
        self.assertIsNone(entry.trip_id)

    def test_existing_notes_are_copied_once_and_matching_comments_are_not_duplicated(self):
        matching = "Private Bestandsnotiz"
        self.trip.notes = matching
        self.trip.save(update_fields=["notes"])
        another = Vacation.objects.create(
            source=self.trip.source, first_line=1, last_line=1, notes="Nur in alten Reiseangaben",
        )
        backfill = import_module("vacations.migrations.0012_private_comments").backfill_private_comments
        for _ in range(2):
            backfill(apps, SimpleNamespace(connection=connection))
        self.assertEqual(self.trip.comments.filter(text=matching).count(), 1)
        copied = another.comments.get()
        self.assertEqual(copied.text, another.notes)
        self.assertEqual(copied.author, self.rainer.user)
        self.assertEqual(copied.kind, VacationComment.Kind.NOTE)
        self.assertFalse(copied.shares.exists())

    def test_new_undated_trip_keeps_manual_note_in_personal_journal_only(self):
        self.login(self.rainer)
        response = self.client.post(self.url("create"), {"destination": "Ohne Datum", "notes": "Nur in meinem Buch"})
        trip = Vacation.objects.get(destination="Ohne Datum")
        self.assertRedirects(response, self.url("detail", trip.pk))
        self.assertIsNone(trip.start_date)
        self.assertEqual(trip.notes, "")
        self.assertNotIn("Nur in meinem Buch", trip.source.text)
        self.assertEqual(trip.comments.get().text, "Nur in meinem Buch")
