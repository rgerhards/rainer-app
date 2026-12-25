import json
from datetime import date, datetime, timedelta
from decimal import Decimal
from io import BytesIO, StringIO
from tempfile import NamedTemporaryFile
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.management import CommandError, call_command
from django.test import SimpleTestCase, TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import Account
from water import temperatures
from water.forms import ReadingForm
from water.models import DailyTemperature, Reading
from water.sqldump import DumpError, read_table
from water.stats import daily_use

CREATE = """-- MariaDB dump
/*!40101 SET NAMES utf8mb4 */;
DROP TABLE IF EXISTS `wasser`;
CREATE TABLE `wasser` (
  `datum` datetime NOT NULL DEFAULT current_timestamp(),
  `reading` double NOT NULL,
  `pool` tinyint(4) NOT NULL DEFAULT 0,
  `zisterne` tinyint(4) NOT NULL DEFAULT 0,
  `giessen` int(11) NOT NULL DEFAULT 0,
  `bemerkung` varchar(128) DEFAULT NULL,
  PRIMARY KEY (`datum`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
LOCK TABLES `wasser` WRITE;
"""
DUMP = CREATE + r"""INSERT INTO `wasser` VALUES
('2024-01-01 08:00:00',100.5,0,0,0,NULL),
('2024-01-02 08:00:00',100.75,1,0,0,'Pool; \'neu\' (voll), ä'),
('2024-07-03 08:00:00',0.753,0,1,1,'');
UNLOCK TABLES;
"""


def moment(text):
    return timezone.make_aware(datetime.fromisoformat(text))


class DailyUseTests(SimpleTestCase):
    def use(self, *rows):
        result = daily_use([(moment(at), Decimal(value)) for at, value in rows])
        return {day.isoformat(): (float(use.litres), use.averaged) for day, use in result.items()}

    def test_difference_counts_on_the_reading_day(self):
        self.assertEqual(
            self.use(("2024-03-30 22:00", "1"), ("2024-03-31 07:00", "1.2"), ("2024-04-01 00:10", "1.25")),
            {"2024-03-31": (200, False), "2024-04-01": (50, False)},
        )

    def test_gap_is_spread_and_keeps_the_total(self):
        self.assertEqual(
            self.use(("2024-01-01 08:00", "1"), ("2024-01-04 08:00", "1.6")),
            {"2024-01-02": (200, True), "2024-01-03": (200, True), "2024-01-04": (200, True)},
        )

    def test_several_readings_on_one_day_add_up(self):
        self.assertEqual(
            self.use(("2024-01-01 08:00", "1"), ("2024-01-02 08:00", "1.1"), ("2024-01-02 20:00", "1.3")),
            {"2024-01-02": (300, False)},
        )

    def test_falling_meter_leaves_the_days_unknown(self):
        self.assertEqual(
            self.use(("2024-01-01 08:00", "868"), ("2024-01-02 08:00", "0.7"), ("2024-01-03 08:00", "0.8")),
            {"2024-01-03": (100, False)},
        )


class DumpTests(SimpleTestCase):
    def test_reads_quotes_nulls_and_separators(self):
        columns, rows = read_table(DUMP, "wasser")
        self.assertEqual(columns, ["datum", "reading", "pool", "zisterne", "giessen", "bemerkung"])
        self.assertEqual(len(rows), 3)
        self.assertIsNone(rows[0]["bemerkung"])
        self.assertEqual(rows[1]["bemerkung"], "Pool; 'neu' (voll), ä")

    def test_reads_named_columns_and_database_prefix(self):
        _, rows = read_table("INSERT INTO `db`.`t` (`b`, `a`) VALUES (-1.5,'x'),(2,'it''s');", "t")
        self.assertEqual(rows, [{"b": "-1.5", "a": "x"}, {"b": "2", "a": "it's"}])

    def test_rejects_truncated_missing_and_uneven_data(self):
        for text in (DUMP[:DUMP.index("UNLOCK") - 8], CREATE.replace("wasser", "andere"),
                     CREATE + "INSERT INTO `wasser` VALUES ('2024-01-01',1);"):
            with self.subTest(text=text[-30:]), self.assertRaises(DumpError):
                read_table(text, "wasser")


class WaterCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        create = get_user_model().objects.create_user
        cls.owner = Account.objects.create(user=create(username="person"))
        cls.other = Account.objects.create(user=create(username="other"))

    def setUp(self):
        self.client.force_login(self.owner.user)
        session = self.client.session
        session["account_epoch"] = self.owner.epoch
        session.save()

    def add(self, at, value, account=None, **values):
        return Reading.objects.create(owner=(account or self.owner).user, measured_at=moment(at), value=value, **values)


class ImportTests(WaterCase):
    def run_import(self, text, *options, command="import_water", user=("person",)):
        output = StringIO()
        with NamedTemporaryFile() as file:
            file.write(text.encode())
            file.flush()
            call_command(command, *user, file.name, *options, stdout=output)
        return output.getvalue()

    def test_preview_apply_and_repeat(self):
        preview = self.run_import(DUMP)
        self.assertIn("3 Zeilen gelesen, 2024-01-01 bis 2024-07-03", preview)
        self.assertIn("Rückgänge des Zählerstands: 2024-07-03", preview)
        self.assertFalse(Reading.objects.exists())
        self.run_import(DUMP, "--apply")
        rows = list(Reading.objects.filter(owner=self.owner.user).order_by("measured_at"))
        self.assertEqual([row.value for row in rows], [Decimal("100.5"), Decimal("100.75"), Decimal("0.753")])
        self.assertEqual([(row.pool, row.cistern, row.watering) for row in rows],
                         [(False, False, False), (True, False, False), (False, True, True)])
        self.assertEqual(rows[1].note, "Pool; 'neu' (voll), ä")
        self.assertEqual(rows[2].measured_at, moment("2024-07-03 08:00"))
        self.assertIn("Neu: 0, unverändert: 3, abweichend: 0", self.run_import(DUMP, "--apply"))
        self.assertEqual(Reading.objects.count(), 3)

    def test_conflicts_need_overwrite(self):
        self.add("2024-01-01 08:00", "99")
        kept = self.add("2025-01-01 08:00", "5")
        with self.assertRaisesMessage(CommandError, "weichen ab"):
            self.run_import(DUMP, "--apply")
        self.assertEqual(Reading.objects.count(), 2)
        self.run_import(DUMP, "--apply", "--overwrite")
        self.assertEqual(Reading.objects.get(measured_at=moment("2024-01-01 08:00")).value, Decimal("100.5"))
        self.assertTrue(Reading.objects.filter(pk=kept.pk, value=5).exists())

    def test_unexpected_values_stop_the_import(self):
        for old, new in (("100.5,0", "100.5,2"), ("100.5,", "100.50004,"), ("100.5,", "-1,"), ("2024-01-01 08", "2024-01-02 08")):
            with self.subTest(new=new), self.assertRaises(CommandError):
                self.run_import(DUMP.replace(old, new), "--apply")
        self.assertFalse(Reading.objects.exists())

    def test_clock_change_hours_import_repeatedly(self):
        for day in ("2024-03-31", "2024-10-27"):
            text = CREATE + f"INSERT INTO `wasser` VALUES ('{day} 02:30:00',1,0,0,0,NULL);"
            self.run_import(text, "--apply")
            self.assertIn("unverändert: 1", self.run_import(text, "--apply"))
        text = CREATE + ("INSERT INTO `wasser` VALUES ('2025-03-30 02:30:00',1,0,0,0,NULL),"
                         "('2025-03-30 03:30:00',1,0,0,0,NULL);")
        with self.assertRaisesMessage(CommandError, "mehrfach"):
            self.run_import(text, "--apply")

    def test_temperature_dump_updates_days(self):
        DailyTemperature.objects.create(date=date(2024, 1, 1), mean=9)
        text = "INSERT INTO `std_daily` (`datum`,`temp_hi`,`temp_avg`) VALUES ('2024-01-01',5,1.256),('2024-01-02',5,-3);"
        self.run_import(text, "--apply", command="import_daily_temperatures", user=())
        self.assertEqual(list(DailyTemperature.objects.values_list("mean", flat=True)), [Decimal("1.26"), Decimal("-3")])


