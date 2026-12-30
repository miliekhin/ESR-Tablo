from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('routing', '0001_initial'),
    ]

    operations = [
        migrations.AddField(
            model_name='staticroute',
            name='admin_distance',
            field=models.PositiveIntegerField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='staticroute',
            name='fib',
            field=models.BooleanField(default=False),
        ),
        migrations.AddField(
            model_name='staticroute',
            name='metrics',
            field=models.JSONField(blank=True, default=list),
        ),
        migrations.AddField(
            model_name='staticroute',
            name='origin_from',
            field=models.CharField(blank=True, default='', max_length=128),
        ),
        migrations.AddField(
            model_name='staticroute',
            name='origin_peer',
            field=models.CharField(blank=True, default='', max_length=128),
        ),
        migrations.AddField(
            model_name='staticroute',
            name='origin_updated',
            field=models.CharField(blank=True, default='', max_length=64),
        ),
        migrations.AddField(
            model_name='staticroute',
            name='protocol',
            field=models.CharField(blank=True, default='', max_length=64),
        ),
        migrations.AddField(
            model_name='staticroute',
            name='route_code',
            field=models.CharField(blank=True, default='', max_length=24),
        ),
    ]
