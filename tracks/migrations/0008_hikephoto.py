import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("tracks", "0007_hikes")]

    operations = [
        migrations.CreateModel(
            name="HikePhoto",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("image", models.BinaryField()),
                ("hike", models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE, related_name="photos", to="tracks.hike",
                )),
            ],
            options={"ordering": ["pk"]},
        ),
    ]
