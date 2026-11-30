from django.conf import settings
from django.test.runner import DiscoverRunner


class FastPasswordTestRunner(DiscoverRunner):
    """Use a fast password hasher, only while `manage.py test` is running.

    The real hasher is slow on purpose, which protects stored passwords but made the tests
    take minutes.
    """

    def setup_test_environment(self, **kwargs):
        super().setup_test_environment(**kwargs)
        settings.PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
