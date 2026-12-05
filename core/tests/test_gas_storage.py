import io
import json
from datetime import date
from unittest.mock import patch

from django.core.cache import cache
from django.test import SimpleTestCase

from core.gas_storage import parse_storage_csv, storage_dashboard


class GasStorageTests(SimpleTestCase):
    def setUp(self):
        env = patch.dict("os.environ", {"AGSI_API_KEY": ""})
        env.start()
        self.addCleanup(env.stop)

    def tearDown(self):
        cache.clear()

    def test_calendar_year_and_gas_year_boundaries(self):
        csv = ".;04/2025-03/2026;04/2026-03/2027\n01.03.;31,00;\n01.04.;30,00;32,00\n01.05.;31,00;33,00\n"
        result = parse_storage_csv(csv, date(2026, 5, 2))
        self.assertEqual(result["latest"], {"date": date(2026, 5, 1), "value": 33.0})
        self.assertEqual([p["date"] for p in result["series"]], ["2026-03-01", "2026-04-01", "2026-05-01"])

    def test_missing_and_future_values_are_not_current(self):
        csv = ".;04/2026-03/2027\n30.12.;99,00\n31.12.;100,03\n01.01.;\n02.01.;101,00\n"
        result = parse_storage_csv(csv, date(2027, 1, 1))
        self.assertEqual(result["latest"], {"date": date(2026, 12, 31), "value": 100.03})

    def test_failure_uses_last_success_and_marks_old_data(self):
        cache.set("gas_storage_last_success", {"latest": {"date": date(2026, 1, 1), "value": 40.0}, "series": []})
        with patch("core.gas_storage.urlopen", side_effect=OSError):
            result = storage_dashboard(date(2026, 1, 10))
        self.assertEqual(result["latest"]["value"], 40.0)
        self.assertTrue(result["stale"])

    @patch.dict("os.environ", {"AGSI_API_KEY": "test-key"})
    def test_prefers_fresh_direct_data_and_does_not_forward_key_on_redirects(self):
        payload = {"data": [
            {"gasDayStart": "2026-03-30", "full": "55.27", "status": "C"},
            {"gasDayStart": "2026-04-03", "full": "54.98", "status": "E"},
            {"gasDayStart": "2026-04-04", "full": "0", "status": "N"},
            {"gasDayStart": "2026-04-05", "full": "51", "status": "C"},
        ]}
        with patch("core.gas_storage.urlopen", return_value=io.BytesIO(json.dumps(payload).encode())) as open_url:
            result = storage_dashboard(date(2026, 4, 4))
        self.assertEqual(result["latest"], {"date": date(2026, 4, 3), "value": 54.98})
        self.assertEqual(result["source_name"], "GIE AGSI")
        self.assertEqual([point["date"] for point in result["series"]], ["2026-03-30", "2026-04-03"])
        open_url.assert_called_once()
        request = open_url.call_args.args[0]
        self.assertEqual(request.unredirected_hdrs.get("X-key"), "test-key")

    @patch.dict("os.environ", {"AGSI_API_KEY": "test-key"})
    def test_missing_agsi_data_falls_back_to_public_csv_with_matching_attribution(self):
        csv = b".;04/2025-03/2026;04/2026-03/2027\n03.04.;31,00;40,25\n"
        with patch("core.gas_storage.urlopen", side_effect=[io.BytesIO(b'{"error":"access denied"}'), io.BytesIO(csv)]):
            result = storage_dashboard(date(2026, 4, 4))
        self.assertEqual(result["latest"], {"date": date(2026, 4, 3), "value": 40.25})
        self.assertEqual(result["source_name"], "Bundesnetzagentur · GIE AGSI")

    @patch.dict("os.environ", {"AGSI_API_KEY": "test-key"})
    def test_outage_does_not_replace_newer_cached_data_with_older_fallback(self):
        direct = b'{"data":[{"gasDayStart":"2026-04-03","full":"41.33","status":"C"}]}'
        csv = b".;04/2025-03/2026;04/2026-03/2027\n02.04.;31,00;40,25\n"
        with patch("core.gas_storage.urlopen", return_value=io.BytesIO(direct)):
            storage_dashboard(date(2026, 4, 4))
        cache.delete("gas_storage_current")
        with patch("core.gas_storage.urlopen", side_effect=[OSError(), io.BytesIO(csv)]):
            result = storage_dashboard(date(2026, 4, 4))
        self.assertEqual(result["latest"], {"date": date(2026, 4, 3), "value": 41.33})
        self.assertEqual(result["source_name"], "GIE AGSI")
