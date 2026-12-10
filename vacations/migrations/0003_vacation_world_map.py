import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ("vacations", "0002_vacation_photos_and_stops"),
    ]

    operations = [
        migrations.CreateModel(
            name="VacationWorldMap",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("owner", models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, to=settings.AUTH_USER_MODEL)),
                ("revision", models.CharField(blank=True, max_length=64)),
                ("trip_count", models.PositiveIntegerField(default=0)),
                ("manual_count", models.PositiveIntegerField(default=0)),
                ("track_count", models.PositiveIntegerField(default=0)),
                ("image", models.BinaryField()),
            ],
        ),
    ]
