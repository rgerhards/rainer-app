from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("purchases", "0010_mpreis_merchant"), ("vacations", "0009_vacationcomment")]

    merchants = [
        ("netto", "Netto Marken-Discount"),
        ("edeka", "EDEKA"),
        ("rewe", "REWE"),
        ("aldi_sued", "ALDI SÜD"),
        ("mpreis", "MPREIS"),
        ("colosseo", "Ristorante Colosseo"),
        ("sport_woell", "Sport Wöll"),
    ]

    operations = [
        migrations.AddField(
            model_name="receipt", name="comment", field=models.TextField(blank=True, db_default=""),
        ),
        migrations.AddField(
            model_name="receipt", name="vacation",
            field=models.ForeignKey(
                blank=True, null=True, on_delete=models.SET_NULL, related_name="receipts", to="vacations.vacation",
            ),
        ),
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
