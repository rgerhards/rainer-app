from contextlib import redirect_stderr, redirect_stdout
from hashlib import sha256
from io import BytesIO, StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from timeline.inspect_google import TimelineInspectionError, inspect_google_timeline, main


START = "2026-03-15T00:10:00+02:00"
END = "2026-03-15T00:30:00+02:00"
COORDINATE = "-10.05°, 12.25°"


def export_bytes(document):
    return json.dumps(document, ensure_ascii=False).encode("utf-8")


class InspectGoogleTimelineTest(unittest.TestCase):
    def test_recognizes_android_shapes_and_preserves_input(self):
        source = b"\xef\xbb\xbf" + export_bytes({
            "semanticSegments": [
                {"startTime": START, "endTime": END, "visit": {
                    "topCandidate": {"placeId": "PRIVATE-ID", "placeLocation": {"latLng": COORDINATE}},
                }},
                {"startTime": START, "endTime": END, "activity": {
                    "start": {"latLng": COORDINATE}, "end": {"latLng": "90°, -180°"},
                }},
                {"startTime": START, "endTime": END, "timelinePath": [{"point": COORDINATE, "time": START}]},
                {"startTime": START, "endTime": END, "timelineMemory": {}},
            ],
            "rawSignals": [
                {"position": {"LatLng": COORDINATE, "timestamp": START}},
                {"wifiScan": {"source": "PRIVATE-WIFI"}},
                {"activityRecord": {}},
            ],
            "userLocationProfile": {"frequentPlaces": []},
            "SECRET-FIELD": {},
        })
        stream = BytesIO(source)
        report = inspect_google_timeline(stream)
        self.assertEqual(stream.getvalue(), source)
        self.assertEqual(report, inspect_google_timeline(BytesIO(source)))
        self.assertEqual(report["bytes"], len(source))
        self.assertEqual(report["sha256"], sha256(source).hexdigest())
        self.assertEqual(report["semantic_segments"], {
            "entries": 4,
            "kinds": {"activity": 1, "timelineMemory": 1, "timelinePath": 1, "visit": 1},
            "path_points": 1,
            "coverage": {"first_local_date": "2026-03-15", "last_local_date": "2026-03-15"},
        })
        self.assertEqual(report["raw_signals"]["kinds"], {"activityRecord": 1, "position": 1, "wifiScan": 1})
        self.assertEqual(report["unknown_root_fields"], 1)
        self.assertTrue(report["location_profile_present"])
        self.assertEqual(report["issues"], {})
        for secret in (COORDINATE, "PRIVATE-ID", "PRIVATE-WIFI", "SECRET-FIELD"):
            self.assertNotIn(secret, json.dumps(report, ensure_ascii=False))

    def test_reports_ambiguous_malformed_and_out_of_order_records(self):
        source = export_bytes({
            "semanticSegments": [
                False,
                {"startTime": START, "endTime": END, "visit": {}, "activity": {}},
                {"startTime": END, "endTime": START, "visit": {}},
                {"startTime": "2026-03-15T00:10:00", "endTime": END, "timelinePath": []},
                {"startTime": START, "endTime": END, "timelinePath": [
                    {"point": COORDINATE, "time": END},
                    {"point": "500°, 0°", "time": START},
                    {"point": COORDINATE, "time": "2026-03-15T00:00:00+02:00"},
                ]},
            ],
            "rawSignals": [{"position": {}}, {"unrecognized": {}}],
            "userLocationProfile": [],
        })
        summary = inspect_google_timeline(BytesIO(source))
        self.assertEqual(summary["semantic_segments"]["entries"], 5)
        self.assertEqual(summary["semantic_segments"]["path_points"], 3)
        self.assertEqual(summary["issues"], {
            "invalid_path_point": 1,
            "invalid_raw_position": 1,
            "invalid_segment_interval": 2,
            "missing_or_ambiguous_raw_signal_kind": 1,
            "missing_or_ambiguous_segment_kind": 2,
            "missing_or_empty_path": 1,
            "missing_or_invalid_visit_coordinate": 1,
            "path_point_out_of_order": 1,
            "path_point_outside_segment_interval": 1,
            "unexpected_location_profile_shape": 1,
        })

    def test_empty_export_reports_absent_coverage(self):
        report = inspect_google_timeline(BytesIO(b'{"semanticSegments":[]}'))
        self.assertIsNone(report["semantic_segments"]["coverage"])
        self.assertEqual(report["raw_signals"]["entries"], 0)

    def test_refuses_unrecognized_invalid_and_ambiguous_json(self):
        for source in (
            b"[]",
            b'{"timelineObjects":[]}',
            b'{"semanticSegments":{}}',
            b'{"semanticSegments":[],"rawSignals":{}}',
            b'{"semanticSegments":[],"semanticSegments":[]}',
            b'{"semanticSegments":[],"x":NaN}',
            b'{"semanticSegments":[',
            b"\xff",
        ):
            with self.subTest(source=source), self.assertRaises(TimelineInspectionError):
                inspect_google_timeline(BytesIO(source))
        with patch("timeline.inspect_google.MAX_SOURCE_BYTES", 8), self.assertRaises(TimelineInspectionError):
            inspect_google_timeline(BytesIO(b'{"semanticSegments":[]}'))

    def test_cli_summary_and_private_error_output(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "PRIVATE-FILENAME.json"
            path.write_bytes(b'{"semanticSegments":[]}')
            with redirect_stdout(StringIO()) as output:
                status = main([str(path)])
            self.assertEqual(status, 0)
            self.assertEqual(json.loads(output.getvalue())["semantic_segments"]["entries"], 0)
            with redirect_stderr(StringIO()) as error:
                status = main([str(path.with_suffix(".missing"))])
            self.assertEqual(status, 2)
            self.assertNotIn("PRIVATE-FILENAME", error.getvalue())


if __name__ == "__main__":
    unittest.main()
