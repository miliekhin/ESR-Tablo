from __future__ import annotations

import ipaddress
import re
import uuid

from django.conf import settings
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import serializers

from .models import RouterSettings, User
from .sections import SECTION_CHOICES, SECTION_ORDER, normalize_sections

_HOST_LABEL_RE = re.compile(r"^(?!-)[a-z0-9-]{1,63}(?<!-)$")
ROUTER_ADDRESS_ERROR = (
    "Укажите корректное имя хоста или ip-адрес без http://, порта и пути. "
    "Например: 192.168.1.1, 10.0.0.1 или router.local."
)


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

    class Meta:
        model = RouterSettings
        fields = ("address", "updated_at")
        read_only_fields = ("updated_at",)

    def validate_address(self, value: str) -> str:
        return normalize_router_address(value)
