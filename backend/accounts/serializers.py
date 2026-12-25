from __future__ import annotations

import ipaddress
import re
import uuid

from django.conf import settings
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import serializers

from .models import (
    MAX_AUTO_SYNC_INTERVAL_MINUTES,
    MIN_AUTO_SYNC_INTERVAL_MINUTES,
    RouterSettings,
    User,
)
from .sections import SECTION_CHOICES, SECTION_ORDER, normalize_sections

_HOST_LABEL_RE = re.compile(r"^(?!-)[a-z0-9-]{1,63}(?<!-)$")
ROUTER_ADDRESS_ERROR = (
    "Укажите корректное имя хоста или ip-адрес без http://, порта и пути. "
    "Например: 192.168.1.1, 10.0.0.1 или router.local."
)
SNMP_USERNAME_REQUIRED_ERROR = "Укажите логин SNMP."
SNMP_PASSWORD_REQUIRED_ERROR = "Укажите пароль SNMP."
SNMP_PASSWORD_MIN_ERROR = "Пароль SNMP должен содержать не менее 8 символов."
SNMP_PASSWORD_MAX_ERROR = "Пароль SNMP не должен превышать 128 символов."
SNMP_USERNAME_SPACES_ERROR = "Логин SNMP не должен содержать пробелы."
SSH_USERNAME_REQUIRED_ERROR = "Укажите логин SSH."
SSH_PASSWORD_REQUIRED_ERROR = "Укажите пароль SSH."
SSH_PASSWORD_MAX_ERROR = "Пароль SSH не должен превышать 128 символов."
SSH_USERNAME_SPACES_ERROR = "Логин SSH не должен содержать пробелы."
SSH_USERNAME_MAX_ERROR = "Логин SSH не должен превышать 64 символа."


def normalize_router_address(raw_address: str) -> str:
    """Проверяет адрес без сетевых запросов и возвращает его канонический вид."""
    value = raw_address.strip()
    if not value:
        # Пустое значение допустимо и означает, что адрес ещё не задан.
        return ""
    if len(value) > 253 or "%" in value:
        raise serializers.ValidationError(ROUTER_ADDRESS_ERROR)

    # Допускаем IPv6 в квадратных скобках, но храним без них.
    ip_candidate = value[1:-1] if value.startswith("[") and value.endswith("]") else value
    try:
        return str(ipaddress.ip_address(ip_candidate))
    except ValueError:
        pass

    if any(character.isspace() or character in "/\\:@[]" for character in value):
        raise serializers.ValidationError(ROUTER_ADDRESS_ERROR)

    hostname = value[:-1] if value.endswith(".") else value
    if not hostname:
        raise serializers.ValidationError(ROUTER_ADDRESS_ERROR)
    try:
        ascii_hostname = hostname.encode("idna").decode("ascii").lower()
    except UnicodeError as exc:
        raise serializers.ValidationError(ROUTER_ADDRESS_ERROR) from exc

    labels = ascii_hostname.split(".")
    if (
        len(ascii_hostname) > 253
        or not all(_HOST_LABEL_RE.fullmatch(label) for label in labels)
        or all(label.isdigit() for label in labels)
    ):
        raise serializers.ValidationError(ROUTER_ADDRESS_ERROR)
    return ascii_hostname

PASSWORD_ERROR_MESSAGES = {
    "password_too_short": "Пароль должен содержать не менее 8 символов.",
    "password_too_common": "Пароль слишком простой и часто встречается. Выберите более надёжный пароль.",
    "password_entirely_numeric": "Пароль не может состоять только из цифр.",
    "password_too_similar": "Пароль слишком похож на ваши личные данные (ФИО или email).",
}


def _password_messages(exc: DjangoValidationError) -> list[str]:
    messages: list[str] = []
    for error in exc.error_list:
        text = PASSWORD_ERROR_MESSAGES.get(error.code, str(error.message))
        if text not in messages:
            messages.append(text)
    return messages


