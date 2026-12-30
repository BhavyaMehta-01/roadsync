"""Custom authentication backend enforcing active department status."""
from django.contrib.auth import get_user_model
from django.contrib.auth.backends import ModelBackend

UserModel = get_user_model()


class RoadSyncAuthBackend(ModelBackend):
    """Authenticate users while requiring an active department for DEPARTMENT users."""

    def user_can_authenticate(self, user) -> bool:
        if not super().user_can_authenticate(user):
            return False
        if getattr(user, "role", None) == UserModel.Role.DEPARTMENT:
            return bool(
                user.department_id and user.department and user.department.is_active
            )
        return True

    def get_user(self, user_id):
        try:
            user = UserModel._default_manager.select_related("department").get(
                pk=user_id
            )
        except UserModel.DoesNotExist:
            return None
        return user if self.user_can_authenticate(user) else None
