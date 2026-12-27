from datetime import UTC, date, datetime
from unittest import SkipTest, skipUnless
from uuid import uuid4

from django.apps import apps
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from accounts.models import Account

if not apps.is_installed("vacations") or not apps.is_installed("timeline"):
    raise SkipTest("Reisen oder Zeitachse ist deaktiviert.")

from timeline.models import TimelinePoint, TimelineRecord

from .location_models import VacationLocationShare
from .models import Vacation, VacationShare, VacationSource


class VacationLocationSharingTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        users = get_user_model().objects
        cls.owner = Account.objects.create(user=users.create_user("Reiseeigentuemer"), module_keys=["vacations"])
        cls.sender = Account.objects.create(
            user=users.create_user("Standortinhaber"), module_keys=["vacations", "timeline"],
        )
        cls.viewer = Account.objects.create(user=users.create_user("Reisemitglied"), module_keys=["vacations"])
        cls.other = Account.objects.create(user=users.create_user("AnderePerson"), module_keys=["vacations"])
        source = VacationSource.objects.create(owner=cls.owner.user, title="Reisen", checksum="a" * 64)
        cls.trip = Vacation.objects.create(
            source=source, first_line=1, last_line=1, destination="Reise während der Zeitumstellung",
            start_date=date(2025, 10, 25), end_date=date(2025, 10, 27),
        )
        cls.membership = VacationShare.objects.create(vacation=cls.trip, recipient=cls.sender.user, role="read")
        for account in (cls.viewer, cls.other):
            VacationShare.objects.create(vacation=cls.trip, recipient=account.user, role="read")
        record = TimelineRecord.objects.create(owner=cls.sender.user, sha256="b" * 64, kind="timelinePath")
        cls.points = [
            cls.fix(record, 0, "2025-10-25T06:59:00+00:00", 10.9),  # before departure
            cls.fix(record, 1, "2025-10-25T07:00:00+00:00", 11.1),
            cls.fix(record, 2, "2025-10-25T21:59:00+00:00", 11.2),
            cls.fix(record, 3, "2025-10-25T22:00:00+00:00", 12.1),  # next local day
            cls.fix(record, 4, "2025-10-26T00:30:00+00:00", 12.2),  # 02:30 CEST
            cls.fix(record, 5, "2025-10-26T01:30:00+00:00", 12.3),  # 02:30 CET
            cls.fix(record, 6, "2025-10-27T16:59:00+00:00", 13.1),
            cls.fix(record, 7, "2025-10-27T17:00:00+00:00", 13.9),  # at the exclusive end
        ]
        other_record = TimelineRecord.objects.create(owner=cls.viewer.user, sha256="c" * 64, kind="visit")
        cls.fix(other_record, 0, "2025-10-25T09:00:00+00:00", 99.0)

    @staticmethod
    def fix(record, ordinal, observed_at, longitude):
        return TimelinePoint.objects.create(
            record=record, ordinal=ordinal,
            observed_at=datetime.fromisoformat(observed_at), latitude=50, longitude=longitude,
        )

    def login(self, account):
        self.client.force_login(account.user)
        session = self.client.session
        session["account_epoch"] = account.epoch
        session.save()

    def url(self, action, share=None, trip=None):
        args = [(trip or self.trip).pk]
        if share:
            args.append(share.pk)
        return reverse(f"vacations:location-{action}", args=args)

    def preview(self, share=None, trip=None, **dates):
        response = self.client.post(self.url("edit" if share else "new", share, trip), {
            "starts": "2025-10-25T09:00", "ends": "2025-10-27T18:00", "time_zone": "Europe/Berlin",
            "confirm_boundaries": "on",
            **dates,
        })
        self.assertTemplateUsed(response, "vacations/location_preview.html")
        self.assertIn("no-store", response.headers["Cache-Control"])
        return response.context

    def grant(self, recipient, days, preview=None, share=None, trip=None):
        preview = preview or self.preview(share, trip)
        result = self.client.post(self.url("update" if share else "confirm", share, trip), {
            "preview": preview["token"], "recipient": recipient.user_id, "day": days,
            "section": list(preview["sections"]),
        })
        self.assertRedirects(result, self.url("sharing", trip=trip), fetch_redirect_response=False)
        return VacationLocationShare.objects.get(vacation=trip or self.trip, recipient=recipient.user)

    def test_explicit_people_days_and_boundaries_with_no_reciprocal_access(self):
        self.login(self.owner)
        self.assertEqual(self.client.get(self.url("sharing")).context["incoming"], [])

        self.login(self.sender)
        preview = self.preview()
        self.assertFalse(any(section["selected"] for _, _, rows in preview["day_groups"] for section in rows))
        self.assertEqual(len(preview["day_groups"]), 3)
        owner_share = self.grant(self.owner, ["2025-10-25", "2025-10-27"], preview)
        viewer_share = self.grant(self.viewer, ["2025-10-26"])
        self.fix(self.points[0].record, 8, "2025-10-25T09:00:00+00:00", 11.9)
        self.assertEqual(self.client.get(self.url("sharing")).context["incoming"], [])

        self.login(self.owner)
        response = self.client.get(self.url("received", owner_share))
        self.assertIn("no-store", response.headers["Cache-Control"])
        self.assertEqual(response.context["geometry"], [[[50, 11.1], [50, 11.2]], [[50, 13.1]]])
        self.assertEqual(self.client.get(self.url("received", viewer_share)).status_code, 404)

        self.login(self.viewer)
        self.assertEqual(self.client.get(self.url("received", viewer_share)).context["geometry"], [
            [[50, 12.1], [50, 12.2], [50, 12.3]],
        ])
        self.login(self.other)
        self.assertEqual(self.client.get(self.url("received", owner_share)).status_code, 404)
        self.assertEqual(self.client.get(self.url("sharing")).context["incoming"], [])

    def test_shortening_removes_fixes_and_reextension_does_not_restore_them(self):
        self.login(self.sender)
        share = self.grant(self.owner, ["2025-10-25", "2025-10-26", "2025-10-27"])
        self.trip.end_date = date(2025, 10, 26)
        self.trip.save(update_fields=["end_date"])
        self.trip.end_date = date(2025, 11, 1)
        self.trip.save(update_fields=["end_date"])
        share.refresh_from_db()
        self.assertEqual(share.ends_at, datetime(2025, 10, 26, 23, tzinfo=UTC))
        self.assertEqual(list(share.days.values_list("day", flat=True)), [date(2025, 10, 25), date(2025, 10, 26)])
        self.points[1].delete()
        self.login(self.owner)
        response = self.client.get(self.url("received", share))
        self.assertEqual(response.context["geometry"], [
            [[50, 11.2]], [[50, 12.1], [50, 12.2], [50, 12.3]],
        ])

    def test_disconnected_source_fixes_and_conflicting_trip_assignments_stay_private(self):
        self.login(self.sender)
        share = self.grant(self.owner, ["2025-10-26"])
        self.points[4].delete()
        another = Vacation.objects.create(
            source=self.trip.source, first_line=2, last_line=2, destination="Andere Reise",
            start_date=self.trip.start_date, end_date=self.trip.end_date,
        )
        VacationShare.objects.create(vacation=another, recipient=self.sender.user, role="write")
        context = self.preview(trip=another)
        self.assertFalse(next(items for day, _, items in context["day_groups"] if day == date(2025, 10, 26)))
        self.login(self.owner)
        response = self.client.get(self.url("received", share))
        self.assertEqual(response.context["geometry"], [[[50, 12.1]], [[50, 12.3]]])

    def test_revoking_membership_ends_locations_and_old_confirmation(self):
        self.login(self.sender)
        share = self.grant(self.owner, ["2025-10-26"])
        pending = self.preview()
        self.login(self.owner)
        self.client.post(reverse("vacations:revoke_share", args=[self.membership.pk]))
        self.assertFalse(VacationLocationShare.objects.filter(pk=share.pk).exists())
        VacationShare.objects.create(vacation=self.trip, recipient=self.sender.user, role="read")
        self.assertEqual(self.client.get(self.url("received", share)).status_code, 404)
        self.login(self.sender)
        response = self.client.post(self.url("confirm"), {
            "preview": pending["token"], "recipient": self.viewer.user_id, "day": ["2025-10-26"],
            "section": list(pending["sections"]),
        })
        self.assertRedirects(response, self.url("new"), fetch_redirect_response=False)
        self.assertFalse(VacationLocationShare.objects.exists())

    def test_edit_shows_saved_days_and_only_changes_one_recipient(self):
        self.login(self.sender)
        share = self.grant(self.owner, ["2025-10-25", "2025-10-27"])
        other_share = self.grant(self.viewer, ["2025-10-26"])
        preview = self.preview(share)
        self.assertEqual([(day.day, checked) for day, checked, _ in preview["day_groups"]], [
            (25, True), (26, False), (27, True),
        ])
        self.grant(self.owner, ["2025-10-25"], preview, share)
        replay = self.client.post(self.url("update", share), {
            "preview": preview["token"], "day": ["2025-10-27"], "section": list(preview["sections"]),
        })
        self.assertRedirects(replay, self.url("edit", share), fetch_redirect_response=False)
        self.assertEqual(list(share.days.values_list("day", flat=True)), [date(2025, 10, 25)])
        self.assertEqual(list(other_share.days.values_list("day", flat=True)), [date(2025, 10, 26)])
        selected = self.preview(share)
        response = self.client.post(self.url("update", share), {"preview": selected["token"]})
        self.assertRedirects(response, self.url("sharing"), fetch_redirect_response=False)
        self.assertFalse(VacationLocationShare.objects.filter(pk=share.pk).exists())
        self.assertTrue(VacationLocationShare.objects.filter(pk=other_share.pk).exists())

    def test_second_occurrence_of_repeated_hour_and_revoke_with_modules_disabled(self):
        self.login(self.sender)
        preview = self.preview(starts="2025-10-26T02:25", starts_fold="1", ends="2025-10-26T02:35", ends_fold="1")
        self.assertEqual(list(preview["sections"].values()), [[[50, 12.3]]])
        share = self.grant(self.owner, ["2025-10-26"], preview)
        self.sender.module_keys = ["tasks"]
        self.sender.save(update_fields=["module_keys"])
        revoke = self.client.post(self.url("revoke", share), {"next": "settings"})
        self.assertRedirects(revoke, reverse("sharing_settings"))
        self.assertFalse(VacationLocationShare.objects.filter(pk=share.pk).exists())

    @skipUnless(apps.is_installed("lunch"), "Standorttagebuch ist deaktiviert.")
    def test_diary_uses_only_selected_recorded_sections(self):
        diary = apps.get_model("lunch", "LocationDiaryPoint")
        session = uuid4()
        for minute, longitude in [(1, 8.101), (2, 8.102)]:
            diary.objects.create(
                account=self.sender, session_id=session, point_id=uuid4(), accuracy=8,
                recorded_at=datetime(2025, 10, 25, 9, minute, tzinfo=UTC), latitude=50, longitude=longitude,
            )
        self.login(self.sender)
        preview = self.preview()
        key = next(
            section["key"] for _, _, rows in preview["day_groups"] for section in rows if section["kind"] == "diary"
        )
        response = self.client.post(self.url("confirm"), {
            "preview": preview["token"], "recipient": self.owner.user_id,
            "day": ["2025-10-25"], "section": [key],
        })
        self.assertRedirects(response, self.url("sharing"), fetch_redirect_response=False)
        share = VacationLocationShare.objects.get()
        self.login(self.owner)
        self.assertEqual(self.client.get(self.url("received", share)).context["geometry"], [
            [[50, 8.101], [50, 8.102]],
        ])
