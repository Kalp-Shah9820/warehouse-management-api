"""Gives every API error the same shape: {"error": {"code", "message", "fields"}}."""
from django.core.exceptions import PermissionDenied as DjangoPermissionDenied
from django.http import Http404, JsonResponse
from rest_framework import exceptions
from rest_framework.views import exception_handler


def error_body(code, message, fields=None):
    return {"error": {"code": code, "message": message, "fields": fields or {}}}


def api_exception_handler(exc, context):
    """Replace the body of DRF's error responses, keeping their status and headers."""
    response = exception_handler(exc, context)
    if response is None:
        # Not an expected API error: let Django log it and return a 500.
        return None

    # DRF answers for these two Django exceptions but does not convert them for us.
    if isinstance(exc, Http404):
        exc = exceptions.NotFound()
    elif isinstance(exc, DjangoPermissionDenied):
        exc = exceptions.PermissionDenied()

    if isinstance(exc, exceptions.ValidationError):
        # A ValidationError holds either {field: [messages]} or a plain list of messages.
        fields = exc.detail if isinstance(exc.detail, dict) else {"non_field_errors": exc.detail}
        response.data = error_body("VALIDATION_ERROR", "Some fields are not valid.", fields)
    elif isinstance(exc, exceptions.ParseError):
        response.data = error_body("VALIDATION_ERROR", "The request body is not valid JSON.")
    elif isinstance(exc, (exceptions.NotAuthenticated, exceptions.AuthenticationFailed)):
        response.data = error_body("NOT_AUTHENTICATED", str(exc.detail))
    else:
        # For example "permission_denied" becomes PERMISSION_DENIED. Our stock errors also say
        # which input caused them.
        fields = getattr(exc, "fields", None)
        response.data = error_body(exc.default_code.upper(), str(exc.detail), fields)
    return response


# The views below answer errors raised outside DRF, such as an unknown URL.
# They are registered in config/urls.py.


def bad_request(request, exception):
    return JsonResponse(error_body("BAD_REQUEST", "Bad request."), status=400)


def not_found(request, exception):
    return JsonResponse(error_body("NOT_FOUND", "Not found."), status=404)


def server_error(request):
    return JsonResponse(error_body("SERVER_ERROR", "Something went wrong."), status=500)
