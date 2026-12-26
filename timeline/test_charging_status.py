from datetime import timedelta
from unittest.mock import patch

from django.core.cache import cache
from django.test import SimpleTestCase
from django.utils import timezone

from .charging_status import lookup
from .ev_models import ChargingSite


class StatusTests(SimpleTestCase):
    def setUp(self):
        cache.delete("ocpdb-sources-v1")
        self.addCleanup(cache.delete, "ocpdb-sources-v1")
        self.source = dict(uid="example", name="Example", realtime_status="ACTIVE",
                           realtime_data_updated_at=timezone.now().isoformat())
        self.site = ChargingSite(operator="EWE Go GmbH", latitude=49, longitude=7)
        self.place = dict(source="example", publish=True, operator={"name": "DE*EWE"},
                          coordinates=dict(latitude=49, longitude=7),
                          evses=[dict(status=s, presence="PRESENT") for s in
                                 ("AVAILABLE", "CHARGING", "OUTOFORDER", "UNKNOWN")])

    @patch("timeline.charging_status.fetch")
    def test_counts_and_ambiguity(self, fetch):
        fetch.side_effect = [[self.source], [self.place], [self.place, self.place]]
        self.assertEqual(lookup(self.site)["counts"], {"frei": 1, "lädt": 1, "defekt": 1, "unbekannt": 1})
        self.assertEqual(lookup(self.site), {})

    @patch("timeline.charging_status.fetch")
    def test_stale_feed(self, fetch):
        self.source["realtime_data_updated_at"] = (timezone.now() - timedelta(hours=1)).isoformat()
        fetch.side_effect = [[self.source], [self.place]]
        self.assertEqual(lookup(self.site), {})
