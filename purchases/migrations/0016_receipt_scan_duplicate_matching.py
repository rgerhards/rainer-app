from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("purchases", "0015_receipt_scan")]

    operations = [
        migrations.AddField(
            model_name="receiptscan",
            name="transcription_digest",
            field=models.CharField(blank=True, db_default="", max_length=64),
        ),
        migrations.AddIndex(
            model_name="receiptscan",
            index=models.Index(fields=["owner", "payload_digest"], name="receipt_scan_owner_payload_idx"),
        ),
    ]
