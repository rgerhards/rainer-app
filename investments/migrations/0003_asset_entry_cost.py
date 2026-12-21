from django.core.validators import MinValueValidator
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("investments", "0002_depot_holder_name_depotshare")]

    operations = [
        migrations.AddField(
            model_name="asset", name="entry_price",
            field=models.DecimalField("Einstand je Stück in € (optional)", max_digits=18, decimal_places=6,
                                      null=True, blank=True, validators=[MinValueValidator(0)]),
        ),
        migrations.AddField(
            model_name="asset", name="entry_total",
            field=models.DecimalField("Einstand gesamt in € (optional)", max_digits=14, decimal_places=2,
                                      null=True, blank=True, validators=[MinValueValidator(0)]),
        ),
    ]
