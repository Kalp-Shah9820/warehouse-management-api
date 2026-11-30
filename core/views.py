import logging

from django.contrib.auth import get_user_model
from django.db import Error
from django.http import JsonResponse
from django.views.decorators.http import require_safe

from config.exceptions import error_body

logger = logging.getLogger(__name__)


@require_safe  # GET and HEAD only
def health(request):
    """Report whether the app can serve requests.

    This is a plain Django view, so no token is read and a bad one cannot cause a 401.
    Reading the user table shows that the database answers and that migrations have run.
    """
    try:
        get_user_model().objects.exists()
    except Error:
        logger.exception("Health check failed")
        return JsonResponse(error_body("NOT_READY", "The database is not ready."), status=503)
    return JsonResponse({"status": "ok"})
