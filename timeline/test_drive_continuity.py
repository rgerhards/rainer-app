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
    def test_return_to_parking_uses_arrival_position_at_new_departure_time(self):
        points = [fix(t, 49 + metres / 111195, str(t)) for t, metres in (
            (0, -1200), (100, 0), (250, 190), (400, 35), (490, -65), (620, -1300),
        )]
        events = [(at(0), "vehicle_enter"), (at(100), "vehicle_exit"), (at(100), "walk_enter"),
                  (at(480), "vehicle_enter"), (at(620), "vehicle_exit")]
        drives = list(short_drives(points, events, {}, _classify))
        origin = drives[1][3]
        self.assertTrue(origin.parking_return)
        self.assertEqual((origin.latitude, origin.recorded_at), (49, at(480)))
        self.assertEqual(points[1].recorded_at, at(100))
        points[3].latitude = 49 + 75 / 111195
        self.assertIsNone(list(short_drives(points, events, {}, _classify))[1][3])

    def test_slow_departure_after_dropoff_needs_confirmed_wifi_and_car_audio(self):
        previous = fix(13, 49, "bt")
        points = [fix(16, 49.0002, "wifi"), fix(171, 49.0084, "arrival")]
        stay = SimpleNamespace(started_at=at(-24), ended_at=at(16.4),
                               poi_lat=49, poi_lon=9, poi_radius=100)
        events = [(at(0), "bt_connected"), (at(25), "still_enter"),
                  (at(164), "bt_disconnected"), (at(191), "walk_enter")]
        def drives(departures, activity=events):
            return list(short_drives(points, activity, departures, _classify, previous))
        confirmed = {(1, "wifi"): stay}
        self.assertEqual(drives(confirmed), [(0, 1, points, previous)])
        self.assertEqual(drives({}), [])
        self.assertEqual(drives(confirmed, [events[0], (at(25), "walk_enter"), *events[2:]]), [])
        points[1].latitude = 49.0004
        self.assertEqual(drives(confirmed), [])

    def test_dense_departure_does_not_split_a_short_drive(self):
        points = [fix(i * 30, 49 + i * .003, str(i)) for i in range(11)]
        events = [(at(0), "vehicle_enter"), (at(300), "vehicle_exit")]
        self.assertEqual(list(short_drives(points, events, {}, _classify)), [(0, 10, points, None)])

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