class LoginSerializer(serializers.Serializer):
    login = serializers.CharField(
        max_length=254,
        trim_whitespace=True,
        error_messages={
            "required": "Введите логин.",
            "blank": "Введите логин.",
            "null": "Введите логин.",
            "max_length": "Логин слишком длинный.",
        },
    )
    password = serializers.CharField(
        max_length=128,
        trim_whitespace=False,
        error_messages={
            "required": "Введите пароль.",
            "blank": "Введите пароль.",
            "null": "Введите пароль.",
            "max_length": "Пароль слишком длинный.",
        },
    )


class UserSerializer(serializers.ModelSerializer):
    """Публичное представление пользователя. Пароль и session_version не выходят наружу."""

    allowed_sections = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = (
            "id",
            "full_name",
            "email",
            "role",
            "allowed_sections",
            "is_active",
            "created_at",
            "updated_at",
        )
        read_only_fields = fields

    def get_allowed_sections(self, obj: User) -> list[str]:
        return obj.effective_sections()


class UserWriteSerializer(serializers.Serializer):
    full_name = serializers.CharField(
        max_length=200,
        trim_whitespace=True,
        error_messages={
            "required": "Укажите ФИО.",
            "blank": "Укажите ФИО.",
            "null": "Укажите ФИО.",
            "max_length": "ФИО не должно превышать 200 символов.",
        },
    )
    email = serializers.EmailField(
        max_length=254,
        error_messages={
            "required": "Укажите email.",
            "blank": "Укажите email.",
            "null": "Укажите email.",
            "invalid": "Введите корректный email.",
            "max_length": "Email слишком длинный.",
        },
    )
    role = serializers.ChoiceField(
        choices=User.Role.choices,
        error_messages={
            "required": "Выберите роль.",
            "null": "Выберите роль.",
            "invalid_choice": "Выберите корректную роль.",
        },
    )
    allowed_sections = serializers.ListField(
        child=serializers.ChoiceField(
            choices=SECTION_CHOICES,
            error_messages={"invalid_choice": "Неизвестный раздел."},
        ),
        required=False,
        default=list,
        error_messages={"not_a_list": "Некорректный список разделов."},
    )
    password = serializers.CharField(
        write_only=True,
        required=False,
        max_length=128,
        trim_whitespace=False,
        error_messages={
            "blank": "Укажите пароль.",
            "null": "Укажите пароль.",
            "max_length": "Пароль слишком длинный.",
        },
    )

    def validate_full_name(self, value: str) -> str:
        cleaned = " ".join(value.split())
        if not cleaned:
            raise serializers.ValidationError("Укажите ФИО.")
        return cleaned

    def validate_email(self, value: str) -> str:
        email = value.strip().lower()
        reserved = {
            settings.ROOT_EMAIL.casefold(),
            settings.ROOT_USERNAME.casefold(),
        }
        if email.casefold() in reserved:
            raise serializers.ValidationError("Этот email зарезервирован. Укажите другой адрес.")
        queryset = User.objects.filter(email__iexact=email)
        if self.instance is not None:
            queryset = queryset.exclude(pk=self.instance.pk)
        if queryset.exists():
            raise serializers.ValidationError("Пользователь с таким email уже существует.")
        return email

    def validate_allowed_sections(self, value: list[str]) -> list[str]:
        return normalize_sections(value)

    def validate(self, attrs):
        instance = self.instance
        password = attrs.get("password")

        if instance is None and password is None:
            raise serializers.ValidationError({"password": ["Укажите пароль."]})

        role = attrs.get("role", getattr(instance, "role", User.Role.USER))
        if role == User.Role.ADMIN:
            # Администратору доступны все разделы; хранимый список не нужен.
            attrs["allowed_sections"] = []
        elif "allowed_sections" in attrs:
            attrs["allowed_sections"] = normalize_sections(attrs["allowed_sections"])
        elif instance is None or instance.role == User.Role.ADMIN:
            attrs["allowed_sections"] = []

        if password is not None:
            candidate = User(
                email=attrs.get("email", getattr(instance, "email", "")),
                full_name=attrs.get("full_name", getattr(instance, "full_name", "")),
                role=role,
            )
            try:
                validate_password(password, user=candidate)
            except DjangoValidationError as exc:
                raise serializers.ValidationError({"password": _password_messages(exc)}) from exc

        return attrs

    def create(self, validated_data: dict) -> User:
        password = validated_data.pop("password")
        user = User(**validated_data)
        user.set_password(password)
        user.save()
        return user

    def update(self, instance: User, validated_data: dict) -> User:
        password = validated_data.pop("password", None)
        for field, value in validated_data.items():
            setattr(instance, field, value)
        if password is not None:
            instance.set_password(password)
            # Инвалидирует все остальные сессии пользователя. Текущую сессию
            # администратора представление обновит отдельно.
            instance.session_version = uuid.uuid4()
        instance.save()
        return instance


