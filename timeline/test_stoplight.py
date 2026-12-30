from unittest import TestCase

from .drive_context import short_drives
from .modes import _classify
from .test_drive_continuity import at, fix


class StoplightTests(TestCase):
    def setUp(self):
        self.points = [fix(t, 49 + m / 111195, str(t)) for t, m in (
            (16, 0), (23, 6), (149, 466), (234, 1222), (293, 2669), (353, 4006),
        )]
        self.events = [(at(t), kind) for t, kind in (
            (2, "vehicle_enter"), (24, "vehicle_exit"), (24, "walk_enter"),
            (53, "walk_exit"), (53, "still_enter"), (235, "vehicle_enter"),
        )]

    def legs(self):
        return [(a, b) for a, b, _, _ in short_drives(self.points, sorted(self.events), {}, _classify)]

    def test_slow_departure_then_confirmed_car_without_bluetooth(self):
        self.assertEqual(self.legs(), [(1, 3), (3, 5)])

    def test_disconnect_or_sustained_walk_blocks_recovery(self):
        self.events.append((at(28), "bt_disconnected"))
        self.assertEqual(self.legs(), [])
        self.events.pop()
        self.events[3] = (at(95), "walk_exit")
        self.assertEqual(self.legs(), [])

    def test_no_inference_from_stationary_or_uncertain_fix(self):
        self.points[2].accuracy = 60
        self.assertEqual(self.legs(), [])
        self.points[2].accuracy = 5
        self.points[2].latitude = self.points[1].latitude
        self.assertEqual(self.legs(), [])
