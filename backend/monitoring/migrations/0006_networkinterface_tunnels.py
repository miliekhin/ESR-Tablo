from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('monitoring', '0005_networkinterface_custom_description'),
    ]

    operations = [
        migrations.AddField(
            model_name='networkinterface',
            name='tunnel_encapsulation',
            field=models.CharField(blank=True, default='', max_length=32),
        ),
        migrations.AddField(
            model_name='networkinterfacesample',
            name='mtu',
            field=models.PositiveIntegerField(blank=True, null=True),
        ),
    ]
