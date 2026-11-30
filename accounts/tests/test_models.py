import secrets

from django.contrib.auth import authenticate, get_user_model
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase

User = get_user_model()


class UserModelTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        # Generated on each run, so no password is written in the code.
        cls.password = secrets.token_urlsafe(15)
        cls.user = User.objects.create_user("Maria", password=cls.password)

    def test_default_role_is_read_only(self):
        self.assertEqual(self.user.role, User.Role.AUDITOR)

    def test_superuser_gets_admin_role(self):
        admin = User.objects.create_superuser("boss", password=self.password)
        self.assertEqual(admin.role, User.Role.ADMIN)

    def test_database_rejects_username_differing_only_by_case(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            User.objects.create_user("mARIA", password=self.password)

    def test_validation_reports_username_differing_only_by_case(self):
        with self.assertRaisesMessage(ValidationError, "A user with that username already exists."):
            User(username="mARIA", password="unused").full_clean()

    def test_login_ignores_username_case(self):
        self.assertEqual(authenticate(username="mARIA", password=self.password), self.user)

    def test_login_rejects_inactive_user(self):
        User.objects.filter(pk=self.user.pk).update(is_active=False)
        self.assertIsNone(authenticate(username="Maria", password=self.password))