class TemperatureTests(WaterCase):
    def test_utc_day_starts_belong_to_the_local_day(self):
        points = [{"t": "2024-01-01T23:00:00Z", "v": 1.234, "min": 0, "max": 2},
                  {"t": "2024-06-30T22:00:00+00:00", "v": 20}, {"t": 1704236400, "v": 3},
                  {"t": "2024-01-05T23:00:00Z", "v": None}]
        self.assertEqual(temperatures.parse(json.dumps({"points": points})), {
            date(2024, 1, 2): Decimal("1.23"), date(2024, 7, 1): Decimal("20"), date(2024, 1, 3): Decimal("3"),
        })

    def test_unexpected_answers_are_reported(self):
        for content in (b"<html>", b"[]", b'{"points": [{"t": "x", "v": 1}]}', b'{"points": [{"t": null, "v": 1}]}'):
            with self.subTest(content=content), self.assertRaises(temperatures.TemperatureError):
                temperatures.parse(content)

    def test_implausible_values_do_not_block_other_days(self):
        content = b'{"points": [{"t": 1704236400, "v": 999}, {"t": 1704322800, "v": NaN}, {"t": 1704409200, "v": 1}]}'
        self.assertEqual(temperatures.parse(content), {date(2024, 1, 5): Decimal("1")})

    def test_sync_loads_completed_days_in_chunks(self):
        today = timezone.localdate()
        self.add((today - timedelta(days=1400)).isoformat(), 1)
        spans = []

        def answer(request, timeout):
            query = dict(part.split("=") for part in request.full_url.split("?")[1].split("&"))
            start, end = date.fromisoformat(query["from"]), date.fromisoformat(query["to"])
            spans.append((end - start).days)
            days = [start + timedelta(days=offset) for offset in range((end - start).days + 1)]
            return BytesIO(json.dumps({"points": [
                {"t": f"{moment(day.isoformat()).isoformat()}", "v": 5} for day in days
            ]}).encode())

        with patch.object(temperatures, "urlopen", side_effect=answer):
            call_command("sync_daily_temperatures", stdout=StringIO())
            self.assertEqual(spans, [999, 399])
            self.assertEqual(DailyTemperature.objects.count(), 1400)
            self.assertFalse(DailyTemperature.objects.filter(date=today).exists())
            call_command("sync_daily_temperatures", stdout=StringIO())
            self.assertEqual(spans[2:], [7])
            self.add((today - timedelta(days=1500)).isoformat(), 0)
            call_command("sync_daily_temperatures", stdout=StringIO())
        self.assertEqual(DailyTemperature.objects.count(), 1500)


