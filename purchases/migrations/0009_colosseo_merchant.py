from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("purchases", "0008_classify_netto_crate_deposits")]

    merchants = [
        ("netto", "Netto Marken-Discount"),
        ("edeka", "EDEKA"),
        ("rewe", "REWE"),
        ("aldi_sued", "ALDI SÜD"),
        ("colosseo", "Ristorante Colosseo"),
    ]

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
