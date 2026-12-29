from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest import TestCase

from .drive_context import short_drives
from .modes import _classify


START = datetime(2026, 12, 29, 14, 2, 34, tzinfo=timezone.utc)


def at(seconds):
    return START + timedelta(seconds=seconds)


def fix(seconds, latitude, point_id):
    return SimpleNamespace(
        recorded_at=at(seconds), latitude=latitude, longitude=9, accuracy=5,
        account_id=1, session_id=1, point_id=point_id, missed=False, after_exclusion=False,
    )


class DriveContinuityTests(TestCase):
    def test_departure_fix_before_wifi_end_and_walk_before_vehicle_exit(self):
        previous = fix(12, 49.0002, "previous")
        departure = fix(21, 49.0005, "departure")
        via = fix(177, 49.0147, "via")
        arrival = fix(265, 49.0245, "arrival")
        walk = fix(297, 49.02455, "walk")
        stay = SimpleNamespace(
            started_at=START - timedelta(hours=10), ended_at=at(21.482),
            poi_lat=49, poi_lon=9, poi_radius=80,
        )
        events = [
            (at(0), "vehicle_enter"), (at(2), "bt_connected"),
            (at(256), "bt_disconnected"), (at(295), "walk_enter"),
            (at(295.001), "vehicle_exit"),
        ]
        points = [departure, via, arrival, walk]
        self.assertEqual(
            list(short_drives(points, events, {(1, "departure"): stay}, _classify, previous)),
            [(0, 3, points, previous)],
        )

    def test_bluetooth_disconnect_can_bound_ride_without_vehicle_exit(self):
        points = [fix(-20, 49, "start"), fix(100, 49.013, "via"), fix(195, 49.023, "end")]
        events = [(at(0), "bt_connected"), (at(190), "bt_disconnected")]
        self.assertEqual(list(short_drives(points, events, {}, _classify)), [(0, 2, points, None)])

    def test_independent_walk_interrupts_vehicle_context(self):
        points = [fix(10, 49, "start"), fix(150, 49.02, "via"), fix(245, 49.031, "end")]
        events = [(at(0), "vehicle_enter"), (at(130), "walk_enter"), (at(240), "vehicle_exit")]
        self.assertEqual(list(short_drives(points, events, {}, _classify)), [])

    def test_old_fix_does_not_replace_missing_departure(self):
        previous = fix(-600, 49, "previous")
        points = [fix(110, 49.0005, "departure"), fix(180, 49.0147, "via"), fix(245, 49.0245, "end")]
        stay = SimpleNamespace(
            started_at=START - timedelta(hours=10), ended_at=at(25),
            poi_lat=49, poi_lon=9, poi_radius=80,
        )
        events = [(at(0), "vehicle_enter"), (at(240), "vehicle_exit")]
        self.assertEqual(
            list(short_drives(points, events, {(1, "departure"): stay}, _classify, previous)),
            [],
        )
