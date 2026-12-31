from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("routing", "0002_staticroute_route_table_fields"),
    ]

    operations = [
        migrations.AddField(
            model_name="staticroute",
            name="description",
            field=models.CharField(blank=True, default="", max_length=255),
        ),
    ]
