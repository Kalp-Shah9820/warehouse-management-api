"""Who may call what. Every endpoint must have a row here."""
from django.contrib.auth.models import AnonymousUser
from django.test import SimpleTestCase, TestCase
from django.urls import URLPattern, get_resolver
from rest_framework.test import APIRequestFactory

from accounts.models import User
from accounts.permissions import IsAdmin, IsAuditorOrAdmin, IsTechnicianOrAdmin
from accounts.tests.helpers import ROLES, client_for, create_user

EVERYONE = set(ROLES)
ADMIN = {"ADMIN"}

# (method, URL, roles allowed)
MATRIX = [
    ("post", "/api/auth/logout/", EVERYONE),
    ("get", "/api/auth/me/", EVERYONE),
    ("get", "/api/users/", ADMIN),
    ("post", "/api/users/", ADMIN),
    ("patch", "/api/users/{id}/", ADMIN),
    ("post", "/api/users/{id}/set-password/", ADMIN),
]
PUBLIC = ["/health/", "/api/auth/login/"]


class PermissionMatrixTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.users = {role: create_user(f"user_{role}", role) for role in ROLES}
        cls.target = create_user("target", "AUDITOR")

    def call(self, client, method, url):
        # The empty body may be refused with 400, but only after the permission check.
        return getattr(client, method)(url.format(id=self.target.pk), {})

    def test_each_role(self):
        for method, url, allowed in MATRIX:
            for role, user in self.users.items():
                with self.subTest(f"{method.upper()} {url} as {role}"):
                    response = self.call(client_for(user), method, url)
                    if role in allowed:
                        self.assertNotIn(response.status_code, (401, 403, 404, 405))
                    else:
                        self.assertEqual(response.status_code, 403)
                        self.assertEqual(response.data["error"]["code"], "PERMISSION_DENIED")

    def test_without_a_token(self):
        for method, url, _ in MATRIX:
            with self.subTest(f"{method.upper()} {url}"):
                response = self.call(client_for(), method, url)
                self.assertEqual(response.status_code, 401)
                self.assertEqual(response.data["error"]["code"], "NOT_AUTHENTICATED")

    def test_with_an_invalid_token(self):
        client = client_for()
        client.credentials(HTTP_AUTHORIZATION="Token not-a-real-token")
        for method, url, _ in MATRIX:
            with self.subTest(f"{method.upper()} {url}"):
                self.assertEqual(self.call(client, method, url).status_code, 401)

    def test_refused_request_changes_nothing(self):
        body = {"is_active": False}
        for role in ("AUDITOR", "TECHNICIAN"):
            client_for(self.users[role]).patch(f"/api/users/{self.target.pk}/", body)
        self.target.refresh_from_db()
        self.assertTrue(self.target.is_active)

    def test_role_is_checked_before_the_record_exists(self):
        # A technician must not learn which user ids exist.
        response = client_for(self.users["TECHNICIAN"]).patch("/api/users/999999/", {})
        self.assertEqual(response.status_code, 403)

    def test_superuser_flag_alone_grants_nothing(self):
        # Only the role counts, not Django's own admin flags.
        user = User.objects.create_user("odd", role="TECHNICIAN", is_superuser=True, is_staff=True)
        self.assertEqual(client_for(user).get("/api/users/").status_code, 403)


class MatrixIsCompleteTests(SimpleTestCase):
    def urls(self, patterns=None, prefix="/"):
        for pattern in patterns or get_resolver().url_patterns:
            url = prefix + str(pattern.pattern)
            if isinstance(pattern, URLPattern):
                yield url.replace("<int:pk>", "{id}"), pattern.callback
            else:
                yield from self.urls(pattern.url_patterns, url)

    def test_every_endpoint_and_method_is_listed(self):
        listed = {(method, url) for method, url, _ in MATRIX}
        for url, callback in self.urls():
            if url in PUBLIC:
                continue
            for method in ("get", "post", "put", "patch", "delete"):
                if hasattr(callback.view_class, method):
                    with self.subTest(f"{method.upper()} {url}"):
                        self.assertIn((method, url), listed)


class PermissionClassTests(SimpleTestCase):
    def test_roles(self):
        cases = [
            (IsAdmin, {"ADMIN"}),
            (IsAuditorOrAdmin, {"ADMIN", "AUDITOR"}),
            (IsTechnicianOrAdmin, {"ADMIN", "TECHNICIAN"}),
        ]
        users = [*(User(role=role) for role in ROLES), AnonymousUser()]
        for permission, allowed in cases:
            for user in users:
                role = getattr(user, "role", "anonymous")
                with self.subTest(f"{permission.__name__} as {role}"):
                    request = APIRequestFactory().get("/")
                    request.user = user
                    self.assertEqual(
                        permission().has_permission(request, None), role in allowed
                    )