def validate_snmp_credentials(
    username: str, password: str, *, allow_empty: bool
) -> dict[str, list[str]]:
    """Общие правила для сохранения и проверки SNMP-доступа."""
    if not username and not password:
        if not allow_empty:
            return {
                "snmp_username": [SNMP_USERNAME_REQUIRED_ERROR],
                "snmp_password": [SNMP_PASSWORD_REQUIRED_ERROR],
            }
        return {}

    errors: dict[str, list[str]] = {}
    if not username:
        errors["snmp_username"] = [SNMP_USERNAME_REQUIRED_ERROR]
    elif any(character.isspace() for character in username):
        errors["snmp_username"] = [SNMP_USERNAME_SPACES_ERROR]
    if not password:
        errors["snmp_password"] = [SNMP_PASSWORD_REQUIRED_ERROR]
    elif len(password) < 8:
        errors["snmp_password"] = [SNMP_PASSWORD_MIN_ERROR]
    elif len(password) > 128:
        errors["snmp_password"] = [SNMP_PASSWORD_MAX_ERROR]
    return errors


def validate_ssh_credentials(
    username: str, password: str, *, allow_empty: bool
) -> dict[str, list[str]]:
    """Общие правила для сохранения и проверки SSH-доступа."""
    if not username and not password:
        if not allow_empty:
            return {
                "ssh_username": [SSH_USERNAME_REQUIRED_ERROR],
                "ssh_password": [SSH_PASSWORD_REQUIRED_ERROR],
            }
        return {}

    errors: dict[str, list[str]] = {}
    if not username:
        errors["ssh_username"] = [SSH_USERNAME_REQUIRED_ERROR]
    elif len(username) > 64:
        errors["ssh_username"] = [SSH_USERNAME_MAX_ERROR]
    elif any(character.isspace() for character in username):
        errors["ssh_username"] = [SSH_USERNAME_SPACES_ERROR]
    if not password:
        errors["ssh_password"] = [SSH_PASSWORD_REQUIRED_ERROR]
    elif len(password) > 128:
        errors["ssh_password"] = [SSH_PASSWORD_MAX_ERROR]
    return errors


