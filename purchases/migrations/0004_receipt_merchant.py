from django.db import migrations, models

from purchases.netto import has_netto_header_v1


def backfill_merchant(apps, schema_editor):
    receipts = apps.get_model("purchases", "Receipt").objects.using(schema_editor.connection.alias)
    review_reason = "Händler im Belegkopf nicht eindeutig erkannt."
    for receipt in receipts.only("original_text", "parse_source", "review_reason").iterator():
        if has_netto_header_v1(receipt.original_text):
            receipt.merchant = "netto"
            receipt.merchant_source = receipt.parse_source
            receipt.save(update_fields=["merchant", "merchant_source"])
        elif review_reason not in receipt.review_reason:
            receipt.status = "review"
            receipt.review_reason = f"{receipt.review_reason} {review_reason}".strip()
            receipt.save(update_fields=["status", "review_reason"])


class Migration(migrations.Migration):
    dependencies = [("purchases", "0003_assisted_source_integrity")]

    operations = [
        migrations.AddField(
            model_name="receipt",
            name="merchant",
            field=models.CharField(blank=True, choices=[("netto", "Netto Marken-Discount")], db_default="", max_length=32),
        ),
        migrations.AddField(
            model_name="receipt",
            name="merchant_source",
            field=models.CharField(
                blank=True, choices=[("pdf", "Original-PDF"), ("assisted", "Bereitgestellter Bontext")],
                db_default="", max_length=8,
            ),
        ),
        migrations.AddField(
            model_name="receipt",
            name="gmail_sender",
            field=models.EmailField(blank=True, db_default="", max_length=254),
        ),
        migrations.RunPython(backfill_merchant, migrations.RunPython.noop),
    ]
