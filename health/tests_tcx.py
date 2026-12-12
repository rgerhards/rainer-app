import time
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlsplit

import requests
from django.test import SimpleTestCase

from .google import Error, HealthError
from .tcx import fetch_tcx, parse_tcx


def tcx(activity):
    return (
        '<TrainingCenterDatabase xmlns="http://www.garmin.com/xmlschemas/TrainingCenterDatabase/v2">'
        f"<Activities><Activity>{activity}</Activity></Activities></TrainingCenterDatabase>"
    ).encode()


def trackpoint(latitude, longitude):
    return (
        f"<Trackpoint><Position><LatitudeDegrees>{latitude}</LatitudeDegrees>"
        f"<LongitudeDegrees>{longitude}</LongitudeDegrees></Position></Trackpoint>"
    )


class TcxTests(SimpleTestCase):
    def test_positions_are_split_by_gaps_tracks_and_laps_and_ignore_courses(self):
        first = trackpoint(49.1, 9.1) + trackpoint(49.2, 9.2)
        second = trackpoint(49.3, 9.3)
        content = tcx(
            f"<Lap><Track>{first}<Trackpoint/>{second}{trackpoint('NaN', 8)}"
            f"{trackpoint(49.4, 9.4)}</Track><Track>{trackpoint(49.5, 9.5)}</Track></Lap>"
            f"<Lap><Track>{trackpoint(49.6, 9.6)}{trackpoint(49, 181)}</Track></Lap>"
            f"<Courses><Course><Track>{trackpoint(1, 2)}</Track></Course></Courses>"
        )
        self.assertEqual(parse_tcx(content), [
            [(49.1, 9.1), (49.2, 9.2)], [(49.3, 9.3)], [(49.4, 9.4)], [(49.5, 9.5)], [(49.6, 9.6)],
        ])

    def test_missing_gps_and_zero_coordinates_are_distinct(self):
        self.assertEqual(parse_tcx(tcx("<Lap><Track><Trackpoint/></Track></Lap>")), [])
        self.assertEqual(parse_tcx(tcx(f"<Lap><Track>{trackpoint(0, 0)}</Track></Lap>")), [[(0.0, 0.0)]])

    def test_invalid_xml_doctype_wrong_shape_and_multiple_activities_are_rejected(self):
        for content in (
            b"<malformed",
            b"<html/>",
            b"<!DOCTYPE TrainingCenterDatabase>" + tcx("<Lap/>"),
            b"<TrainingCenterDatabase><Activities><Activity/><Activity/></Activities></TrainingCenterDatabase>",
        ):
            with self.subTest(content=content), self.assertRaises(HealthError) as raised:
                parse_tcx(content)
            self.assertEqual(raised.exception.kind, Error.RESPONSE)

    def test_transport_requests_google_media_and_closes_response(self):
        content = tcx("<Lap/>")
        response = self.response(200, chunks=(content,))
        with requests.Session() as session, patch.object(session.get_adapter("https://health.googleapis.com"), "send",
                                                         return_value=response) as send:
            self.assertEqual(fetch_tcx(session, "token", "123", time.monotonic() + 10), content)
        prepared = send.call_args.args[0]
        url = urlsplit(prepared.url)
        self.assertEqual((url.scheme, url.netloc), ("https", "health.googleapis.com"))
        self.assertEqual(url.path, "/v4/users/me/dataTypes/exercise/dataPoints/123:exportExerciseTcx")
        self.assertEqual(parse_qs(url.query), {"alt": ["media"], "partialData": ["true"]})
        self.assertEqual(prepared.headers["Authorization"], "Bearer token")
        self.assertTrue(send.call_args.kwargs["stream"])
        response.raw.close.assert_called_once()

    def test_transport_does_not_read_error_redirect_or_oversized_bodies(self):
        for status, headers, error in (
            (302, {"Location": "https://example.com"}, Error.RESPONSE),
            (401, {}, Error.TOKEN),
            (403, {}, Error.ACCESS),
            (429, {"Retry-After": "17"}, Error.RATE_LIMIT),
            (503, {"Retry-After": "17"}, Error.NETWORK),
            (200, {"Content-Length": "12582913"}, Error.RESPONSE),
            (200, {"Content-Encoding": "gzip"}, Error.RESPONSE),
        ):
            with self.subTest(status=status, headers=headers):
                response = self.response(status, headers=headers)
                with requests.Session() as session:
                    adapter = session.get_adapter("https://health.googleapis.com")
                    with patch.object(adapter, "send", return_value=response) as send:
                        with self.assertRaises(HealthError) as raised:
                            fetch_tcx(session, "token", "123", time.monotonic() + 10)
                self.assertEqual(raised.exception.kind, error)
                self.assertEqual(raised.exception.retry_after, 17 if status in {429, 503} else 0)
                send.assert_called_once()
                response.raw.read1.assert_not_called()
                response.raw.close.assert_called_once()

    def test_transport_rejects_bad_identifier_and_expired_deadline_before_request(self):
        with requests.Session() as session, patch.object(session, "get_adapter") as get_adapter:
            for identifier in ("../../other", "１２３", True, "9223372036854775808"):
                with self.subTest(identifier=identifier), self.assertRaises(HealthError) as raised:
                    fetch_tcx(session, "token", identifier, time.monotonic() + 10)
                self.assertEqual(raised.exception.kind, Error.RESPONSE)
            with self.assertRaises(HealthError) as raised:
                fetch_tcx(session, "token", "123", time.monotonic() - 1)
            self.assertEqual(raised.exception.kind, Error.LIMIT)
        get_adapter.assert_not_called()

    def test_transport_discards_stream_when_deadline_expires(self):
        response = self.response(200, chunks=(b"abcd", b"ef"))
        with requests.Session() as session:
            adapter = session.get_adapter("https://health.googleapis.com")
            with (
                patch.object(adapter, "send", return_value=response),
                patch("health.tcx.monotonic", side_effect=(0, 0, 0.5, 1)),
                self.assertRaises(HealthError) as raised,
            ):
                fetch_tcx(session, "token", "123", 1)
        self.assertEqual(raised.exception.kind, Error.LIMIT)
        self.assertEqual(response.raw.read1.call_count, 2)
        response.raw.close.assert_called_once()

    @patch("health.tcx.MAX_TCX_BYTES", 5)
    def test_transport_caps_stream_and_parser_input(self):
        response = self.response(200, chunks=(b"abcd", b"ef"))
        with requests.Session() as session:
            adapter = session.get_adapter("https://health.googleapis.com")
            with patch.object(adapter, "send", return_value=response), self.assertRaises(HealthError) as raised:
                fetch_tcx(session, "token", "123", time.monotonic() + 10)
        self.assertEqual(raised.exception.kind, Error.RESPONSE)
        self.assertEqual(response.raw.read1.call_count, 2)
        response.raw.close.assert_called_once()
        with self.assertRaises(HealthError) as raised:
            parse_tcx(tcx("<Lap/>"))
        self.assertEqual(raised.exception.kind, Error.RESPONSE)

    @staticmethod
    def response(status, *, headers=None, chunks=()):
        response = requests.Response()
        response.status_code = status
        response.headers.update(headers or {})
        response.raw = Mock()
        response.raw.read1.side_effect = (*chunks, b"")
        return response
