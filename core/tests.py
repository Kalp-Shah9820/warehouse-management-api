from unittest.mock import patch

from django.db import OperationalError
from django.test import TestCase


class HealthTests(TestCase):
    def test_ok_without_authentication(self):
        response = self.client.get("/health/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "ok"})

    def test_invalid_token_is_ignored(self):
        response = self.client.get("/health/", headers={"Authorization": "Token not-a-token"})
        self.assertEqual(response.status_code, 200)

    def test_post_not_allowed(self):
        self.assertEqual(self.client.post("/health/").status_code, 405)

    def test_503_when_database_fails(self):
        with (
            patch("core.views.get_user_model", side_effect=OperationalError("down")),
            self.assertLogs("core.views", level="ERROR"),
        ):
            response = self.client.get("/health/")
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["error"]["code"], "NOT_READY")
