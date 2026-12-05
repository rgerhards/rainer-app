import re

from django.db import migrations, models


def preserve_netto_attribution(apps, schema_editor):
    database = schema_editor.connection.alias
    receipts = apps.get_model("purchases", "Receipt").objects.using(database)
    aliases = apps.get_model("purchases", "ProductAlias").objects.using(database)
    aliases.update(merchant="netto")
    for receipt in receipts.filter(merchant="netto").only("receipt_number").iterator():
        match = re.fullmatch(r"([0-9]{1,7})/[0-9]{3}/[0-9]{4}", receipt.receipt_number)
        if match:
            receipt.branch = f"Filiale {match[1]}"
            receipt.save(update_fields=["branch"])


class Migration(migrations.Migration):
    dependencies = [("purchases", "0004_receipt_merchant")]

    merchants = [("netto", "Netto Marken-Discount"), ("edeka", "EDEKA")]
    sources = [
        ("pdf", "Original-PDF"),
        ("assisted", "Bereitgestellter Bontext"),
        ("scan", "Gescannter Kassenbon"),
    ]

    operations = [
        migrations.AlterField(
            model_name="receipt",
            name="merchant",
            field=models.CharField(blank=True, choices=merchants, db_default="", max_length=32),
        ),
        migrations.AddField(
            model_name="receipt",
            name="branch",
            field=models.CharField(blank=True, db_default="", max_length=255),
        ),
        migrations.AlterField(
            model_name="receipt",
            name="merchant_source",
            field=models.CharField(blank=True, choices=sources, db_default="", max_length=8),
        ),
        migrations.AlterField(
            model_name="receipt",
            name="parse_source",
            field=models.CharField(choices=sources, default="pdf", max_length=8),
        ),
        migrations.AddField(
            model_name="productalias",
            name="merchant",
            field=models.CharField(blank=True, choices=merchants, db_default="", max_length=32),
        ),
        migrations.RunPython(preserve_netto_attribution, migrations.RunPython.noop),
        migrations.RemoveConstraint(
            model_name="productalias",
            name="product_owner_alias_unique",
        ),
        migrations.AddConstraint(
            model_name="productalias",
            constraint=models.UniqueConstraint(
                fields=("owner", "merchant", "description", "quantity_unit"),
                name="product_merchant_alias_unique",
            ),
        ),
    ]
