import json
from datetime import datetime
from decimal import Decimal
from io import StringIO
from tempfile import NamedTemporaryFile
from unittest.mock import patch

import requests
from django.contrib.auth import get_user_model
from django.core.management import CommandError, call_command
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TestCase, TransactionTestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from core.tests.profiles import full_account
from rain.models import Measurement, SyncState

CONFIG = dict(RAIN_SYNC_ENABLED=True, RAIN_SYNC_USER="regen", RAIN_SYNC_URL="https://annahme.invalid/v1/regen",
              RAIN_SYNC_TOKEN="geheim", RAIN_SYNC_CERT="/c.pem", RAIN_SYNC_KEY="/k.pem")


def moment(text):
    return timezone.make_aware(datetime.fromisoformat(text))


class Server:
    """Verhält sich wie die Annahmestelle: speichert nur höhere Versionen."""

    def __init__(self):
        self.rows, self.requests, self.replies, self.during = {}, [], [], None

    def post(self, url, *, data, cert, headers, timeout, allow_redirects):
        rows = json.loads(data)["messungen"]
        self.requests.append(rows)
        self.last = (url, cert, headers, allow_redirects)
        if self.during:
            self.during()
        reply = self.replies.pop(0) if self.replies else None
        if isinstance(reply, Exception):
            raise reply
        response = requests.Response()
        status, body = reply or (200, None)
        if body is None and status == 200:
            for row in rows:
                if row["version"] > self.rows.get(row["kennung"], {"version": 0})["version"]:
                    self.rows[row["kennung"]] = row
            body = {"gespeichert": {row["kennung"]: self.rows[row["kennung"]]["version"] for row in rows}}
        response.status_code = status
        response._content = json.dumps(body).encode() if not isinstance(body, bytes) else body
        return response


