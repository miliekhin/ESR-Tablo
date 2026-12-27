from django.db import migrations, models
from django.db.models import F


def copy_aliases_to_custom_descriptions(apps, schema_editor):
    network_interface = apps.get_model("monitoring", "NetworkInterface")
    network_interface.objects.exclude(if_description="").update(
        custom_description=F("if_description")
    )


class Migration(migrations.Migration):
    dependencies = [
        ("monitoring", "0004_interfacecollectorstate_networkinterface_and_more"),
    ]

    operations = [
        migrations.AddField(
            model_name="networkinterface",
            name="custom_description",
            field=models.CharField(blank=True, default="", max_length=255),
        ),
        migrations.RunPython(
            copy_aliases_to_custom_descriptions,
            migrations.RunPython.noop,
        ),
    ]
