import secrets

from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from accounts.models import User

ROLES = ("ADMIN", "AUDITOR", "TECHNICIAN")


def new_password():
    """A random password, so none is written in the code."""
    return secrets.token_urlsafe(15)


def create_user(username, role, password=None):
    return User.objects.create_user(username, password=password or new_password(), role=role)


def client_for(user=None):
    """An API client signed in with the user's token, or anonymous without a user."""
    client = APIClient()
    if user:
        token, _ = Token.objects.get_or_create(user=user)
        client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")
    return client