class RouterSettingsSerializer(serializers.ModelSerializer):
    address = serializers.CharField(
        max_length=253,
        trim_whitespace=True,
        allow_blank=True,
        required=True,
        error_messages={
            "required": "Укажите имя хоста или ip-адрес.",
            "null": "Укажите имя хоста или ip-адрес или передайте пустую строку.",
            "max_length": "Адрес не должен превышать 253 символа.",
        },
    )
    snmp_username = serializers.CharField(
        max_length=32,
        trim_whitespace=True,
        allow_blank=True,
        required=False,
        error_messages={
            "max_length": "Логин SNMP не должен превышать 32 символа.",
        },
    )
    snmp_password = serializers.CharField(
        max_length=128,
        trim_whitespace=False,
        allow_blank=True,
        required=False,
        style={"input_type": "password"},
        error_messages={
            "max_length": SNMP_PASSWORD_MAX_ERROR,
        },
    )
    ssh_username = serializers.CharField(
        max_length=64,
        trim_whitespace=True,
        allow_blank=True,
        required=False,
        error_messages={
            "max_length": SSH_USERNAME_MAX_ERROR,
        },
    )
    ssh_password = serializers.CharField(
        max_length=128,
        trim_whitespace=False,
        allow_blank=True,
        required=False,
        style={"input_type": "password"},
        error_messages={
            "max_length": SSH_PASSWORD_MAX_ERROR,
        },
    )
    auto_sync_enabled = serializers.BooleanField(
        required=False,
        error_messages={
            "invalid": "Включите или отключите автосинхронизацию.",
            "null": "Включите или отключите автосинхронизацию.",
        },
    )
    auto_sync_interval_minutes = serializers.IntegerField(
        min_value=MIN_AUTO_SYNC_INTERVAL_MINUTES,
        max_value=MAX_AUTO_SYNC_INTERVAL_MINUTES,
        required=False,
        error_messages={
            "invalid": (
                "Интервал автосинхронизации должен быть целым числом "
                "от 1 до 1440 минут."
            ),
            "min_value": (
                "Интервал автосинхронизации должен быть целым числом "
                "от 1 до 1440 минут."
            ),
            "max_value": (
                "Интервал автосинхронизации должен быть целым числом "
                "от 1 до 1440 минут."
            ),
            "null": (
                "Интервал автосинхронизации должен быть целым числом "
                "от 1 до 1440 минут."
            ),
        },
    )

    class Meta:
        model = RouterSettings
        fields = (
            "address",
            "snmp_username",
            "snmp_password",
            "ssh_username",
            "ssh_password",
            "auto_sync_enabled",
            "auto_sync_interval_minutes",
            "updated_at",
        )
        read_only_fields = ("updated_at",)

    def validate_address(self, value: str) -> str:
        return normalize_router_address(value)

    def validate(self, attrs):
        has_username = "snmp_username" in attrs
        has_password = "snmp_password" in attrs
        if has_username or has_password:
            if has_username and has_password:
                errors = validate_snmp_credentials(
                    attrs["snmp_username"], attrs["snmp_password"], allow_empty=True
                )
                if errors:
                    raise serializers.ValidationError(errors)
            else:
                existing = self.instance
                if has_username:
                    username = attrs["snmp_username"]
                    if any(character.isspace() for character in username):
                        raise serializers.ValidationError(
                            {"snmp_username": [SNMP_USERNAME_SPACES_ERROR]}
                        )
                    # Пароль не передан: его можно сохранить, только если он уже есть.
                    if not username or existing is None or not existing.snmp_password_encrypted:
                        raise serializers.ValidationError(
                            {"snmp_password": [SNMP_PASSWORD_REQUIRED_ERROR]}
                        )
                else:
                    # Передан только новый пароль: логин должен уже существовать.
                    if existing is None or not existing.snmp_username:
                        raise serializers.ValidationError(
                            {"snmp_username": [SNMP_USERNAME_REQUIRED_ERROR]}
                        )
                    errors = validate_snmp_credentials(
                        existing.snmp_username, attrs["snmp_password"], allow_empty=False
                    )
                    if errors:
                        raise serializers.ValidationError(errors)

        ssh_has_username = "ssh_username" in attrs
        ssh_has_password = "ssh_password" in attrs
        if ssh_has_username or ssh_has_password:
            if ssh_has_username and ssh_has_password:
                errors = validate_ssh_credentials(
                    attrs["ssh_username"], attrs["ssh_password"], allow_empty=True
                )
                if errors:
                    raise serializers.ValidationError(errors)
            else:
                existing = self.instance
                if ssh_has_username:
                    username = attrs["ssh_username"]
                    if any(character.isspace() for character in username):
                        raise serializers.ValidationError(
                            {"ssh_username": [SSH_USERNAME_SPACES_ERROR]}
                        )
                    # Пароль можно не вводить повторно только для уже сохранённого
                    # логина. При смене логина нужен новый пароль.
                    if (
                        not username
                        or existing is None
                        or not existing.ssh_password_encrypted
                        or username != existing.ssh_username
                    ):
                        raise serializers.ValidationError(
                            {"ssh_password": [SSH_PASSWORD_REQUIRED_ERROR]}
                        )
                else:
                    if existing is None or not existing.ssh_username:
                        raise serializers.ValidationError(
                            {"ssh_username": [SSH_USERNAME_REQUIRED_ERROR]}
                        )
                    errors = validate_ssh_credentials(
                        existing.ssh_username, attrs["ssh_password"], allow_empty=False
                    )
                    if errors:
                        raise serializers.ValidationError(errors)
        return attrs


