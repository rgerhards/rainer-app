from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("purchases", "0005_receipt_branch_scan_and_merchant_alias")]

    merchants = [("netto", "Netto Marken-Discount"), ("edeka", "EDEKA"), ("rewe", "REWE")]

    operations = [
        migrations.AlterField(
            model_name="receipt",
            name="merchant",
            field=models.CharField(blank=True, choices=merchants, db_default="", max_length=32),
        ),
        migrations.AlterField(
            model_name="productalias",
            name="merchant",
            field=models.CharField(blank=True, choices=merchants, db_default="", max_length=32),
        ),
    ]
