from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("purchases", "0009_colosseo_merchant")]

    merchants = [
        ("netto", "Netto Marken-Discount"),
        ("edeka", "EDEKA"),
        ("rewe", "REWE"),
        ("aldi_sued", "ALDI SÜD"),
        ("mpreis", "MPREIS"),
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
