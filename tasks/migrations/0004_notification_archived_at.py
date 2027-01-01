from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("tasks", "0003_voicereceipt")]
    operations = [
        migrations.AddField(
            model_name="notification",
            name="archived_at",
            field=models.DateTimeField(blank=True, db_index=True, null=True),
        ),
    ]
