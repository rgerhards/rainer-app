from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("lunch", "0011_locationrest")]

    operations = [
        migrations.AddField(
            model_name="locationrest", name="place",
            field=models.CharField(blank=True, default="", max_length=80),
        ),
        migrations.AlterField(
            model_name="locationrest", name="sensor",
            field=models.CharField(
                choices=[("stationary_motion", "Stationary Motion"), ("wifi", "Wifi")], max_length=17,
            ),
        ),
        migrations.AlterField(
            model_name="locationrest", name="reason",
            field=models.CharField(
                choices=[
                    ("motion", "Motion"), ("stop", "Stop"), ("disabled", "Disabled"),
                    ("interrupted", "Interrupted"), ("disconnected", "Disconnected"), ("changed", "Changed"),
                ],
                max_length=12,
            ),
        ),
    ]
