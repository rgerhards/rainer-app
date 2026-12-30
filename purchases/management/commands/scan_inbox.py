"""Read private scan pages and atomically attach a checked transcription."""
import base64
import sys

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models import Count

from purchases.models import ReceiptScan
from purchases.parser import MAX_TEXT_BYTES
from purchases.scan_inbox import display_jpeg
from purchases.services import ReceiptInputError, import_scanned_receipt


class Command(BaseCommand):
    help = "Offene Scans auflisten, eine JPEG-Seite als Base64 ausgeben oder geprüften UTF-8-Text einlesen."

    def add_arguments(self, parser):
        parser.add_argument("username")
        actions = parser.add_subparsers(dest="action", required=True)
        actions.add_parser("list")
        page = actions.add_parser("page")
        page.add_argument("scan_id", type=int)
        page.add_argument("position", type=int)
        complete = actions.add_parser("complete")
        complete.add_argument("scan_id", type=int)

    def handle(self, *args, **options):
        owner = get_user_model().objects.filter(
            username=options["username"], is_active=True, account__emergency=False,
            account__module_keys__contains=["purchases"],
        ).first()
        if owner is None:
            raise CommandError("Aktives persönliches Konto mit Einkäufen erforderlich.")
        scans = ReceiptScan.objects.filter(owner=owner)
        if options["action"] == "list":
            pending = scans.filter(status="pending").annotate(n=Count("pages")).order_by("created_at", "pk")
            for scan in pending:
                self.stdout.write(f"{scan.pk}\t{scan.created_at.isoformat()}\t{scan.n}")
            return
        scans = scans.filter(pk=options["scan_id"]).exclude(status="discarded")
        if options["action"] == "page":
            scan = scans.first()
            page = scan and scan.pages.filter(position=options["position"]).first()
            if not page:
                raise CommandError("Seite nicht gefunden.")
            self.stdout.write(base64.b64encode(display_jpeg(page.image)).decode("ascii"))
            return

        # Read before locking. A slow pipe must not block other imports.
        try:
            raw = sys.stdin.buffer.read(MAX_TEXT_BYTES)
            if len(raw) >= MAX_TEXT_BYTES:
                raise CommandError("Bontext zu lang.")
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise CommandError("UTF-8-Text erwartet.") from exc
        with transaction.atomic():
            get_user_model().objects.select_for_update().get(pk=owner.pk)
            scan = scans.select_for_update().first()
            if not scan:
                raise CommandError("Scan nicht gefunden.")
            if scan.status == "completed" and not scan.receipt_id:
                raise CommandError("Der zugehörige Beleg wurde gelöscht.")
            try:
                receipt, _ = import_scanned_receipt(
                    owner, f"Bon-{scan.pk}.txt", text, f"inbox:{scan.capture_id}",
                )
            except ReceiptInputError as exc:
                raise CommandError(str(exc)) from exc
            if scan.receipt_id and scan.receipt_id != receipt.pk:
                raise CommandError("Scan bereits einem anderen Beleg zugeordnet.")
            scan.receipt = receipt
            scan.status = "completed"
            scan.save(update_fields=["receipt", "status"])
        self.stdout.write(f"Beleg {receipt.pk} · {receipt.get_status_display()}")
