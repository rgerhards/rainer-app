from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("lunch", "0028_wifimidnightpoint")]

    operations = [
        migrations.AlterField(
            model_name="locationmeasurement",
            name="trigger",
            field=models.CharField(blank=True, choices=[
                ("initial", "Initial"),
                ("interval", "Interval"),
                ("wifi_exit", "Wifi Exit"),
                ("motion", "Motion"),
                ("resume", "Resume"),
                ("activity", "Activity"),
                ("car_start", "Car Start"),
                ("car_end", "Car End"),
                ("bt_start", "Bt Start"),
                ("bt_end", "Bt End"),
            ], max_length=9, null=True),
        ),
    ]
