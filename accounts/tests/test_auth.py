from django.test import TestCase
from rest_framework.authtoken.models import Token

from accounts.models import User
from accounts.tests.helpers import client_for, create_user, new_password

LOGIN = "/api/auth/login/"
LOGOUT = "/api/auth/logout/"
ME = "/api/auth/me/"


class LoginTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.password = new_password()
        cls.user = create_user("maria", "TECHNICIAN", cls.password)

    def login(self, username="maria", password=None, client=None):
        body = {"username": username, "password": password or self.password}
        return (client or client_for()).post(LOGIN, body)

    def test_returns_a_working_token_and_the_user(self):
        response = self.login()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["user"]["username"], "maria")
        self.assertEqual(response.data["user"]["role"], "TECHNICIAN")
        client = client_for()
        client.credentials(HTTP_AUTHORIZATION=f"Token {response.data['token']}")
        self.assertEqual(client.get(ME).data["username"], "maria")

    def test_response_has_no_password(self):
        self.assertEqual(
            set(self.login().data["user"]),
            {"id", "username", "role", "is_active", "date_joined", "last_login"},
        )

    def test_username_case_and_spaces_ignored(self):
        self.assertEqual(self.login(username=" MARIA ").status_code, 200)

    def test_records_last_login(self):
        self.login()
        self.user.refresh_from_db()
        self.assertIsNotNone(self.user.last_login)

    def test_same_answer_for_every_failure(self):
        User.objects.filter(pk=create_user("gone", "AUDITOR", self.password).pk).update(
            is_active=False
        )
        responses = {
            "wrong password": self.login(password=new_password()),
            "unknown user": self.login(username="nobody"),
            "inactive user": self.login(username="gone"),
        }
        for name, response in responses.items():
            with self.subTest(name):
                self.assertEqual(response.status_code, 400)
                self.assertEqual(
                    response.data,
                    {
                        "error": {
                            "code": "INVALID_CREDENTIALS",
                            "message": "Incorrect username or password.",
                            "fields": {},
                        }
                    },
                )

    def test_password_spaces_count(self):
        self.assertEqual(self.login(password=f" {self.password}").status_code, 400)

    def test_missing_fields(self):
        response = client_for().post(LOGIN, {})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.data["error"]["code"], "VALIDATION_ERROR")
        self.assertEqual(set(response.data["error"]["fields"]), {"username", "password"})

    def test_old_token_does_not_block_login(self):
        client = client_for()
        client.credentials(HTTP_AUTHORIZATION="Token no-longer-valid")
        self.assertEqual(self.login(client=client).status_code, 200)

    def test_form_data_refused(self):
        response = client_for().post(LOGIN, "username=maria", content_type="text/plain")
        self.assertEqual(response.status_code, 415)
        self.assertEqual(response.data["error"]["code"], "UNSUPPORTED_MEDIA_TYPE")


class SessionTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = create_user("maria", "AUDITOR")

    def test_logout_deletes_the_token(self):
        client = client_for(self.user)
        self.assertEqual(client.post(LOGOUT).status_code, 204)
        self.assertFalse(Token.objects.filter(user=self.user).exists())
        response = client.get(ME)
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.data["error"]["code"], "NOT_AUTHENTICATED")

    def test_logout_does_not_affect_other_users(self):
        other = client_for(create_user("other", "AUDITOR"))
        client_for(self.user).post(LOGOUT)
        self.assertEqual(other.get(ME).status_code, 200)

    def test_inactive_user_token_refused(self):
        # Also covers a user deactivated some other way, with the token still stored.
        client = client_for(self.user)
        User.objects.filter(pk=self.user.pk).update(is_active=False)
        self.assertEqual(client.get(ME).status_code, 401)