class ViewTests(WaterCase):
    def test_empty_overview(self):
        self.assertContains(self.client.get(reverse("water:overview")), "Noch keine Ablesungen")

    def test_default_period_ends_at_the_last_reading(self):
        self.add("2023-01-01 08:00", 1)
        self.add("2024-06-30 08:00", 200)
        response = self.client.get(reverse("water:overview"))
        self.assertEqual((response.context["start"], response.context["end"]), (date(2024, 1, 3), date(2024, 6, 30)))
        self.assertEqual(len(response.context["chart"]["days"]), 180)
        self.assertContains(response, 'aria-current="page">180 Tage</a>')

    def test_selected_period_and_chart_values(self):
        self.add("2024-01-01 08:00", 1)
        self.add("2024-01-02 06:00", "1.25", pool=True)
        self.add("2024-01-03 08:00", "1.35")
        self.add("2024-01-02 09:00", 900, account=self.other)
        DailyTemperature.objects.create(date=date(2024, 1, 2), mean="-2.5")
        response = self.client.get(reverse("water:overview"), {"von": "2024-01-02", "bis": "2030-01-01"})
        self.assertEqual(response.context["chart"], {
            "start": "2024-01-02", "end": "2024-01-03",
            "days": [
                {"date": "2024-01-02", "litres": 250.0, "averaged": False, "temperature": -2.5},
                {"date": "2024-01-03", "litres": 100.0, "averaged": False, "temperature": None},
            ],
            "readings": [{"date": "2024-01-02", "fraction": 0.25, "value": 1.25},
                         {"date": "2024-01-03", "fraction": 0.3333, "value": 1.35}],
        })
        self.assertEqual(response.context["average"], 175)
        self.assertNotContains(response, "900")

    def test_invalid_period_keeps_the_default(self):
        self.add("2024-01-01 08:00", 1)
        response = self.client.get(reverse("water:overview"), {"von": "2024-02-01", "bis": "2024-01-01"})
        self.assertContains(response, "Der Beginn liegt nach dem Ende.")

    def post(self, url, **values):
        return self.client.post(url, {"measured_at": "2024-01-02T08:00", "value": "10,5", **values})

    def test_create_accepts_comma_and_checks_neighbours(self):
        self.add("2024-01-01 08:00", 10)
        self.add("2024-01-03 08:00", 11)
        url = reverse("water:create")
        for value, text in (("9,9", "niedriger als die vorige"), ("11,2", "höher als die folgende")):
            with self.subTest(value=value):
                self.assertContains(self.post(url, value=value), text)
        self.assertRedirects(self.post(url, watering="on", note="Garten"), reverse("water:overview"))
        reading = Reading.objects.get(measured_at=moment("2024-01-02 08:00"))
        self.assertEqual((reading.value, reading.watering, reading.pool, reading.note), (Decimal("10.5"), True, False, "Garten"))
        self.assertContains(self.post(url), "bereits eine Ablesung")
        self.assertRedirects(self.post(url, measured_at="2024-01-04T08:00", value="0,2", meter_changed="on"),
                             reverse("water:overview"))

    def test_implausible_dates_are_rejected(self):
        for at in ("0026-12-01T08:00", "2099-01-01T08:00"):
            with self.subTest(at=at):
                self.assertContains(self.post(reverse("water:create"), measured_at=at), "Bitte das Datum prüfen.")
        self.assertFalse(Reading.objects.exists())

    def test_edit_keeps_seconds_and_delete_needs_post(self):
        reading = self.add("2024-01-01 08:00:17", "10.123")
        reading.refresh_from_db()
        form = ReadingForm(instance=reading)
        self.assertIn('value="2024-01-01T08:00:17"', str(form["measured_at"]))
        self.assertIn('value="10,123"', str(form["value"]))
        url = reverse("water:delete", args=[reading.pk])
        self.assertContains(self.client.get(url), "endgültig löschen")
        self.assertRedirects(self.client.post(url), reverse("water:overview"))
        self.assertFalse(Reading.objects.exists())

    def test_other_accounts_are_private(self):
        reading = self.add("2024-01-01 08:00", 10, account=self.other)
        for name in ("edit", "delete"):
            url = reverse(f"water:{name}", args=[reading.pk])
            self.assertEqual(self.client.get(url).status_code, 404)
            self.assertEqual(self.client.post(url).status_code, 404)
        self.assertContains(self.client.get(reverse("water:overview")), "Noch keine Ablesungen")

    def test_home_offers_module_and_action(self):
        self.client.post(reverse("dashboard_settings"), {"modules": ["water"], "options": ["water.create", "water.latest"]})
        self.add("2024-01-01 08:00", "868.175")
        response = self.client.get(reverse("home"))
        self.assertContains(response, reverse("water:create"))
        self.assertContains(response, "868,175 m³")
