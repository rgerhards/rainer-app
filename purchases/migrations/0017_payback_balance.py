from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("purchases", "0016_receipt_scan_duplicate_matching")]

    operations = [
        migrations.AddField(
            model_name="gmailconnection",
            name="payback_points",
            field=models.PositiveIntegerField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="gmailconnection",
            name="payback_received",
            field=models.DateTimeField(blank=True, null=True),
        ),
    ]
