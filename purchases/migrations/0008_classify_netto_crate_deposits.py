from django.db import migrations


def classify_netto_crate_deposits(apps, schema_editor):
    receipt_line = apps.get_model("purchases", "ReceiptLine")
    receipt_line.objects.using(schema_editor.connection.alias).filter(
        receipt__merchant="netto",
        description__iexact="Traeg.voll 12x0,7/0,75l",
        kind__in=("product", "return"),
    ).update(kind="deposit")


class Migration(migrations.Migration):
    dependencies = [("purchases", "0007_aldi_sued_merchant")]

    operations = [migrations.RunPython(classify_netto_crate_deposits, migrations.RunPython.noop)]
