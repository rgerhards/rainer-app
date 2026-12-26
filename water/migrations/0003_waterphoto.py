import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ("water", "0002_watermeter_reading_meter"),
    ]

    operations = [
        migrations.CreateModel(
            name="WaterPhoto",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("measured_at", models.DateTimeField()),
                ("image", models.BinaryField()),
                ("detected_value", models.DecimalField(blank=True, decimal_places=3, max_digits=10, null=True)),
                ("capture_id", models.UUIDField()),
                ("meter", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                                            related_name="captures", to="water.watermeter")),
                ("owner", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE,
                                            related_name="water_photos", to=settings.AUTH_USER_MODEL)),
                ("reading", models.OneToOneField(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                                                related_name="water_photo", to="water.reading")),
            ],
            options={
                "ordering": ["-measured_at", "-pk"],
                "constraints": [
                    models.UniqueConstraint(fields=("owner", "capture_id"), name="water_photo_owner_capture"),
                ],
            },
        ),
    ]
