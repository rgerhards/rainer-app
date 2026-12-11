import os
from datetime import date, timedelta
from unittest.mock import patch

from cryptography.fernet import Fernet
from django.contrib.auth import get_user_model
from django.test import TestCase

from .archive_api import STREAMS, ArchivePoint, archive_key
from .archive_charts import archive_chart
from .google import data_cipher, decrypt
from .models import ArchiveMeasurement, ArchiveStream, GoogleHealthConnection


class ArchiveChartTests(TestCase):
    day = date(2026, 10, 25)
    index_secret = "synthetic-index"

    def setUp(self):
        environment = patch.dict(os.environ, {"GOOGLE_HEALTH_FERNET_KEYS": Fernet.generate_key().decode()})
        environment.start()
        self.addCleanup(environment.stop)
        self.cipher = data_cipher()
        self.connection = self.make_connection("chart-owner")

    def make_connection(self, username):
        return GoogleHealthConnection.objects.create(
            owner=get_user_model().objects.create_user(username),
            archive_authorized=True,
            encrypted_google_user_id=self.cipher.encrypt(b"123"),
            encrypted_refresh_token=self.cipher.encrypt(b"token"),
            encrypted_archive_key=self.cipher.encrypt(self.index_secret.encode()),
        )

    def add_point(self, stream, day, key, metrics, timestamp=None):
        payload = {"time": timestamp, "metrics": metrics, "source": {}}
        ArchiveMeasurement.objects.create(
            stream=stream,
            source_key=key,
            day_key=archive_key(self.index_secret, "day", day.isoformat()),
            encrypted_payload=ArchivePoint(key, day, payload).encrypt(self.cipher),
        )

    def test_rollup_has_zero_missing_days_and_one_value_per_day_and_owner(self):
        stream = ArchiveStream.objects.create(connection=self.connection, kind="steps-day")
        other = self.make_connection("other-chart-owner")
        other_stream = ArchiveStream.objects.create(connection=other, kind=stream.kind)
        self.add_point(other_stream, self.day, "other", {"countSum": 9000})
        self.add_point(stream, self.day, "older-rollup", {"countSum": 7})
        self.add_point(stream, self.day, "newer-rollup", {"countSum": 0})
        self.add_point(stream, self.day - timedelta(days=2), "earlier", {"countSum": 17})
        self.add_point(stream, self.day - timedelta(days=7), "too-old", {"countSum": 42})

        plot = archive_chart(self.connection, STREAMS[stream.kind], self.day, 7)
        self.assertEqual(plot["series"][0]["values"], [None, None, None, None, 17, None, 0])
        self.assertEqual(plot["series"][0]["average"], [None] * 7)
        self.assertFalse(plot["limited"])
        self.assertFalse(plot["sampled"])

    def test_seven_complete_days_average_and_distance_units(self):
        stream = ArchiveStream.objects.create(connection=self.connection, kind="distance")
        for offset in range(7):
            self.add_point(stream, self.day - timedelta(days=offset), str(offset), {
                "millimetersSum": offset * 1_000_000,
            })

        series = archive_chart(self.connection, STREAMS[stream.kind], self.day, 7)["series"][0]
        self.assertEqual(series["unit"], "km")
        self.assertEqual(series["values"], list(reversed(range(7))))
        self.assertEqual(series["average"], [None] * 6 + [3])

    def test_hourly_buckets_remain_utc_through_dst_and_do_not_fill_gaps(self):
        stream = ArchiveStream.objects.create(connection=self.connection, kind="steps-hour")
        for hour in (0, 2):
            self.add_point(stream, self.day, str(hour), {"countSum": 500}, [
                f"2026-10-25T{hour:02d}:00:00Z", f"2026-10-25T{hour + 1:02d}:00:00Z",
            ])

        plot = archive_chart(self.connection, STREAMS[stream.kind], self.day, 7)
        self.assertEqual(plot["interval"], "hour")
        self.assertEqual(len(plot["labels"]), 7 * 24)
        self.assertEqual(plot["labels"][-24], "2026-10-25T00:00:00+00:00")
        self.assertEqual(plot["series"][0]["values"][-24:-21], [500, None, 500])

    def test_exercise_sums_nonoverlapping_sessions_and_does_not_double_count_overlap(self):
        stream = ArchiveStream.objects.create(connection=self.connection, kind="exercise")
        for key, start, end, millimeters in (
            ("main", "08:00", "09:00", 6_000_000),
            ("overlap", "08:04", "08:59", 5_000_000),
            ("separate", "11:00", "11:20", 2_000_000),
        ):
            self.add_point(stream, self.day, key, {"distanceMillimeters": millimeters}, {
                "startTime": f"{self.day}T{start}:00Z", "endTime": f"{self.day}T{end}:00Z",
            })

        duration, distance = archive_chart(self.connection, STREAMS[stream.kind], self.day, 7)["series"]
        self.assertEqual(duration["values"][-1], 80)
        self.assertEqual(distance["values"][-1], 8)

    @patch("health.archive_charts.SAMPLES_PER_DAY", 4)
    def test_dense_sample_is_bounded_stable_and_flagged(self):
        stream = ArchiveStream.objects.create(connection=self.connection, kind="heart-rate")
        for index in range(1, 9):
            self.add_point(stream, self.day, str(index), {"beatsPerMinute": 60 + index}, {
                "physicalTime": f"{self.day}T10:0{index}:00Z",
            })

        with patch("health.archive_charts.decrypt", wraps=decrypt) as decrypt_payload:
            plot = archive_chart(self.connection, STREAMS[stream.kind], self.day, 7)
        self.assertEqual(decrypt_payload.call_count, 5)
        self.assertTrue(plot["sampled"])
        self.assertFalse(plot["limited"])
        self.assertEqual(plot["series"][0]["values"][-1], 65)

    def test_exact_timestamp_duplicate_sources_do_not_gain_weight_in_sample_average(self):
        stream = ArchiveStream.objects.create(connection=self.connection, kind="heart-rate")
        for key, minute, value in (("primary", 0, 60), ("duplicate", 0, 60), ("later", 3, 80)):
            self.add_point(stream, self.day, key, {"beatsPerMinute": value}, {
                "physicalTime": f"{self.day}T10:0{minute}:00Z",
            })

        plot = archive_chart(self.connection, STREAMS[stream.kind], self.day, 7)
        self.assertFalse(plot["sampled"])
        self.assertEqual(plot["series"][0]["values"][-1], 70)

    @patch("health.archive_charts.MAX_RECORDS_PER_DAY", 1)
    def test_oversized_additive_bucket_is_omitted_instead_of_showing_partial_sum(self):
        stream = ArchiveStream.objects.create(connection=self.connection, kind="sleep")
        for key, day in (("one", self.day), ("two", self.day), ("prior", self.day - timedelta(days=1))):
            self.add_point(stream, day, key, {"minutesAsleep": 300}, {
                "startTime": f"{day}T01:00:00Z", "endTime": f"{day}T06:00:00Z",
            })

        with self.assertNumQueries(2), patch("health.archive_charts.decrypt", wraps=decrypt) as decrypt_payload:
            plot = archive_chart(self.connection, STREAMS[stream.kind], self.day, 7)
        self.assertTrue(plot["limited"])
        self.assertEqual(plot["series"][0]["values"][-2:], [300, None])
        self.assertEqual(decrypt_payload.call_count, 2)

    def test_long_sparse_chart_batches_archive_reads(self):
        stream = ArchiveStream.objects.create(connection=self.connection, kind="steps-day")
        self.add_point(stream, self.day - timedelta(days=89), "earliest", {"countSum": 19})
        self.add_point(stream, self.day, "latest", {"countSum": 27})

        with self.assertNumQueries(8):
            plot = archive_chart(self.connection, STREAMS[stream.kind], self.day, 90)

        self.assertEqual(plot["series"][0]["values"], [19, *([None] * 88), 27])
        self.assertFalse(plot["limited"])
