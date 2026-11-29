import uuid
from datetime import timedelta

from django.conf import settings
from django.contrib.auth.models import AbstractUser
from django.db import models
from django.db.models.functions import Lower

from .activation_codes import activation_attempt_limit, activation_expires_at
from .device_models import DeviceChallenge, NotificationDevice  # noqa: F401
from .contact_models import AccountContactChange  # noqa: F401
from .security_models import AccessDenialEvent  # noqa: F401


class UserRole(models.TextChoices):
    SUPER_ADMIN = "super_admin", "Súper Administrador"
    TEACHER = "teacher", "Docente"
    GUARDIAN = "guardian", "Apoderado"
    STUDENT = "student", "Alumna"


class User(AbstractUser):
    contact_phone = models.CharField(max_length=16, blank=True, default='', db_default='')
    contact_address = models.CharField(max_length=250, blank=True, default='', db_default='')
    run = models.CharField(max_length=10, null=True, blank=True)
    contact_revision = models.PositiveIntegerField(default=0, db_default=0)
    role = models.CharField(
        max_length=11,
        choices=UserRole.choices,
        blank=True,
        default="",
        editable=False,
    )

    class Meta(AbstractUser.Meta):
        constraints = [
            models.CheckConstraint(condition=models.Q(contact_phone='') | models.Q(
                role__in=['guardian', 'teacher'], contact_phone__regex=r'^\+[1-9][0-9]{6,14}$'), name='accounts_contact_phone'),
            models.CheckConstraint(condition=models.Q(run__isnull=True) | models.Q(
                run__regex=r'^[1-9][0-9]{0,7}-[0-9K]$'), name='accounts_run_canonical'),
            # A person may hold separate teacher and guardian accounts.
            models.UniqueConstraint(fields=['role', 'run'], condition=models.Q(run__isnull=False),
                                    name='accounts_role_run_unique'),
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


class AccountActivation(models.Model):
    """Estado privado del código; cambios operativos mediante activation_service.

    «Sin cerrar» significa no consumido ni revocado, aunque haya caducado o
    agotado intentos. Al reemitir, el servicio debe revocar el anterior primero.
    No se guarda el código en claro ni se cambia aquí el estado de la cuenta.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT,
        related_name="activation_codes", editable=False,
    )
    issued_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT,
        related_name="activation_codes_issued", editable=False,
    )
    code_hash = models.CharField(max_length=255, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField(default=activation_expires_at, editable=False)
    failed_attempts = models.PositiveSmallIntegerField(default=0, editable=False)
    max_attempts = models.PositiveSmallIntegerField(default=activation_attempt_limit, editable=False)
    consumed_at = models.DateTimeField(null=True, blank=True, editable=False)
    revoked_at = models.DateTimeField(null=True, blank=True, editable=False)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["user"],
                condition=models.Q(consumed_at__isnull=True, revoked_at__isnull=True),
                name="accounts_activation_one_unclosed",
            ),
            models.CheckConstraint(
                condition=models.Q(code_hash__startswith="argon2$argon2id$"),
                name="accounts_activation_hash_argon2id",
            ),
            models.CheckConstraint(
                condition=models.Q(max_attempts__gte=1),
                name="accounts_activation_positive_limit",
            ),
            models.CheckConstraint(
                condition=models.Q(failed_attempts__lte=models.F("max_attempts")),
                name="accounts_activation_attempts_bound",
            ),
            models.CheckConstraint(
                condition=models.Q(expires_at__gt=models.F("created_at")),
                name="accounts_activation_expiry_order",
            ),
            models.CheckConstraint(
                condition=models.Q(consumed_at__isnull=True) | models.Q(revoked_at__isnull=True),
                name="accounts_activation_terminal_state",
            ),
            models.CheckConstraint(
                condition=models.Q(consumed_at__isnull=True) | (
                    models.Q(consumed_at__gte=models.F("created_at"))
                    & models.Q(consumed_at__lt=models.F("expires_at"))
                    & models.Q(failed_attempts__lt=models.F("max_attempts"))
                ),
                name="accounts_activation_valid_consumption",
            ),
            models.CheckConstraint(
                condition=models.Q(revoked_at__isnull=True)
                | models.Q(revoked_at__gte=models.F("created_at")),
                name="accounts_activation_revocation_order",
            ),
        ]


class PasswordRecovery(models.Model):
    """Only a verifier is persisted; clear code is returned once to its issuer."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='recovery_codes')
    issued_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='recoveries_issued')
    code_hash = models.CharField(max_length=255, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    failed_attempts = models.PositiveSmallIntegerField(default=0)
    consumed_at = models.DateTimeField(null=True)
    revoked_at = models.DateTimeField(null=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['user'], condition=models.Q(consumed_at__isnull=True, revoked_at__isnull=True), name='accounts_recovery_one_open'),
            models.CheckConstraint(condition=models.Q(code_hash__startswith='argon2$argon2id$'), name='accounts_recovery_hash'),
            models.CheckConstraint(condition=models.Q(failed_attempts__lte=5), name='accounts_recovery_attempts'),
            models.CheckConstraint(condition=models.Q(expires_at__gt=models.F('created_at'), expires_at__lte=models.F('created_at')+timedelta(minutes=30)), name='accounts_recovery_expiry'),
            models.CheckConstraint(condition=models.Q(consumed_at__isnull=True) | models.Q(revoked_at__isnull=True), name='accounts_recovery_terminal'),
            models.CheckConstraint(condition=models.Q(consumed_at__isnull=True) | models.Q(
                consumed_at__gte=models.F('created_at'), consumed_at__lt=models.F('expires_at'), failed_attempts__lt=5), name='accounts_recovery_consumption'),
            models.CheckConstraint(condition=models.Q(revoked_at__isnull=True) | models.Q(revoked_at__gte=models.F('created_at')), name='accounts_recovery_revocation'),
        ]


class RecoveryEvent(models.Model):
    recovery = models.ForeignKey(PasswordRecovery, on_delete=models.PROTECT, related_name='events')
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT)
    action = models.CharField(max_length=20)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.CheckConstraint(condition=models.Q(action__in=[
            'issued','revoked','failed','exhausted','expired','password_rejected','completed']), name='accounts_recovery_event_action')]


class ActivationRequestLimit(models.Model):
    """Contador compartido entre procesos; IP seudonimizada con HMAC."""

    key = models.CharField(max_length=64, primary_key=True, editable=False)
    window_start = models.DateTimeField(db_index=True)
    requests = models.PositiveIntegerField(default=0)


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
