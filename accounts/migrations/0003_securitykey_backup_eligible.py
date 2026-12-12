from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("accounts", "0002_enrollment_recovery_codes")]

    operations = [
        migrations.AddField(
            model_name="securitykey",
            name="backup_eligible",
            field=models.BooleanField(default=False),
        ),
    ]
