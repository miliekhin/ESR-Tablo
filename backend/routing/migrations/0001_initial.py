# Generated manually for the ESR-3250 Tablo static routes feature.

from django.db import migrations, models


class Migration(migrations.Migration):

    initial = True

    dependencies = []

    operations = [
        migrations.CreateModel(
            name="StaticRoutesScannerState",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "status",
                    models.CharField(
                        choices=[
                            ("ok", "Успешно"),
                            ("error", "Ошибка"),
                            ("not_configured", "Не настроено"),
                            ("unknown", "Неизвестно"),
                        ],
                        default="unknown",
                        max_length=16,
                    ),
                ),
                ("last_address", models.CharField(blank=True, default="", max_length=253)),
                ("last_attempt_at", models.DateTimeField(blank=True, null=True)),
                ("last_success_at", models.DateTimeField(blank=True, null=True)),
                ("last_error_code", models.CharField(blank=True, default="", max_length=64)),
                (
                    "last_error_detail",
                    models.CharField(blank=True, default="", max_length=500),
                ),
                ("routes_found", models.PositiveIntegerField(default=0)),
                ("added_count", models.PositiveIntegerField(default=0)),
                ("removed_count", models.PositiveIntegerField(default=0)),
            ],
        ),
        migrations.CreateModel(
            name="StaticRoute",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                ("router_address", models.CharField(db_index=True, max_length=253)),
                ("address_family", models.CharField(max_length=8)),
                ("destination", models.CharField(max_length=64)),
                ("vrf", models.CharField(blank=True, default="", max_length=64)),
                (
                    "route_type",
                    models.CharField(default="gateway", max_length=24),
                ),
                ("gateway", models.CharField(blank=True, default="", max_length=128)),
                ("interface", models.CharField(blank=True, default="", max_length=128)),
                ("tunnel", models.CharField(blank=True, default="", max_length=128)),
                ("metric", models.PositiveIntegerField(blank=True, null=True)),
                ("track_id", models.PositiveIntegerField(blank=True, null=True)),
                ("name", models.CharField(blank=True, default="", max_length=128)),
                ("flags", models.JSONField(blank=True, default=list)),
                ("source_line", models.TextField()),
                ("fingerprint", models.CharField(max_length=40)),
                ("is_active", models.BooleanField(default=True)),
                ("first_seen_at", models.DateTimeField()),
                ("last_seen_at", models.DateTimeField()),
                ("removed_at", models.DateTimeField(blank=True, null=True)),
            ],
            options={
                "ordering": ("address_family", "destination", "vrf", "id"),
            },
        ),
        migrations.AddConstraint(
            model_name="staticroute",
            constraint=models.UniqueConstraint(
                fields=("router_address", "fingerprint"),
                name="uniq_static_route_address_fingerprint",
            ),
        ),
        migrations.AddIndex(
            model_name="staticroute",
            index=models.Index(
                fields=["router_address", "is_active"], name="route_addr_active_idx"
            ),
        ),
    ]
