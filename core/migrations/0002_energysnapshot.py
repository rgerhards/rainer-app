import django.core.serializers.json
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("core", "0001_initial")]

    operations = [
        migrations.CreateModel(
            name="EnergySnapshot",
            fields=[
                ("source", models.CharField(max_length=32, primary_key=True, serialize=False)),
                ("data", models.JSONField(encoder=django.core.serializers.json.DjangoJSONEncoder)),
                ("updated_at", models.DateTimeField(auto_now=True)),
            ],
        ),
    ]
