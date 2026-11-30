from rest_framework.permissions import BasePermission

from accounts.models import User


class HasRole(BasePermission):
    """Allow signed-in users whose role is in allowed_roles.

    Without a valid token request.user is anonymous and has no role. DRF then answers 401
    instead of 403.
    """

    allowed_roles = ()

    def has_permission(self, request, view):
        return getattr(request.user, "role", None) in self.allowed_roles


class IsAdmin(HasRole):
    allowed_roles = (User.Role.ADMIN,)


class IsAuditorOrAdmin(HasRole):
    allowed_roles = (User.Role.AUDITOR, User.Role.ADMIN)


class IsTechnicianOrAdmin(HasRole):
    allowed_roles = (User.Role.TECHNICIAN, User.Role.ADMIN)
