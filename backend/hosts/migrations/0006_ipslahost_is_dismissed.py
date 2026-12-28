from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('hosts', '0005_ipslahost_method_fields'),
    ]

    operations = [
        migrations.AddField(
            model_name='ipslahost',
            name='is_dismissed',
            field=models.BooleanField(default=False),
        ),
    ]
