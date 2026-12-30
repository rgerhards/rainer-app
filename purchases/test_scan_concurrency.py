from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.db import connections
from django.test import TransactionTestCase

from .models import Receipt, ReceiptScan, ReceiptScanPage
from .scan_inbox import prepare_scan_upload, store_scan
from .services import complete_receipt_scan
from .test_scan_inbox import uploaded_image
from .tests import ALDI_TEXT


class ConcurrentIntakeTests(TransactionTestCase):
    def setUp(self):
        self.owner = get_user_model().objects.create_user("parallel-scans")

    def parallel(self, operation, inputs):
        ready = Barrier(2, timeout=10)

        def run(value):
            try:
                ready.wait()
                return operation(value)
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as workers:
            return list(workers.map(run, inputs))

    def test_simultaneous_uploads_store_one_set_of_pages(self):
        pages = prepare_scan_upload([uploaded_image(), uploaded_image("gray")])
        results = self.parallel(lambda key: store_scan(self.owner.pk, key, pages), [uuid4(), uuid4()])
        self.assertEqual(sum(created for _, created in results), 1)
        self.assertEqual({scan.pk for scan, _ in results}, {ReceiptScan.objects.get().pk})
        self.assertEqual(ReceiptScanPage.objects.count(), 2)

    def test_different_photos_of_one_purchase_completed_in_parallel(self):
        scans = [
            store_scan(self.owner.pk, uuid4(), prepare_scan_upload([uploaded_image(color)]))[0]
            for color in ("gray", "white")
        ]
        results = self.parallel(
            lambda pk: complete_receipt_scan(self.owner, pk, ALDI_TEXT), [scan.pk for scan in scans],
        )
        self.assertEqual(sum(duplicate for _, duplicate in results), 1)
        receipt = Receipt.objects.get()
        self.assertEqual(receipt.status, Receipt.Status.CONFIRMED)
        self.assertEqual(receipt.scans.count(), 2)
