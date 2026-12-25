from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("lunch", "0021_activity_sample_confidences"),
    ]

    operations = [
        migrations.AddField(
            model_name="locationrest",
            name="poi_id",
            field=models.UUIDField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="locationrest",
            name="poi_lat",
            field=models.FloatField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="locationrest",
            name="poi_lon",
            field=models.FloatField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="locationrest",
            name="poi_radius",
            field=models.PositiveSmallIntegerField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="locationrest",
            name="poi_area",
            # The previous worker can still insert rows during handover or rollback.
            field=models.CharField(blank=True, default="", db_default="", max_length=60),
        ),
    ]
