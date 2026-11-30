"""Account errors. default_code becomes the "code" in the response (see config/exceptions.py)."""
from rest_framework import status
from rest_framework.exceptions import APIException


class InvalidCredentials(APIException):
    # Not 401: the UI treats every 401 as an ended session and leaves the login page.
    status_code = status.HTTP_400_BAD_REQUEST
    default_code = "invalid_credentials"
    # The same for every cause, so it does not reveal which usernames exist.
    default_detail = "Incorrect username or password."


class SelfLockout(APIException):
    status_code = status.HTTP_400_BAD_REQUEST
    default_code = "self_lockout"
    default_detail = "You cannot deactivate your own account or change your own role."
