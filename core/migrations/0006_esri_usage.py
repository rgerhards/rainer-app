from datetime import date

from django.db import migrations, models


def set_existing_esri_expiry(apps, schema_editor):
    configuration = apps.get_model("core", "AppConfiguration")
    configuration.objects.using(schema_editor.connection.alias).filter(pk=1).exclude(
        esri_api_key=""
    ).update(esri_expires_on=date(2027, 12, 23))


class Migration(migrations.Migration):
    dependencies = [("core", "0005_agenttoken")]

    operations = [
        migrations.AddField(
            model_name="appconfiguration",
            name="esri_expires_on",
            field=models.DateField(blank=True, null=True),
        ),
        migrations.CreateModel(
            name="EsriTileUsage",
            fields=[
                ("date", models.DateField(primary_key=True, serialize=False)),
                ("count", models.PositiveBigIntegerField()),
            ],
        ),
        migrations.RunPython(set_existing_esri_expiry, migrations.RunPython.noop),
    ]
