import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("vacations", "0016_itinerary")]

    operations = [
        migrations.CreateModel(
            name="TravelDocument",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("filename", models.CharField(max_length=255)),
                ("content", models.BinaryField()),
                ("draft", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE,
                                            related_name="documents", to="vacations.planningdraft")),
            ],
            options={"ordering": ["filename", "pk"]},
        ),
        migrations.CreateModel(
            name="PlanningTask",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("title", models.CharField(max_length=180, verbose_name="Aufgabe")),
                ("due", models.DateField(blank=True, null=True, verbose_name="Fällig am")),
                ("done", models.BooleanField(default=False)),
                ("version", models.PositiveIntegerField(default=1)),
                ("draft", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE,
                                            related_name="planning_tasks", to="vacations.planningdraft")),
            ],
            options={"ordering": ["done", models.OrderBy(models.F("due"), nulls_last=True), "pk"]},
        ),
    ]
