from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("lunch", "0013_locationrest_doze")]

    operations = [
        migrations.AddField(
            model_name="locationdiarypoint",
            name="altitude_wgs84_m",
            field=models.FloatField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="locationdiarypoint",
            name="vertical_accuracy_m",
            field=models.FloatField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="locationdiarypoint",
            name="altitude_msl_m",
            field=models.FloatField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="locationdiarypoint",
            name="msl_accuracy_m",
            field=models.FloatField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="locationdiarypoint",
            name="msl_calculated",
            field=models.BooleanField(blank=True, null=True),
        ),
    ]
