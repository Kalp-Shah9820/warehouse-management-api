import json
import os
import secrets
import subprocess
import sys
from unittest.mock import patch

from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.test import SimpleTestCase, override_settings
from rest_framework import exceptions, serializers
from rest_framework.response import Response
from rest_framework.test import APIRequestFactory
from rest_framework.views import APIView

from config.env import env_bool, env_list, env_str


class EnvTests(SimpleTestCase):
    def test_list_strips_spaces_and_trailing_slashes(self):
        with patch.dict(os.environ, {"X": " https://a.example/ ,, https://b.example "}):
            self.assertEqual(env_list("X"), ["https://a.example", "https://b.example"])

    def test_empty_counts_as_missing(self):
        with patch.dict(os.environ, {"X": " "}):
            self.assertEqual(env_str("X", "default"), "default")
            self.assertEqual(env_list("X"), [])
            self.assertTrue(env_bool("X", default=True))

    def test_bool(self):
        for value, expected in [("true", True), ("1", True), ("False", False), ("0", False)]:
            with self.subTest(value=value), patch.dict(os.environ, {"X": value}):
                self.assertEqual(env_bool("X"), expected)


# Prints the settings under test, so each case can check what a real start would use.
PRINT_SETTINGS = """
import json
from config import settings as s
print(json.dumps({"db": {**s.DATABASES["default"], "PASSWORD": ""}, "debug": s.DEBUG,
                  "hosts": s.ALLOWED_HOSTS, "cors": s.CORS_ALLOWED_ORIGINS,
                  "hsts": getattr(s, "SECURE_HSTS_SECONDS", 0)}))
"""


