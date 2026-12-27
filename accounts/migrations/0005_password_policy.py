from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("accounts", "0004_personal_modules")]
    operations = [
        migrations.AddField(
            model_name="account", name="allow_password_only",
            field=models.BooleanField(default=False, db_default=False),
        ),
        migrations.AddField(
            model_name="account", name="login_revision",
            field=models.PositiveIntegerField(default=0, db_default=0),
        ),
    ]
