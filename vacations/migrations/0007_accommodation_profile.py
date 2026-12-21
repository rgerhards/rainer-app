from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("vacations", "0006_accommodation_coordinates")]

    operations = [
        migrations.AddField(model_name="accommodation", name="website",
                            field=models.URLField(blank=True, db_default="", max_length=500)),
        migrations.AddField(model_name="accommodation", name="email",
                            field=models.EmailField(blank=True, db_default="")),
        migrations.AddField(model_name="accommodation", name="phone",
                            field=models.CharField(blank=True, db_default="", max_length=40)),
        migrations.AddField(model_name="accommodation", name="whatsapp",
                            field=models.CharField(blank=True, db_default="", max_length=16)),
        migrations.AddField(model_name="accommodation", name="contact",
                            field=models.CharField(blank=True, db_default="", max_length=160)),
        migrations.AddField(model_name="accommodation", name="notes",
                            field=models.TextField(blank=True, db_default="", max_length=5000)),
        migrations.AddField(model_name="accommodation", name="thumbnail",
                            field=models.BinaryField(null=True, editable=False)),
    ]
