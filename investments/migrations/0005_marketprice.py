from django.db import migrations, models

import investments.models


class Migration(migrations.Migration):
    dependencies = [("investments", "0004_asset_entry_estimated")]

    operations = [
        migrations.CreateModel(
            name="MarketPrice",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("isin", models.CharField(max_length=12, validators=[investments.models.validate_isin], verbose_name="ISIN")),
                ("date", models.DateField(verbose_name="Handelstag")),
                ("close", models.DecimalField(decimal_places=8, max_digits=18, verbose_name="Schlusskurs in €")),
            ],
            options={
                "constraints": [
                    models.UniqueConstraint(fields=("isin", "date"), name="investments_marketprice_isin_date"),
                    models.CheckConstraint(
                        condition=models.Q(close__gt=0), name="investments_marketprice_positive"
                    ),
                ],
            },
        ),
    ]
