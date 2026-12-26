import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("lunch", "0027_vehicleset")]

    operations = [
        migrations.CreateModel(
            name="WifiMidnightPoint",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("recorded_at", models.DateTimeField()),
                ("confirmed_at", models.DateTimeField()),
                ("latitude", models.FloatField()),
                ("longitude", models.FloatField()),
                ("stay", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to="lunch.locationrest")),
            ],
            options={
                "constraints": [models.UniqueConstraint(fields=("stay", "recorded_at"), name="lunch_wifi_midnight")],
            },
        ),
    ]
