from unittest.mock import patch

from django.contrib.auth import authenticate
from django.db import IntegrityError
from django.test import TestCase
from rest_framework.authtoken.models import Token

from accounts.models import User
from accounts.tests.helpers import client_for, create_user, new_password

USERS = "/api/users/"


class UserAdminTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = create_user("boss", "ADMIN")
        cls.worker = create_user("worker", "TECHNICIAN")

    def setUp(self):
        self.client = client_for(self.admin)

    def assert_field_error(self, response, field):
        self.assertEqual(response.status_code, 400, response.data)
        self.assertEqual(response.data["error"]["code"], "VALIDATION_ERROR")
        self.assertEqual(list(response.data["error"]["fields"]), [field])


class ListTests(UserAdminTestCase):
    def test_lists_users_without_passwords(self):
        User.objects.filter(pk=self.worker.pk).update(is_active=False)
        response = self.client.get(USERS)
        self.assertEqual(
            [(user["username"], user["role"], user["is_active"]) for user in response.data],
            [("boss", "ADMIN", True), ("worker", "TECHNICIAN", False)],
        )
        self.assertNotIn("password", response.data[0])


class CreateTests(UserAdminTestCase):
    def create(self, **changes):
        values = {"username": "new_user", "password": new_password(), "role": "AUDITOR"}
        return self.client.post(USERS, {**values, **changes})

    def test_created_user_can_log_in(self):
        for role in ("AUDITOR", "TECHNICIAN"):
            with self.subTest(role=role):
                password = new_password()
                response = self.create(username=f"new_{role}", password=password, role=role)
                self.assertEqual(response.status_code, 201)
                self.assertEqual(response.data["role"], role)
                self.assertNotIn("password", response.data)
                login = {"username": f"new_{role}", "password": password}
                response = client_for().post("/api/auth/login/", login)
                self.assertEqual(response.status_code, 200)

    def test_new_user_has_no_admin_flags_even_if_sent(self):
        self.create(is_staff=True, is_superuser=True)
        user = User.objects.get(username="new_user")
        self.assertFalse(user.is_staff or user.is_superuser)

    def test_admin_and_unknown_roles_refused(self):
        for role in ("ADMIN", "BOSS", "auditor", ""):
            with self.subTest(role=role):
                self.assert_field_error(self.create(role=role), "role")
        self.assertEqual(User.objects.count(), 2)

    def test_username_taken_ignoring_case(self):
        self.assert_field_error(self.create(username="WORKER"), "username")

    def test_taken_username_reported_together_with_other_errors(self):
        response = self.create(username="WORKER", role="BOSS")
        self.assertEqual(set(response.data["error"]["fields"]), {"username", "role"})

    def test_invalid_usernames(self):
        for username in ("", "two words", "josé", "x" * 151):
            with self.subTest(username=username):
                self.assert_field_error(self.create(username=username), "username")

    def test_username_taken_at_the_same_moment(self):
        with patch.object(User.objects, "create_user", side_effect=IntegrityError):
            self.assert_field_error(self.create(), "username")

    def test_weak_passwords_refused(self):
        # The message shows which rule refused it, so each rule is really tested.
        weak = [
            ("xK9-qLz7_Wb", "at least 12 characters"),
            ("839201758264", "entirely numeric"),
            ("123456789qwerty", "too common"),
            ("warehouse_worker1", "too similar to the username"),
            ("x1" * 65, "no more than 128 characters"),
        ]
        for password, message in weak:
            with self.subTest(message):
                response = self.create(username="warehouse_worker", password=password)
                self.assert_field_error(response, "password")
                self.assertIn(message, str(response.data["error"]["fields"]["password"]))
        self.assertEqual(User.objects.count(), 2)

    def test_twelve_characters_accepted(self):
        self.assertEqual(self.create(password="xK9-qLz7_Wb4").status_code, 201)

    def test_missing_fields(self):
        response = self.client.post(USERS, {})
        self.assertEqual(
            set(response.data["error"]["fields"]), {"username", "password", "role"}
        )


