from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("timeline", "0003_chargingsite_driveplan_movementday")]
    operations = [
        migrations.AddField(
            model_name="driveplan", name="motorway_access", field=models.JSONField(default=dict, db_default={}),
        ),
    ]
