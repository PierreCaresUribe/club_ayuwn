import uuid

from django.conf import settings
from django.contrib.auth.models import AbstractUser
from django.db import models
from django.db.models.functions import Lower


class UserRole(models.TextChoices):
    SUPER_ADMIN = "super_admin", "Súper Administrador"
    TEACHER = "teacher", "Docente"
    GUARDIAN = "guardian", "Apoderado"


class User(AbstractUser):
    role = models.CharField(
        max_length=11,
        choices=UserRole.choices,
        blank=True,
        default="",
        editable=False,
    )

    class Meta(AbstractUser.Meta):
        constraints = [
            models.UniqueConstraint(
                Lower("username"), name="accounts_user_username_ci_unique",
            ),
            models.CheckConstraint(
                condition=models.Q(role__in=["", *UserRole.values]),
                name="accounts_user_valid_role",
            ),
        ]


class AuthSession(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    revoked_at = models.DateTimeField(null=True, blank=True)


class RoleChange(models.Model):
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="role_changes_made",
    )
    target = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="role_changes_received",
    )
    previous_role = models.CharField(max_length=11, choices=UserRole.choices, blank=True)
    new_role = models.CharField(max_length=11, choices=UserRole.choices)
    created_at = models.DateTimeField(auto_now_add=True)


class AccountAccessChange(models.Model):
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT,
        related_name="account_access_changes_made",
    )
    target = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT,
        related_name="account_access_changes_received",
    )
    previous_active = models.BooleanField()
    new_active = models.BooleanField()
    created_at = models.DateTimeField(auto_now_add=True)


class AccountRegistration(models.Model):
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT,
        related_name="account_registrations_made",
    )
    target = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT,
        related_name="account_registration",
    )
    request_id = models.UUIDField()
    payload = models.JSONField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["actor", "request_id"],
                name="accounts_unique_registration_request",
            ),
        ]
