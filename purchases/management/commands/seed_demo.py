from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from purchases.models import Product, Receipt, ReceiptLine
from purchases.services import assign_product, import_assisted_receipt


def _formatted(amount):
    return f"{amount:.2f}".replace(".", ",")


def _receipt_text(day, number, rows, *, needs_review=False):
    total = sum(Decimal(amount) for _, amount in rows)
    if needs_review:
        total += Decimal("0.53")
    items = "\n".join(f"{name:<35}{_formatted(Decimal(amount)):>5} B" for name, amount in rows)
    return (
        "*** eBon ***\nNETTO\nWWW.NETTO-ONLINE.DE\n"
        "                                    EUR\n"
        f"{items}\n"
        f"SUMME [{len(rows)}]                          {_formatted(total)}\n"
        "Datum        Uhrzeit\n"
        f"{day:%d.%m.%y}     09:34\n"
        "Filiale      Pos   Bed     Bon-Nr.\n"
        f"0001000      001   234567  {number:04d}\n"
    )


class Command(BaseCommand):
    help = "Legt synthetische Netto-Belege für ein vorhandenes Entwicklungskonto an."

    def add_arguments(self, parser):
        parser.add_argument("username")

    @transaction.atomic
    def handle(self, *args, **options):
        if not settings.DEBUG:
            raise CommandError("Demo-Daten sind nur im Entwicklungsmodus zulässig.")
        users = get_user_model().objects
        try:
            owner = users.get(username=options["username"])
        except get_user_model().DoesNotExist as exc:
            raise CommandError("Das Entwicklungskonto ist nicht vorhanden.") from exc

        today = timezone.localdate()
        yogurt, _ = Product.objects.get_or_create(owner=owner, name="Naturjoghurt", variant="Pur")
        previous = today.replace(day=1) - timedelta(days=2)
        examples = (
            (previous, [("Naturjoghurt 500g", "1.99"), ("Haferflocken 500g", "0.95")]),
            (
                today - timedelta(days=min(today.day - 1, 3)),
                [("Naturjoghurt 500g", "1.99"), ("Bauernbrot 500g", "2.49"), ("Hummus 200g", "2.19")],
            ),
            (
                today - timedelta(days=min(today.day - 1, 1)),
                [("Vollmilch 1l", "1.19"), ("Apfelsaft 1l", "2.15"), ("Bio Eier 6 St", "3.29")],
            ),
            (
                today,
                [
                    ("Naturjoghurt 450g", "1.99"), ("Kaffee 500g", "6.79"),
                    ("Butter 250g", "2.39"), ("Mozzarella 125g", "1.19"),
                ],
            ),
            (today, [("Mandeln 200g", "2.49")]),
        )
        receipts = []
        for index, (day, rows) in enumerate(examples, start=1):
            review = index == len(examples)
            receipt, created = import_assisted_receipt(
                owner, f"Demo_Netto_{index}.pdf",
                _receipt_text(day, 8000 + index, rows, needs_review=review),
                f"rainer-app-synthetic-demo-v1-{index}",
            )
            if not review and receipt.status != Receipt.Status.CONFIRMED:
                raise CommandError(f"Demo-Beleg {index} ist nicht bestätigt: {receipt.review_reason}")
            if created:
                for line in receipt.lines.filter(kind=ReceiptLine.Kind.PRODUCT, description__startswith="Naturjoghurt"):
                    assign_product(line, yogurt, remember=True)
            receipts.append(receipt)

        latest_confirmed = receipts[-2]
        self.stdout.write(f"Belegansicht /einkaeufe/?monat={latest_confirmed.purchase_date:%Y-%m}&beleg={latest_confirmed.pk}")
        self.stdout.write(f"Preisverlauf /einkaeufe/produkte/{yogurt.pk}/?beleg={latest_confirmed.pk}")