@override_settings(**CONFIG)
class SyncTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        create = get_user_model().objects.create_user
        cls.owner = full_account(user=create(username="regen"))
        cls.other = full_account(user=create(username="anderer-regen"))

    def setUp(self):
        self.client.force_login(self.owner.user)
        session = self.client.session
        session["account_epoch"] = self.owner.epoch
        session.save()
        self.server = Server()
        patcher = patch("rain.sync.requests.post", self.server.post)
        patcher.start()
        self.addCleanup(patcher.stop)

    def measure(self, at="2026-12-30 08:00", amount="4.2", account=None, **values):
        return Measurement.objects.create(owner=(account or self.owner).user, measured_at=moment(at),
                                          amount=Decimal(amount), **values)

    def legacy(self, at="2026-12-20 08:00", **values):
        return self.measure(at, legacy_at=at.replace(" ", "T") + ":00", **values)

    def run_sync(self, **options):
        out = StringIO()
        call_command("sync_rain", stdout=out, **options)
        return out.getvalue()

    def edit(self, row, **values):
        data = {"measured_at": timezone.localtime(row.measured_at).strftime("%Y-%m-%dT%H:%M:%S"),
                "amount": str(row.amount), "note": row.note, **values}
        self.assertRedirects(self.client.post(reverse("rain:edit", args=[row.pk]), data), reverse("rain:overview"))
        row.refresh_from_db()

    def delete(self, row):
        self.client.post(reverse("rain:delete", args=[row.pk]))

    def test_disabled_sends_nothing(self):
        self.measure()
        with override_settings(RAIN_SYNC_ENABLED=False):
            self.assertIn("ausgeschaltet", self.run_sync())
            self.assertNotContains(self.client.get(reverse("rain:overview")), "Wetterseite")
        self.assertEqual(self.server.requests, [])

    def test_incomplete_setup_or_http_sends_nothing(self):
        self.measure()
        for name, value in (("TOKEN", ""), ("CERT", ""), ("KEY", ""), ("URL", "http://annahme.invalid/"), ("USER", "x")):
            with self.subTest(name=name), override_settings(**{f"RAIN_SYNC_{name}": value}):
                self.assertRaises(CommandError, self.run_sync)
        self.assertEqual(self.server.requests, [])

    def test_sends_once_and_only_the_configured_account(self):
        row = self.measure(snow_depth=Decimal("3.5"), snow_cover=True, note="Graupel")
        self.measure(account=self.other)
        self.run_sync()
        self.run_sync()
        self.assertEqual(self.server.requests, [[{
            "kennung": str(row.uid), "version": 1, "zeit": "2026-12-30T08:00:00+01:00", "menge_mm": "4.20",
            "schnee_cm": "3.5", "liegt_schnee": True, "bemerkung": "Graupel", "geloescht": False, "ersetzt_zeit": None,
        }]])
        url, cert, headers, redirects = self.server.last
        self.assertEqual((url, cert, headers["Authorization"], redirects),
                         (CONFIG["RAIN_SYNC_URL"], ("/c.pem", "/k.pem"), "Bearer geheim", False))

    def test_edit_raises_the_version_only_for_changes(self):
        row = self.measure()
        self.run_sync()
        self.edit(row)
        self.assertEqual(row.version, 1)
        self.edit(row, amount="5,1")
        self.run_sync()
        self.assertEqual([r[0]["menge_mm"] for r in self.server.requests], ["4.20", "5.10"])
        self.assertGreater(self.server.requests[1][0]["version"], 1)

    def test_delete_is_remembered_until_confirmed(self):
        row = self.measure(note="privat")
        self.run_sync()
        self.delete(row)
        self.assertContains(self.client.get(reverse("rain:overview")), "Noch keine Messungen")
        self.assertEqual(self.client.get(reverse("rain:edit", args=[row.pk])).status_code, 404)
        self.measure()  # Der Zeitpunkt ist wieder frei.
        self.run_sync()
        sent = self.server.rows[str(row.uid)]
        self.assertEqual((sent["geloescht"], sent["bemerkung"]), (True, ""))
        self.assertFalse(Measurement.objects.filter(pk=row.pk).exists())

    def test_never_sent_measurement_is_deleted_at_once(self):
        self.delete(self.measure())
        self.assertFalse(Measurement.objects.exists())

    def test_lost_answer_keeps_the_deletion(self):
        row = self.measure()
        self.server.replies = [requests.ConnectionError()]
        self.assertRaisesMessage(CommandError, "Verbindung fehlgeschlagen", self.run_sync)
        self.delete(row)
        self.run_sync()
        self.assertTrue(self.server.rows[str(row.uid)]["geloescht"])

    def test_change_during_transfer_stays_pending(self):
        row = self.measure()
        self.server.during = lambda: Measurement.objects.filter(pk=row.pk, version=1).update(version=2, amount=9)
        self.run_sync()
        self.run_sync()
        self.assertEqual([r[0]["version"] for r in self.server.requests], [1, 2])

    def test_imported_rows_are_sent_only_after_a_change(self):
        kept, edited, deleted = self.legacy(), self.legacy("2026-12-21 08:00"), self.legacy("2026-12-22 08:00")
        self.run_sync()
        self.assertEqual(self.server.requests, [])
        self.edit(edited, amount="1")
        self.delete(deleted)
        self.run_sync()
        self.assertEqual({(r["ersetzt_zeit"], r["geloescht"]) for r in self.server.requests[0]},
                         {("2026-12-21T08:00:00", False), ("2026-12-22T08:00:00", True)})
        # Die Löschmarke schützt vor einem erneuten Import.
        self.assertTrue(Measurement.objects.filter(pk=deleted.pk, deleted=True).exists())
        self.assertNotIn(str(kept.uid), self.server.rows)

    def test_old_snow_is_sent_with_its_old_meaning(self):
        snow = self.legacy("2023-06-30 08:00", new_snow=Decimal("4"), snow_depth=Decimal("12.5"), snow_cover=True)
        new = self.legacy("2023-07-01 08:00", snow_depth=Decimal("6"), snow_cover=True)
        plain = self.legacy("2023-01-21 08:00")
        self.edit(snow, amount="2", new_snow="4", snow_depth="12,5", snow_cover="on")
        self.edit(new, amount="2", snow_depth="6", snow_cover="on")
        self.edit(plain, amount="2")
        self.run_sync()
        sent = {key: (row["schnee_cm"], row["liegt_schnee"]) for key, row in self.server.rows.items()}
        self.assertEqual(sent, {str(snow.uid): ("4.0", 12.5), str(new.uid): ("6.0", True), str(plain.uid): (None, None)})

    def test_invalid_row_does_not_stop_the_others(self):
        rows = [self.measure(f"2026-12-{day} 08:00") for day in (27, 28, 29)]
        self.server.replies = [(422, {"stellen": [{"feld": "messungen.1.zeit", "grund": "x"}]})]
        self.assertRaisesMessage(CommandError, "Abgelehnte Messungen: 1", self.run_sync)
        self.assertEqual(set(self.server.rows), {str(rows[0].uid), str(rows[2].uid)})
        count = len(self.server.requests)
        self.assertRaises(CommandError, self.run_sync)
        self.assertEqual(len(self.server.requests), count)  # nicht wiederholen
        self.edit(rows[1], amount="1")
        self.run_sync()
        self.assertIn(str(rows[1].uid), self.server.rows)

    def test_foreign_identifier_is_reported(self):
        rows = [self.measure(f"2026-12-{day} 08:00") for day in (28, 29)]
        self.server.replies = [(409, {"kennungen": [str(rows[0].uid)]})]
        self.assertRaises(CommandError, self.run_sync)
        self.assertEqual(set(self.server.rows), {str(rows[1].uid)})

    def test_refused_access_stops_until_retry(self):
        self.measure()
        for status in (401, 403):
            self.server.replies = [(status, {})]
            self.assertRaisesMessage(CommandError, f"HTTP {status}", self.run_sync, retry=True)
            count = len(self.server.requests)
            self.assertRaisesMessage(CommandError, f"HTTP {status}", self.run_sync)
            self.assertEqual(len(self.server.requests), count)
        self.assertContains(self.client.get(reverse("rain:overview")), "verweigert den Zugriff")
        self.run_sync(retry=True)
        self.assertEqual((SyncState.objects.get().blocked, SyncState.objects.get().error), (False, ""))

    def test_temporary_errors_are_repeated(self):
        row = self.measure()
        for reply in ((429, {}), (503, {}), (302, {}), (200, b"<html>"), (200, {"gespeichert": {}}), requests.Timeout()):
            with self.subTest(reply=reply):
                self.server.replies = [reply]
                self.assertRaises(CommandError, self.run_sync)
        self.run_sync()
        self.assertIn(str(row.uid), self.server.rows)

    def test_too_large_requests_are_split(self):
        for day in (26, 27, 28, 29):
            self.measure(f"2026-12-{day} 08:00")
        self.server.replies = [(413, {})]
        self.run_sync()
        self.assertEqual([len(r) for r in self.server.requests], [4, 2, 2])

    def test_newer_server_state_is_reported_and_can_be_replaced(self):
        row = self.measure()
        self.server.rows[str(row.uid)] = {"version": 7}
        self.assertRaises(CommandError, self.run_sync)
        self.assertContains(self.client.get(reverse("rain:overview")), "neueren Stand")
        self.edit(row, amount="1")
        self.run_sync()
        self.assertEqual(self.server.rows[str(row.uid)]["menge_mm"], "1.00")

    def test_restored_app_can_still_delete(self):
        row = self.measure()
        self.server.rows[str(row.uid)] = {"version": 7}
        self.assertRaises(CommandError, self.run_sync)
        self.delete(row)
        self.run_sync()
        self.assertTrue(self.server.rows[str(row.uid)]["geloescht"])
        self.assertFalse(Measurement.objects.exists())

    def test_background_service_sends_only_when_enabled(self):
        self.measure()
        for enabled, count in ((False, 0), (True, 1)):
            with override_settings(RAIN_SYNC_ENABLED=enabled), \
                 patch("core.management.commands.refresh_energy.refresh_gas_storage"), \
                 patch("core.management.commands.refresh_energy.refresh_electricity"), \
                 patch("core.management.commands.refresh_energy.close_old_connections"), \
                 patch("core.management.commands.refresh_energy.time.sleep", side_effect=KeyboardInterrupt), \
                 self.assertRaises(KeyboardInterrupt):
                call_command("refresh_energy", watch=True, stdout=StringIO(), stderr=StringIO())
            self.assertEqual(len(self.server.requests), count)


