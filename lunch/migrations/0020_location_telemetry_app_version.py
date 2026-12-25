from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("lunch", "0019_movement_diagnostic_kinds"),
    ]

    operations = [
        migrations.AddField(
            model_name="locationdiarypoint",
            name="app_version",
            field=models.CharField(blank=True, max_length=11, null=True),
        ),
        migrations.AddField(
            model_name="locationmeasurement",
            name="app_version",
            field=models.CharField(blank=True, max_length=11, null=True),
        ),
        migrations.AddField(
            model_name="locationrest",
            name="app_version",
            field=models.CharField(blank=True, max_length=11, null=True),
        ),
        migrations.AddField(
            model_name="powerevent",
            name="app_version",
            field=models.CharField(blank=True, max_length=11, null=True),
        ),
    ]
