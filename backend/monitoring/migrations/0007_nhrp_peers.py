import django.utils.timezone
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('monitoring', '0006_networkinterface_tunnels'),
    ]

    operations = [
        migrations.CreateModel(
            name='NhrpCollectorState',
            fields=[
                ('id', models.PositiveSmallIntegerField(default=1, primary_key=True, serialize=False)),
                ('status', models.CharField(choices=[('unknown', 'Нет данных'), ('ok', 'Работает'), ('error', 'Ошибка'), ('not_configured', 'Не настроено')], default='unknown', max_length=24)),
                ('last_address', models.CharField(blank=True, default='', max_length=253)),
                ('last_attempt_at', models.DateTimeField(blank=True, null=True)),
                ('last_success_at', models.DateTimeField(blank=True, null=True)),
                ('last_error_code', models.CharField(blank=True, default='', max_length=40)),
                ('last_error_detail', models.TextField(blank=True, default='')),
                ('updated_at', models.DateTimeField(auto_now=True)),
            ],
            options={
                'verbose_name': 'Состояние сборщика NHRP',
                'verbose_name_plural': 'Состояния сборщика NHRP',
            },
        ),
        migrations.CreateModel(
            name='NhrpPeer',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('router_address', models.CharField(max_length=253)),
                ('tunnel_name', models.CharField(max_length=64)),
                ('tunnel_address', models.CharField(max_length=64)),
                ('nbma_address', models.CharField(max_length=64)),
                ('peer_type', models.CharField(blank=True, default='', max_length=24)),
                ('flags', models.CharField(blank=True, default='', max_length=32)),
                ('expire', models.CharField(blank=True, default='', max_length=32)),
                ('created', models.CharField(blank=True, default='', max_length=32)),
                ('available', models.BooleanField(db_index=True, default=True)),
                ('first_seen_at', models.DateTimeField(default=django.utils.timezone.now)),
                ('last_seen_at', models.DateTimeField(db_index=True, default=django.utils.timezone.now)),
                ('updated_at', models.DateTimeField(auto_now=True)),
            ],
            options={
                'verbose_name': 'NHRP-пир',
                'verbose_name_plural': 'NHRP-пиры',
                'ordering': ('tunnel_name', 'tunnel_address', 'nbma_address', 'id'),
                'indexes': [
                    models.Index(fields=['router_address', 'available'], name='nhrp_peer_addr_avail_idx'),
                ],
                'constraints': [
                    models.UniqueConstraint(fields=('router_address', 'tunnel_name', 'tunnel_address', 'nbma_address'), name='uniq_nhrp_peer_identity'),
                ],
            },
        ),
        migrations.CreateModel(
            name='NhrpPeerDescription',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('router_address', models.CharField(max_length=253)),
                ('tunnel_name', models.CharField(max_length=64)),
                ('tunnel_address', models.CharField(max_length=64)),
                ('nbma_address', models.CharField(max_length=64)),
                ('description', models.CharField(blank=True, default='', max_length=255)),
                ('updated_at', models.DateTimeField(auto_now=True)),
            ],
            options={
                'verbose_name': 'Описание NHRP-пира',
                'verbose_name_plural': 'Описания NHRP-пиров',
                'constraints': [
                    models.UniqueConstraint(fields=('router_address', 'tunnel_name', 'tunnel_address', 'nbma_address'), name='uniq_nhrp_peer_description'),
                ],
            },
        ),
    ]
