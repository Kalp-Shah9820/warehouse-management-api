from django.contrib.auth.password_validation import validate_password
from django.contrib.auth.validators import ASCIIUsernameValidator
from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import serializers
from rest_framework.validators import UniqueValidator

from accounts.models import User

# ADMIN is left out on purpose: admins are only created from the command line.
ASSIGNABLE_ROLES = [
    (User.Role.AUDITOR.value, User.Role.AUDITOR.label),
    (User.Role.TECHNICIAN.value, User.Role.TECHNICIAN.label),
]


def check_password_rules(password, user):
    """Run Django's password validators and report problems on the password field."""
    try:
        validate_password(password, user)
    except DjangoValidationError as error:
        raise serializers.ValidationError({"password": error.messages}) from error


class PasswordField(serializers.CharField):
    """A password is never returned, and spaces at its ends are part of it."""

    def __init__(self, **kwargs):
        super().__init__(write_only=True, trim_whitespace=False, max_length=128, **kwargs)


class LoginSerializer(serializers.Serializer):
    username = serializers.CharField(max_length=150)
    password = PasswordField()


class UserSerializer(serializers.ModelSerializer):
    """How a user is shown in responses."""

    class Meta:
        model = User
        fields = ["id", "username", "role", "is_active", "date_joined", "last_login"]
        read_only_fields = fields


class UserCreateSerializer(serializers.Serializer):
    username = serializers.CharField(
        max_length=150,
        validators=[
            # ASCII only: SQLite compares other letters (É, é) by case, Postgres does not.
            ASCIIUsernameValidator(),
            UniqueValidator(
                queryset=User.objects.all(),
                lookup="iexact",
                message="A user with that username already exists.",
            ),
        ],
    )
    password = PasswordField()
    role = serializers.ChoiceField(choices=ASSIGNABLE_ROLES)

    def validate(self, attrs):
        # The unsaved user lets the validators reject a password similar to the username.
        check_password_rules(attrs["password"], User(username=attrs["username"]))
        return attrs


class UserUpdateSerializer(serializers.Serializer):
    role = serializers.ChoiceField(choices=ASSIGNABLE_ROLES, required=False)
    is_active = serializers.BooleanField(required=False)


class SetPasswordSerializer(serializers.Serializer):
    """Needs the user whose password is changing in context["user"]."""

    password = PasswordField()

    def validate(self, attrs):
        check_password_rules(attrs["password"], self.context["user"])
        return attrs