class SettingsTests(SimpleTestCase):
    """Load the settings in a new process, because they are read once at import."""

    VARIABLES = [
        "DATABASE_URL",
        "SQLITE_PATH",
        "DJANGO_SECRET_KEY",
        "DJANGO_DEBUG",
        "DJANGO_ALLOWED_HOSTS",
        "CORS_ALLOWED_ORIGINS",
        "CSRF_TRUSTED_ORIGINS",
    ]

    def load(self, **variables):
        env = {k: v for k, v in os.environ.items() if k not in self.VARIABLES}
        return subprocess.run(
            [sys.executable, "-c", PRINT_SETTINGS],
            cwd=settings.BASE_DIR,
            env={**env, **variables},
            capture_output=True,
            text=True,
        )

    def load_ok(self, **variables):
        result = self.load(**variables)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_local_defaults(self):
        result = self.load()
        self.assertIn("local-only development key", result.stderr)
        data = json.loads(result.stdout)
        self.assertFalse(data["debug"])
        self.assertEqual(data["hosts"], ["127.0.0.1", "localhost"])
        self.assertEqual(data["db"]["ENGINE"], "django.db.backends.sqlite3")
        self.assertTrue(data["db"]["NAME"].endswith("db.sqlite3"))
        self.assertEqual(data["hsts"], 0)

    def test_sqlite_path(self):
        data = self.load_ok(SQLITE_PATH="custom.sqlite3")
        self.assertEqual(data["db"]["NAME"], "custom.sqlite3")

    def test_database_url_requires_secret_key(self):
        result = self.load(DATABASE_URL="postgresql://u@db.example/wms")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("DJANGO_SECRET_KEY must be set", result.stderr)

    def test_hosted_postgres(self):
        data = self.load_ok(DATABASE_URL="postgresql://u@db.example/wms", DJANGO_SECRET_KEY="x")
        self.assertEqual(data["db"]["ENGINE"], "django.db.backends.postgresql")
        self.assertEqual(data["db"]["CONN_MAX_AGE"], 60)
        self.assertTrue(data["db"]["CONN_HEALTH_CHECKS"])
        self.assertEqual(data["db"]["OPTIONS"]["sslmode"], "require")
        self.assertEqual(data["cors"], [])
        self.assertEqual(data["hsts"], 30 * 24 * 60 * 60)

    def test_url_options_are_passed_to_postgres(self):
        data = self.load_ok(
            DATABASE_URL="postgresql://u@db.example/wms?sslmode=require&channel_binding=require",
            DJANGO_SECRET_KEY="x",
        )
        self.assertEqual(
            data["db"]["OPTIONS"], {"sslmode": "require", "channel_binding": "require"}
        )

    def test_hosted_settings_pass_djangos_deployment_check(self):
        env = {k: v for k, v in os.environ.items() if k not in self.VARIABLES}
        hosted = {
            "DATABASE_URL": "postgresql://u@db.example/wms",
            "DJANGO_SECRET_KEY": secrets.token_urlsafe(50),
        }
        result = subprocess.run(
            [sys.executable, "manage.py", "check", "--deploy", "--fail-level", "WARNING"],
            cwd=settings.BASE_DIR,
            env={**env, **hosted},
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_local_postgres_does_not_require_ssl(self):
        data = self.load_ok(DATABASE_URL="postgresql://u@localhost/wms", DJANGO_SECRET_KEY="x")
        self.assertNotIn("sslmode", data["db"].get("OPTIONS", {}))

    def test_stricter_sslmode_is_kept(self):
        data = self.load_ok(
            DATABASE_URL="postgresql://u@db.example/wms?sslmode=verify-full",
            DJANGO_SECRET_KEY="x",
        )
        self.assertEqual(data["db"]["OPTIONS"]["sslmode"], "verify-full")

    def test_other_database_url_rejected(self):
        result = self.load(DATABASE_URL="sqlite:///x.db", DJANGO_SECRET_KEY="x")
        self.assertIn("must be a postgres://", result.stderr)


class SampleSerializer(serializers.Serializer):
    quantity = serializers.IntegerField(min_value=1)


class ExceptionHandlerTests(SimpleTestCase):
    def call(self, error=None, body="{}"):
        """Run a small public view through DRF and return its response."""

        class View(APIView):
            authentication_classes = []
            permission_classes = []

            def post(self, request):
                if error:
                    raise error
                SampleSerializer(data=request.data).is_valid(raise_exception=True)
                return Response({})

        request = APIRequestFactory().post("/", body, content_type="application/json")
        return View.as_view()(request)

    def test_status_and_code(self):
        cases = [
            (exceptions.PermissionDenied(), 403, "PERMISSION_DENIED"),
            (PermissionDenied(), 403, "PERMISSION_DENIED"),
            (exceptions.NotFound(), 404, "NOT_FOUND"),
            (Http404(), 404, "NOT_FOUND"),
            (exceptions.MethodNotAllowed("PUT"), 405, "METHOD_NOT_ALLOWED"),
        ]
        for error, status, code in cases:
            with self.subTest(code=code, error=type(error)):
                response = self.call(error)
                self.assertEqual(response.status_code, status)
                self.assertEqual(response.data["error"]["code"], code)
                self.assertEqual(response.data["error"]["fields"], {})

    def test_field_errors(self):
        response = self.call(body='{"quantity": 0}')
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.data["error"]["code"], "VALIDATION_ERROR")
        self.assertEqual(list(response.data["error"]["fields"]), ["quantity"])

    def test_list_of_messages(self):
        response = self.call(exceptions.ValidationError(["Wrong."]))
        self.assertEqual(response.data["error"]["fields"], {"non_field_errors": ["Wrong."]})

    def test_malformed_json(self):
        response = self.call(body="{")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.data["error"]["code"], "VALIDATION_ERROR")

    def test_unexpected_error_is_not_hidden(self):
        with self.assertRaises(ZeroDivisionError):
            self.call(ZeroDivisionError())

    def test_unknown_url_returns_json(self):
        response = self.client.get("/no-such-page/")
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()["error"]["code"], "NOT_FOUND")

    def test_missing_token_is_401(self):
        class Private(APIView):
            def get(self, request):
                return Response({})

        response = Private.as_view()(APIRequestFactory().get("/"))
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.data["error"]["code"], "NOT_AUTHENTICATED")
        self.assertEqual(response["WWW-Authenticate"], "Token")

    @override_settings(CORS_ALLOWED_ORIGINS=["https://ui.example"])
    def test_cors_allows_only_listed_origins(self):
        for origin, allowed in [("https://ui.example", True), ("https://evil.example", False)]:
            with self.subTest(origin=origin):
                response = self.client.get("/no-such-page/", headers={"Origin": origin})
                self.assertEqual("Access-Control-Allow-Origin" in response, allowed)
