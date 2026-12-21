from django.db import migrations, models
from django.db.models import Q


class Migration(migrations.Migration):
    dependencies = [("vacations", "0005_lodging_invoices")]

    operations = [
        migrations.AddField(
            model_name="accommodation",
            name="latitude",
            field=models.DecimalField(blank=True, decimal_places=6, max_digits=8, null=True),
        ),
        migrations.AddField(
            model_name="accommodation",
            name="longitude",
            field=models.DecimalField(blank=True, decimal_places=6, max_digits=9, null=True),
        ),
        migrations.AddConstraint(
            model_name="accommodation",
            constraint=models.CheckConstraint(
                condition=(
                    Q(latitude__isnull=True, longitude__isnull=True)
                    | Q(latitude__isnull=False, longitude__isnull=False,
                        latitude__range=(-90, 90), longitude__range=(-180, 180))
                ),
                name="accommodation_valid_coordinates",
            ),
        ),
    ]
