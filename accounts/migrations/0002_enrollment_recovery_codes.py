from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("accounts", "0001_initial")]

    operations = [
        migrations.AddField(
            model_name="enrollment",
            name="recovery_hashes",
            field=models.JSONField(default=list),
        ),
        migrations.AddField(
            model_name="enrollment",
            name="recovery_receipt",
            field=models.CharField(blank=True, max_length=64),
        ),
    ]
