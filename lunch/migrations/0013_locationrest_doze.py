from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("lunch", "0012_locationrest_wifi")]

    operations = [
        migrations.AlterField(
            model_name="locationrest", name="sensor",
            field=models.CharField(
                choices=[("stationary_motion", "Stationary Motion"), ("wifi", "Wifi"), ("doze", "Doze")],
                max_length=17,
            ),
        ),
        migrations.AlterField(
            model_name="locationrest", name="reason",
            field=models.CharField(
                choices=[
                    ("motion", "Motion"), ("stop", "Stop"), ("disabled", "Disabled"),
                    ("interrupted", "Interrupted"), ("disconnected", "Disconnected"), ("changed", "Changed"),
                    ("awake", "Awake"),
                ],
                max_length=12,
            ),
        ),
    ]
