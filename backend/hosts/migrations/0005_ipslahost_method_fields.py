from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('hosts', '0004_ipslahost_monitoring_enabled'),
    ]

    operations = [
        migrations.AddField(
            model_name='ipslahost',
            name='is_manual',
            field=models.BooleanField(default=False),
        ),
        migrations.AddField(
            model_name='ipslahost',
            name='interval_seconds',
            field=models.PositiveIntegerField(default=30),
        ),
        migrations.AddField(
            model_name='ipslahost',
            name='last_checked_at',
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='ipslahost',
            name='method',
            field=models.CharField(
                choices=[
                    ('ip_sla', 'IP SLA на роутере'),
                    ('ping_router', 'PING на роутере'),
                    ('ping_server', 'PING на текущем сервере'),
                ],
                default='ip_sla',
                max_length=24,
            ),
        ),
        migrations.AddField(
            model_name='ipslahost',
            name='source_interface_cli',
            field=models.CharField(blank=True, default='', max_length=128),
        ),
        migrations.AlterField(
            model_name='hostprobesample',
            name='test_id',
            field=models.PositiveIntegerField(default=101),
        ),
        migrations.AlterField(
            model_name='ipslahost',
            name='test_id',
            field=models.PositiveIntegerField(),
        ),
        migrations.AlterModelOptions(
            name='ipslahost',
            options={
                'ordering': ('test_id',),
                'verbose_name': 'Хост мониторинга',
                'verbose_name_plural': 'Хосты мониторинга',
            },
        ),
    ]
