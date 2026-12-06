import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    initial = True

    dependencies = [migrations.swappable_dependency(settings.AUTH_USER_MODEL)]

    operations = [
        migrations.CreateModel(
            name="VacationSource",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("title", models.CharField(max_length=180)),
                ("text", models.TextField()),
                ("checksum", models.CharField(max_length=64)),
                ("imported_at", models.DateTimeField(auto_now_add=True)),
                ("owner", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to=settings.AUTH_USER_MODEL)),
            ],
            options={
                "constraints": [
                    models.UniqueConstraint(fields=["owner", "checksum"], name="vacation_source_owner_checksum"),
                ],
            },
        ),
        migrations.CreateModel(
            name="Vacation",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("first_line", models.PositiveIntegerField()),
                ("last_line", models.PositiveIntegerField()),
                ("year", models.PositiveSmallIntegerField(blank=True, null=True)),
                ("destination", models.CharField(blank=True, max_length=250)),
                ("start_date", models.DateField(blank=True, null=True)),
                ("end_date", models.DateField(blank=True, null=True)),
                ("period", models.CharField(blank=True, max_length=120)),
                ("notes", models.TextField(blank=True)),
                ("import_note", models.CharField(blank=True, max_length=250)),
                ("status", models.CharField(
                    choices=[
                        ("pending", "Zu prüfen"), ("confirmed", "Bestätigt"),
                        ("duplicate", "Dublette"), ("note", "Nur Notiz"),
                    ],
                    default="pending", max_length=9,
                )),
                ("source", models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE, related_name="entries", to="vacations.vacationsource",
                )),
            ],
            options={
                "ordering": [
                    models.F("year").desc(nulls_last=True),
                    models.F("start_date").desc(nulls_last=True),
                    "source_id",
                    "first_line",
                    "pk",
                ],
                "constraints": [
                    models.CheckConstraint(
                        condition=models.Q(first_line__gte=1) & models.Q(last_line__gte=models.F("first_line")),
                        name="vacation_valid_source_lines",
                    ),
                    models.CheckConstraint(
                        condition=(
                            models.Q(end_date__isnull=True)
                            | (models.Q(start_date__isnull=False) & models.Q(end_date__gte=models.F("start_date")))
                        ),
                        name="vacation_valid_date_range",
                    ),
                ],
            },
        ),
    ]