class UpdateTests(UserAdminTestCase):
    def update(self, user, **changes):
        return self.client.patch(f"{USERS}{user.pk}/", changes)

    def test_change_role(self):
        response = self.update(self.worker, role="AUDITOR")
        self.assertEqual((response.status_code, response.data["role"]), (200, "AUDITOR"))

    def test_role_change_applies_to_the_current_session(self):
        worker = client_for(self.worker)
        self.update(self.worker, role="AUDITOR")
        self.assertEqual(worker.get("/api/auth/me/").data["role"], "AUDITOR")

    def test_deactivate_and_reactivate(self):
        worker = client_for(self.worker)
        response = self.update(self.worker, is_active=False)
        self.assertEqual((response.status_code, response.data["is_active"]), (200, False))
        self.assertEqual(worker.get("/api/auth/me/").status_code, 401)

        self.assertTrue(self.update(self.worker, is_active=True).data["is_active"])
        # The old token is gone for good: the user has to sign in again.
        self.assertEqual(worker.get("/api/auth/me/").status_code, 401)

    def test_admin_role_cannot_be_assigned(self):
        self.assert_field_error(self.update(self.worker, role="ADMIN"), "role")

    def test_null_refused(self):
        self.assert_field_error(self.update(self.worker, is_active=None), "is_active")

    def test_other_fields_ignored(self):
        self.update(self.worker, username="renamed", is_superuser=True, password="x")
        after = User.objects.get(pk=self.worker.pk)
        self.assertEqual(after.username, "worker")
        self.assertFalse(after.is_superuser)
        self.assertEqual(after.password, self.worker.password)

    def test_demoted_admin_loses_admin_flags(self):
        other = User.objects.create_superuser("other_boss", password=new_password())
        self.assertEqual(self.update(other, role="AUDITOR").status_code, 200)
        other.refresh_from_db()
        self.assertEqual(other.role, "AUDITOR")
        self.assertFalse(other.is_staff or other.is_superuser)

    def test_cannot_lock_yourself_out(self):
        attempts = [
            {"is_active": False},
            {"role": "AUDITOR"},
            {"role": "TECHNICIAN", "is_active": True},
        ]
        for changes in attempts:
            with self.subTest(changes):
                response = self.update(self.admin, **changes)
                self.assertEqual(response.status_code, 400)
                self.assertEqual(response.data["error"]["code"], "SELF_LOCKOUT")
        self.admin.refresh_from_db()
        self.assertEqual((self.admin.role, self.admin.is_active), ("ADMIN", True))
        self.assertEqual(self.client.get("/api/auth/me/").status_code, 200)

    def test_unknown_user(self):
        response = self.client.patch(f"{USERS}999999/", {"is_active": False})
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.data["error"]["code"], "NOT_FOUND")


class SetPasswordTests(UserAdminTestCase):
    def set_password(self, user, password):
        return self.client.post(f"{USERS}{user.pk}/set-password/", {"password": password})

    def test_replaces_the_password_and_ends_the_session(self):
        worker = client_for(self.worker)
        password = new_password()
        self.assertEqual(self.set_password(self.worker, password).status_code, 204)
        self.assertEqual(authenticate(username="worker", password=password), self.worker)
        self.assertEqual(worker.get("/api/auth/me/").status_code, 401)
        # Only that user was signed out.
        self.assertEqual(self.client.get("/api/auth/me/").status_code, 200)

    def test_weak_password_changes_nothing(self):
        token = Token.objects.create(user=self.worker)
        hash_before = self.worker.password
        # The last one is too similar to this user's name.
        User.objects.filter(pk=self.worker.pk).update(username="warehouse_worker")
        for password in ("short", "839201758264", "123456789qwerty", "warehouse_worker1"):
            with self.subTest(password):
                self.assert_field_error(self.set_password(self.worker, password), "password")
        self.worker.refresh_from_db()
        self.assertEqual(self.worker.password, hash_before)
        self.assertTrue(Token.objects.filter(pk=token.pk).exists())

    def test_spaces_are_part_of_the_password(self):
        password = f" {new_password()} "
        self.set_password(self.worker, password)
        self.worker.refresh_from_db()
        self.assertTrue(self.worker.check_password(password))

    def test_does_not_reactivate(self):
        User.objects.filter(pk=self.worker.pk).update(is_active=False)
        self.set_password(self.worker, new_password())
        self.worker.refresh_from_db()
        self.assertFalse(self.worker.is_active)

    def test_unknown_user(self):
        response = self.client.post(f"{USERS}999999/set-password/", {"password": new_password()})
        self.assertEqual(response.status_code, 404)
