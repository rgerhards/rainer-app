from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest import TestCase

from .vehicle_context import VehicleContext
from .journeys import select_legs


START = datetime(2026, 12, 29, 11, 51, 2, tzinfo=timezone.utc)


def at(seconds):
    return START + timedelta(seconds=seconds)


def fix(seconds, metres, accuracy=5):
    return SimpleNamespace(
        recorded_at=at(seconds), latitude=49 + metres / 111195, longitude=9, accuracy=accuracy,
        account_id=1, session_id=1, missed=False, after_exclusion=False,
    )


class VehicleContextTests(TestCase):
    def test_best_sequence_beats_greedy_long_interval(self):
        long = (0, 5, (), None, "high", ["vehicle_activity"])
        first = (0, 2, (), None, "high", ["paired_audio", "vehicle_activity"])
        last = (2, 5, (), None, "high", ["paired_audio", "vehicle_activity"])
        self.assertEqual(list(select_legs(6, [long, last, first])), [first, last])

    def test_unmatched_connection_does_not_transfer_a_parking_position(self):
        context = VehicleContext()
        context.add(at(0), "bt_disconnected", "a")
        context.add(at(100), "bt_connected", "b")
        self.assertTrue(context.conflicting_devices(at(-10), at(98)))
        self.assertFalse(context.conflicting_devices(at(10), at(98)))

    def test_pairs_same_tag_and_absorbs_a_brief_reconnect(self):
        context = VehicleContext()
        for seconds, kind, tag in [
            (0, "bt_connected", "a"),
            (20, "bt_disconnected", "missing"),
            (85, "bt_disconnected", "a"),
            (94, "bt_connected", "a"),
            (300, "bt_disconnected", "a"),
        ]:
            context.add(at(seconds), kind, tag)
        self.assertEqual(context.rides, [(at(0), at(300), "a")])

    def test_overlapping_connections_are_ambiguous(self):
        context = VehicleContext()
        context.add(at(0), "bt_connected", "a")
        context.add(at(20), "bt_connected", "b")
        context.add(at(85), "bt_disconnected", "a")
        context.add(at(94), "bt_disconnected", "b")
        self.assertEqual(context.rides, [])

    def parking_return(self, other_tag=None, delayed_by=0):
        start = 3388 + delayed_by  # 12:47:30
        context = VehicleContext()
        context.add(at(-350), "bt_connected", "car")
        context.add(at(0), "bt_disconnected", "car")
        if other_tag:
            context.add(at(1200), "bt_connected", other_tag)
            context.add(at(1400), "bt_disconnected", other_tag)
        context.add(at(start), "bt_connected", "car")
        context.add(at(start + 300), "bt_disconnected", "car")
        # A continuous walk away from the car and back to the approach at 12:45:08.
        walk = [fix(t, m, accuracy) for t, m, accuracy in [
            (4, 0, 5), (180, 203, 5), (375, 418, 8), (560, 695, 7), (720, 887, 8),
            (890, 1128, 9), (1050, 1320, 4), (1230, 1440, 19), (1400, 1390, 8),
            (1565, 1397, 5), (1760, 1400, 5), (1950, 1260, 8), (2150, 1070, 7),
            (2320, 915, 19), (2510, 750, 5), (2700, 568, 8), (2840, 404, 5),
            (3010, 270, 7), (3140, 174, 6), (3246, 66, 6),
        ]]
        points = [*walk, fix(start + 14, 299)]
        return context, at(start), points

    def test_measured_parking_position_is_reused_with_growing_uncertainty(self):
        context, start, points = self.parking_return()
        anchor = context.origin(start, "car", points, len(points) - 1)
        self.assertIsNotNone(anchor)
        self.assertTrue(anchor.parking_return)
        self.assertEqual((anchor.recorded_at, anchor.latitude, anchor.longitude),
                         (start, points[0].latitude, points[0].longitude))
        self.assertGreater(anchor.accuracy, points[0].accuracy)
        self.assertFalse(hasattr(anchor, "tag"))
        self.assertEqual(points[0].recorded_at, at(4))

    def test_return_needs_same_vehicle_and_continuous_points(self):
        for broken in ("missed", "after_exclusion", "session_id", "account_id"):
            with self.subTest(broken=broken):
                context, start, points = self.parking_return()
                setattr(points[8], broken, 2)
                self.assertIsNone(context.origin(start, "car", points, len(points) - 1))
        context, start, points = self.parking_return(other_tag="other")
        self.assertIsNone(context.origin(start, "car", points, len(points) - 1))

    def test_return_needs_recent_nearby_approach_and_plausible_departure(self):
        context, start, points = self.parking_return()
        left = len(points) - 1
        points[left - 1].latitude = fix(3246, 110).latitude
        self.assertIsNone(context.origin(start, "car", points, left))
        points[left - 1].latitude = fix(3246, 66).latitude
        points[left].latitude = fix(3402, 650).latitude
        self.assertIsNone(context.origin(start, "car", points, left))
        context, start, points = self.parking_return(delayed_by=100)
        self.assertIsNone(context.origin(start, "car", points, len(points) - 1))
