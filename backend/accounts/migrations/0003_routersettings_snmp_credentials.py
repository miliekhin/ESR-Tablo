from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0002_routersettings"),
    ]

    operations = [
        migrations.AddField(
            model_name="routersettings",
            name="snmp_username",
            field=models.CharField(
                blank=True,
                default="",
                max_length=32,
                verbose_name="Логин SNMP",
            ),
        ),
        migrations.AddField(
            model_name="routersettings",
            name="snmp_password_encrypted",
            field=models.TextField(
                blank=True,
                default="",
                verbose_name="Пароль SNMP (зашифрован)",
            ),
        ),
    ]
