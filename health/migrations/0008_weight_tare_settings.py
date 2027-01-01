import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("health", "0007_captured_weight"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="WeightTareSettings",
            fields=[
                ("owner", models.OneToOneField(
                    on_delete=django.db.models.deletion.CASCADE, primary_key=True, serialize=False,
                    to=settings.AUTH_USER_MODEL,
                )),
                ("tare_grams", models.PositiveSmallIntegerField(default=100)),
                ("tare_version", models.PositiveBigIntegerField(default=0)),
            ],
            options={
                "constraints": [
                    models.CheckConstraint(
                        condition=models.Q(tare_grams__range=(0, 9999)), name="health_weight_tare_range",
                    ),
                ],
            },
        ),
    ]
