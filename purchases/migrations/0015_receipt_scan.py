import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("purchases", "0014_restaurant_visit"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="ReceiptScan",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("capture_id", models.UUIDField()),
                ("status", models.CharField(
                    choices=[("pending", "Offen"), ("completed", "Verarbeitet"), ("discarded", "Verworfen")],
                    default="pending", max_length=9,
                )),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("page_count", models.PositiveSmallIntegerField()),
                ("payload_digest", models.CharField(max_length=64)),
                ("owner", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to=settings.AUTH_USER_MODEL)),
                ("receipt", models.ForeignKey(
                    blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="scans",
                    to="purchases.receipt",
                )),
            ],
            options={
                "indexes": [models.Index(fields=["owner", "-id"], name="receipt_scan_owner_latest_idx")],
                "constraints": [
                    models.UniqueConstraint(fields=["owner", "capture_id"], name="receipt_scan_owner_capture_unique"),
                    models.CheckConstraint(condition=models.Q(page_count__range=(1, 6)), name="receipt_scan_page_count"),
                    models.CheckConstraint(
                        condition=models.Q(status__in=("pending", "completed", "discarded"))
                        & (models.Q(receipt__isnull=True) | models.Q(status="completed")),
                        name="receipt_scan_status_receipt",
                    ),
                ],
            },
        ),
        migrations.CreateModel(
            name="ReceiptScanPage",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("position", models.PositiveSmallIntegerField()),
                ("image", models.BinaryField()),
                ("width", models.PositiveSmallIntegerField()),
                ("height", models.PositiveSmallIntegerField()),
                ("scan", models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE, related_name="pages", to="purchases.receiptscan",
                )),
            ],
            options={
                "ordering": ["position"],
                "constraints": [
                    models.UniqueConstraint(fields=["scan", "position"], name="receipt_scan_page_position_unique"),
                    models.CheckConstraint(condition=models.Q(position__range=(1, 6)), name="receipt_scan_page_position"),
                ],
            },
        ),
    ]
