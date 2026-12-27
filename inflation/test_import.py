import json
from datetime import date
from decimal import Decimal
from io import StringIO
from unittest.mock import patch

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase

from inflation.management.commands import sync_inflation
from inflation.models import InflationObservation


def eurostat_payload():
    periods = [f"{year}-{month:02d}" for year in range(1999, 2026) for month in range(1, 13)]
    count = len(periods)
    codes = {
        "freq": ["M"], "unit": ["RCH_A", "I25"], "coicop18": ["TOTAL"],
        "geo": ["EA"], "time": periods,
    }
    return {
        "id": list(codes),
        "size": list(map(len, codes.values())),
        "dimension": {
            key: {"category": {"index": {code: index for index, code in enumerate(sequence)}}}
            for key, sequence in codes.items()
        },
        "value": {
            **{str(i): 1.2 for i in range(count)},
            **{str(i + count): 99.87 for i in range(count)},
        },
        "status": {str(count): "p"},
    }


class InflationImportTests(TestCase):
    def run_import(self, payload, *args):
        with patch.object(sync_inflation, "fetch", return_value=json.dumps(payload).encode()):
            call_command("sync_inflation", "--eurostat-only", *args, stdout=StringIO())

    def test_import_uses_source_rate_and_replaces_revised_values(self):
        payload = eurostat_payload()
        self.run_import(payload, "--dry-run")
        self.assertFalse(InflationObservation.objects.exists())

        self.run_import(payload)
        first = InflationObservation.objects.get(series="euro_area", month=date(1999, 1, 1))
        self.assertEqual(first.index_value, Decimal("99.87"))
        self.assertEqual(first.yoy_percent, Decimal("1.2"))
        self.assertEqual(first.source_flag, "p")

        payload["value"]["0"] = 1.3
        self.run_import(payload)
        first.refresh_from_db()
        self.assertEqual(first.yoy_percent, Decimal("1.3"))
        self.assertEqual(InflationObservation.objects.count(), 324)

    def test_incomplete_or_shorter_source_preserves_stored_rows(self):
        payload = eurostat_payload()
        existing = InflationObservation.objects.create(
            series="euro_area", month=date(2026, 1, 1), index_value=102,
        )
        with self.assertRaisesMessage(CommandError, "bereits gespeicherten Stand"):
            self.run_import(payload)
        del payload["value"]["1"]
        with self.assertRaisesMessage(CommandError, "1999-02"):
            self.run_import(payload)
        self.assertEqual(list(InflationObservation.objects.all()), [existing])
