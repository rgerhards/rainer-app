from datetime import date, datetime, timezone
from io import StringIO
from unittest import skipUnless
from unittest.mock import patch
from uuid import uuid4

from django.apps import apps
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase, override_settings

from core.tests.profiles import full_account


MODULE = "timeline.management.commands.prepare_diary_routers"


@skipUnless(apps.is_installed("lunch"), "Location diary disabled")
@override_settings(OSRM_URL="http://routing:5000", VALHALLA_URL="http://valhalla:8002")
class PrepareDiaryRoutersTests(TestCase):
    @override_settings(DIARY_ROUTER_USER="")
    @patch(MODULE + ".compare_day")
    def test_trial_off(self, compare):
        call_command("prepare_diary_routers")
        compare.assert_not_called()

    @override_settings(DIARY_ROUTER_USER="trial", TIME_ZONE="Europe/Berlin")
    @patch(MODULE + ".lower_priority")
    @patch(MODULE + ".timezone.localdate", return_value=date(2027, 1, 1))
    @patch(MODULE + ".compare_day")
    def test_only_selected_account_and_ten_local_days(self, compare, today, priority):
        user = get_user_model().objects.create_user("trial")
        account = full_account(user=user)
        other = full_account(user=get_user_model().objects.create_user("other"))
        for owner, stamp in [
            (account, "2026-12-22T22:59"), (account, "2026-12-22T23:00"),
            (account, "2027-01-01T10:00"), (account, "2027-01-01T11:00"),
            (other, "2026-12-26T14:00"), (account, "2027-01-01T23:00"),
        ]:
            apps.get_model("lunch", "LocationDiaryPoint").objects.create(
                account=owner, point_id=uuid4(), session_id=uuid4(), missed=False,
                recorded_at=datetime.fromisoformat(stamp).replace(tzinfo=timezone.utc),
                latitude=49, longitude=9, accuracy=8,
            )
        compare.side_effect = [
            {
                "providers": {"osrm": {"pending": False}, "valhalla": {"pending": False}},
                "walks_pending": pending,
            }
            for pending in (True, False)
        ]
        out = StringIO()
        call_command("prepare_diary_routers", stdout=out)
        priority.assert_called_once()
        self.assertEqual([call.args for call in compare.call_args_list],
                         [(user, date(2027, 1, 1)), (user, date(2026, 12, 23))])
        self.assertIn("days=2 ready=1 pending=1 deferred=0", out.getvalue())