DUMP = """CREATE TABLE `regen_manuell` (
  `zeit_messung` datetime NOT NULL, `messwert` double NOT NULL, `bemerkung` varchar(200) DEFAULT NULL,
  `schnee_cm` double DEFAULT NULL, `liegt_schnee` double DEFAULT NULL, PRIMARY KEY (`zeit_messung`));
INSERT INTO `regen_manuell` VALUES
('2022-02-17 08:10:00',3.25,NULL,NULL,NULL),
('2023-01-20 08:00:00',0,'Pulver; \\'fein\\'',4,12.5),
('2024-01-05 08:00:00',1.5,'',6,1),
('2024-07-01 07:30:00',12,'',0,0);
"""


class ImportTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = full_account(user=get_user_model().objects.create_user(username="regen")).user

    def load(self, text=DUMP, **options):
        out = StringIO()
        with NamedTemporaryFile(suffix=".sql") as file:
            file.write(text.encode())
            file.flush()
            args = ["import_rain", "regen", file.name] + (["--apply"] if options.get("apply") else [])
            call_command(*args, stdout=out)
        return out.getvalue()

    def rows(self):
        return list(Measurement.objects.order_by("measured_at"))

    def test_preview_then_apply_translates_both_meanings(self):
        text = self.load()
        self.assertIn("4 Zeilen gelesen, 2022-02-17 bis 2024-07-01", text)
        self.assertIn("Mit Schnee: 2, davon nach alter Spaltenbedeutung: 1", text)
        self.assertEqual(self.rows(), [])
        self.load(apply=True)
        self.assertEqual(
            [(r.legacy_at, r.amount, r.snow_depth, r.snow_cover, r.new_snow, r.note) for r in self.rows()],
            [("2022-02-17T08:10:00", Decimal("3.25"), None, False, None, ""),
             ("2023-01-20T08:00:00", 0, Decimal("12.5"), True, 4, "Pulver; 'fein'"),
             ("2024-01-05T08:00:00", Decimal("1.5"), 6, True, None, ""),
             ("2024-07-01T07:30:00", 12, 0, False, None, "")])
        self.assertEqual(self.rows()[0].measured_at, moment("2022-02-17 08:10"))

    def test_repeat_follows_the_dump_but_keeps_app_changes(self):
        self.load(apply=True)
        first, second, third, _ = self.rows()
        first.amount = 9
        first.next_version()
        first.save()
        second.remove()
        text = self.load(DUMP.replace("1.5,''", "1.75,''").replace("3.25", "3.5"), apply=True)
        self.assertIn("Neu: 0, im Dump geändert: 1, in der App geändert und deshalb behalten: 2", text)
        first.refresh_from_db(), second.refresh_from_db(), third.refresh_from_db()
        self.assertEqual((first.amount, second.deleted, third.amount, third.version), (9, True, Decimal("1.75"), 1))

    def test_snow_depth_keeps_hundredths_on_both_sides_of_the_switch(self):
        precise_dump = DUMP.replace("4,12.5)", "4,0.01)").replace("6,1)", "0.05,1)")
        self.load(precise_dump, apply=True)
        _, before, after, _ = self.rows()
        self.assertEqual((before.snow_depth, before.new_snow, before.snow_cover), (Decimal("0.01"), 4, True))
        self.assertEqual((after.snow_depth, after.new_snow, after.snow_cover), (Decimal("0.05"), None, True))

    def test_changed_time_is_flagged(self):
        self.load(apply=True)
        self.assertIn("doppelt angelegt: 2024-07-01", self.load(DUMP.replace("07:30:00", "07:00:00")))

    def test_rows_missing_in_a_later_dump_are_reported_and_kept(self):
        self.load(apply=True)
        text = self.load(DUMP.replace(",\n('2024-07-01 07:30:00',12,'',0,0)", ""), apply=True)
        self.assertIn("nicht mehr im Dump: 1", text)
        self.assertEqual(len(self.rows()), 4)

    def test_unclear_rows_stop_the_import_with_all_numbers(self):
        with self.assertRaisesMessage(CommandError, "2 Zeilen sind nicht lesbar, außerhalb der Grenzen oder doppelt: 1, 3."):
            self.load(DUMP.replace("3.25", "NULL").replace("6,1)", "6,5)"), apply=True)
        self.assertEqual(self.rows(), [])

    def test_own_measurements_are_not_replaced(self):
        Measurement.objects.create(owner=self.owner, measured_at=moment("2024-07-01 09:00"), amount=1)
        self.assertIn("auch in der App erfasst: 2024-07-01", self.load())
        Measurement.objects.create(owner=self.owner, measured_at=moment("2024-01-05 08:00"), amount=1)
        with self.assertRaisesMessage(CommandError, "2024-01-05 08:00"):
            self.load(apply=True)
        self.assertEqual(len(self.rows()), 2)


class MigrationTests(TransactionTestCase):
    def test_existing_measurements_get_their_own_identifier(self):
        latest = MigrationExecutor(connection).loader.graph.leaf_nodes()
        self.addCleanup(lambda: MigrationExecutor(connection).migrate(latest))
        executor = MigrationExecutor(connection)
        executor.migrate([("rain", "0001_initial")])
        old = executor.loader.project_state([("rain", "0001_initial")]).apps.get_model("rain", "Measurement")
        user = get_user_model().objects.create_user(username="alt")
        for day in (1, 2):
            old.objects.create(owner_id=user.pk, measured_at=moment(f"2026-12-0{day} 08:00"), amount=1)
        executor = MigrationExecutor(connection)
        executor.migrate([("rain", "0002_snow_and_sync")])
        self.assertEqual(len(set(Measurement.objects.values_list("uid", flat=True))), 2)
        self.assertEqual(set(Measurement.objects.values_list("version", "deleted")), {(1, False)})
        # Die vorige Version der App kann weiter erfassen.
        old.objects.create(owner_id=user.pk, measured_at=moment("2026-12-03 08:00"), amount=1)
        self.assertEqual(len(set(Measurement.objects.values_list("uid", flat=True))), 3)
