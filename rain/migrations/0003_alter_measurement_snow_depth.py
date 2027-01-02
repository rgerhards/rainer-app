import django.core.validators
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("rain", "0002_snow_and_sync"),
    ]

    operations = [
        migrations.AlterField(
            model_name="measurement",
            name="snow_depth",
            field=models.DecimalField(
                blank=True,
                decimal_places=2,
                max_digits=5,
                null=True,
                validators=[
                    django.core.validators.MinValueValidator(0),
                    django.core.validators.MaxValueValidator(300),
                ],
                verbose_name="Schneehöhe in cm",
            ),
        ),
    ]
