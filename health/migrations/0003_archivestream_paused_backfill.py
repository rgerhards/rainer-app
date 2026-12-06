from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("health", "0002_health_archive")]

    operations = [
        migrations.AddField(
            model_name="archivestream", name="paused_backfill", field=models.JSONField(blank=True, default=dict),
        ),
        migrations.AddField(
            model_name="archivestream", name="encrypted_paused_backfill_token", field=models.BinaryField(null=True),
        ),
    ]