class SnmpAvailabilitySerializer(serializers.Serializer):
    address = serializers.CharField(
        max_length=253,
        trim_whitespace=True,
        allow_blank=False,
        error_messages={
            "required": "Сначала укажите адрес роутера.",
            "null": "Сначала укажите адрес роутера.",
            "blank": "Сначала укажите адрес роутера.",
            "max_length": "Адрес не должен превышать 253 символа.",
        },
    )
    snmp_username = serializers.CharField(
        max_length=32,
        trim_whitespace=True,
        allow_blank=False,
        error_messages={
            "required": SNMP_USERNAME_REQUIRED_ERROR,
            "null": SNMP_USERNAME_REQUIRED_ERROR,
            "blank": SNMP_USERNAME_REQUIRED_ERROR,
            "max_length": "Логин SNMP не должен превышать 32 символа.",
        },
    )
    snmp_password = serializers.CharField(
        max_length=128,
        trim_whitespace=False,
        allow_blank=True,
        required=False,
        style={"input_type": "password"},
        error_messages={
            "max_length": SNMP_PASSWORD_MAX_ERROR,
        },
    )

    def validate_address(self, value: str) -> str:
        normalized = normalize_router_address(value)
        if not normalized:
            raise serializers.ValidationError("Сначала укажите адрес роутера.")
        return normalized

    def validate(self, attrs):
        username = attrs["snmp_username"]
        password = attrs.get("snmp_password", "")
        if not password:
            if any(character.isspace() for character in username):
                raise serializers.ValidationError(
                    {"snmp_username": [SNMP_USERNAME_SPACES_ERROR]}
                )
            existing = self.context.get("existing")
            if (
                existing is not None
                and existing.snmp_username == username
                and existing.snmp_password_encrypted
            ):
                # Клиент может не передавать пароль для уже сохранённого
                # логина. Для повторной проверки используем его на backend.
                attrs["snmp_password"] = existing.snmp_password
            else:
                raise serializers.ValidationError(
                    {"snmp_password": [SNMP_PASSWORD_REQUIRED_ERROR]}
                )
            return attrs

        errors = validate_snmp_credentials(username, password, allow_empty=False)
        if errors:
            raise serializers.ValidationError(errors)
        return attrs


class SshAvailabilitySerializer(serializers.Serializer):
    address = serializers.CharField(
        max_length=253,
        trim_whitespace=True,
        allow_blank=False,
        error_messages={
            "required": "Сначала укажите адрес роутера.",
            "null": "Сначала укажите адрес роутера.",
            "blank": "Сначала укажите адрес роутера.",
            "max_length": "Адрес не должен превышать 253 символа.",
        },
    )
    ssh_username = serializers.CharField(
        max_length=64,
        trim_whitespace=True,
        allow_blank=False,
        error_messages={
            "required": SSH_USERNAME_REQUIRED_ERROR,
            "null": SSH_USERNAME_REQUIRED_ERROR,
            "blank": SSH_USERNAME_REQUIRED_ERROR,
            "max_length": SSH_USERNAME_MAX_ERROR,
        },
    )
    ssh_password = serializers.CharField(
        max_length=128,
        trim_whitespace=False,
        allow_blank=True,
        required=False,
        style={"input_type": "password"},
        error_messages={
            "max_length": SSH_PASSWORD_MAX_ERROR,
        },
    )

    def validate_address(self, value: str) -> str:
        normalized = normalize_router_address(value)
        if not normalized:
            raise serializers.ValidationError("Сначала укажите адрес роутера.")
        return normalized

    def validate(self, attrs):
        username = attrs["ssh_username"]
        password = attrs.get("ssh_password", "")
        if not password:
            if any(character.isspace() for character in username):
                raise serializers.ValidationError(
                    {"ssh_username": [SSH_USERNAME_SPACES_ERROR]}
                )
            existing = self.context.get("existing")
            if (
                existing is not None
                and existing.ssh_username == username
                and existing.ssh_password_encrypted
            ):
                # Клиент может не передавать пароль для уже сохранённого
                # логина. Для повторной проверки используем его на backend.
                attrs["ssh_password"] = existing.ssh_password
            else:
                raise serializers.ValidationError(
                    {"ssh_password": [SSH_PASSWORD_REQUIRED_ERROR]}
                )
            return attrs

        errors = validate_ssh_credentials(username, password, allow_empty=False)
        if errors:
            raise serializers.ValidationError(errors)
        return attrs
