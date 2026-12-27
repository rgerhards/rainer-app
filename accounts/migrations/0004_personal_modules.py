import accounts.models
from django.conf import settings
from django.db import migrations, models


def existing_accounts(apps, schema_editor):
    personal = apps.get_model("accounts", "Account").objects.using(
        schema_editor.connection.alias
    ).filter(emergency=False)
    installed = {"energy", "inflation", *settings.APP_MODULES}
    personal.filter(user__username="rainer").update(
        module_keys=sorted(installed), manages_installation=True,
    )
    personal.filter(user__username="ulrike").update(module_keys=["tasks", "vacations"])


class Migration(migrations.Migration):
    dependencies = [("accounts", "0003_securitykey_backup_eligible")]
    operations = [
        migrations.AddField(
            model_name="account", name="module_keys",
            field=models.JSONField(default=accounts.models.initial_modules, db_default=["tasks"]),
        ),
        migrations.AddField(
            model_name="account", name="module_revision",
            field=models.PositiveIntegerField(default=0, db_default=0),
        ),
        migrations.AddField(
            model_name="account", name="manages_installation",
            field=models.BooleanField(default=False, db_default=False),
        ),
        migrations.RunPython(existing_accounts, migrations.RunPython.noop),
    ]
