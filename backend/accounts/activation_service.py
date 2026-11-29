"""Primera activación: emisión privada y consumo por la API pública limitada.

El actor de emisión debe proceder de la sesión autenticada, nunca del cuerpo
enviado por el cliente. Se vuelve a comprobar su estado en la base de datos.
Orden de bloqueo: emisor, cuenta destinataria, código. El consumo solo bloquea
la destinataria y su código; no puede convertir una cuenta ordinaria en admin.

El consumo exige una transacción exterior propia y devuelve resultados para
los rechazos esperados. Así los intentos fallidos se confirman antes de que la
vista construya su respuesta. No envolverlo en ATOMIC_REQUESTS ni otro atomic.
"""
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from uuid import UUID

from django.conf import settings
from django.contrib.auth.hashers import check_password, make_password
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone, translation
from django.views.decorators.debug import sensitive_variables

from .activation_codes import (
    activation_attempt_limit, activation_expires_at, generate_activation_code,
    hash_activation_code, normalize_activation_code, verify_activation_code,
)
from .models import AccountAccessChange, AccountActivation, AuthSession, User, UserRole


REGULAR_ROLES = (UserRole.GUARDIAN, UserRole.TEACHER, UserRole.STUDENT)
IN_PERSON_ACTIVATION_MODE = "in_person_code_v1"
# Comparable hash work for unknown, unavailable or expired accounts. This does
# not promise identical network timings or remove the need for request limits.
_DUMMY_CODE_HASH = make_password("activation-unavailable")


class ActivationStatus(str, Enum):
    ACTIVATED = "activated"
    INVALID = "invalid"
    PASSWORD_REJECTED = "password_rejected"


@dataclass(frozen=True)
class IssuedActivation:
    id: UUID
    expires_at: datetime
    code: str = field(repr=False)


@dataclass(frozen=True)
class ActivationResult:
    status: ActivationStatus
    password_errors: tuple[str, ...] = ()


@sensitive_variables()
def _unavailable(code):
    check_password(normalize_activation_code(code) or "invalid", _DUMMY_CODE_HASH)
    return ActivationResult(ActivationStatus.INVALID)


def _pending_accounts():
    return User.objects.filter(
        is_active=False, is_staff=False, is_superuser=False, role__in=REGULAR_ROLES,
    )


def _first_activation_allowed(user):
    if user is not None and user.role == UserRole.STUDENT:
        from .student_scope import student_is_enrolled
        if not student_is_enrolled(user.pk):
            return False
    return (
        user is not None and not user.has_usable_password()
        and not AccountActivation.objects.filter(user=user, consumed_at__isnull=False).exists()
    )


@sensitive_variables()
@transaction.atomic
def issue_activation_code(*, actor_id, user_id, activation_id=None):
    """Emite/reemite para una cuenta pendiente y entrega el código solo al crearla.

    Las cuentas pendientes tienen contraseña inutilizable e is_active=False.
    No es un mecanismo de recuperación ni de reactivación de cuentas antiguas.
    La entrega presencial y su interfaz se integrarán en el siguiente incremento.
    """
    actor = User.objects.select_for_update().filter(
        pk=actor_id, is_active=True, role=UserRole.SUPER_ADMIN,
    ).first()
    if actor is None:
        raise PermissionDenied("No tienes permiso para emitir códigos de activación.")
    user = _pending_accounts().select_for_update().filter(pk=user_id).first()
    if not _first_activation_allowed(user):
        raise PermissionDenied("Esta cuenta no admite primera activación.")

    code = generate_activation_code()
    encoded = hash_activation_code(code)
    now = timezone.now()
    AccountActivation.objects.select_for_update().filter(
        user=user, consumed_at__isnull=True, revoked_at__isnull=True,
    ).update(revoked_at=now)
    identifier = {} if activation_id is None else {"id": activation_id}
    activation = AccountActivation.objects.create(
        **identifier,
        user=user, issued_by=actor, code_hash=encoded,
        expires_at=activation_expires_at(), max_attempts=activation_attempt_limit(),
    )
    return IssuedActivation(id=activation.pk, expires_at=activation.expires_at, code=code)


def _revoke(activation, now):
    activation.revoked_at = now
    activation.save(update_fields=["revoked_at"])


@sensitive_variables()
@transaction.atomic(durable=True)
def activate_account(*, username, code, new_password):
    """Consume una vez, establece la contraseña y habilita la cuenta atómicamente.

    INVALID no identifica si falló el usuario, código, vigencia o estado. No
    crea sesión ni JWT: después corresponde iniciar sesión por el flujo normal.
    La vista limita solicitudes por IP antes de llamar aquí.
    """
    invalid = ActivationResult(ActivationStatus.INVALID)
    if not isinstance(username, str) or not 1 <= len(username.strip()) <= 150:
        return _unavailable(code)
    user = _pending_accounts().select_for_update().filter(username__iexact=username.strip()).first()
    if not _first_activation_allowed(user):
        return _unavailable(code)
    activation = AccountActivation.objects.select_for_update().filter(
        user=user, consumed_at__isnull=True, revoked_at__isnull=True,
    ).first()
    if activation is None:
        return _unavailable(code)
    now = timezone.now()
    if activation.expires_at <= now or activation.failed_attempts >= activation.max_attempts:
        _revoke(activation, now)
        return _unavailable(code)

    if not verify_activation_code(
        code, activation.code_hash, expires_at=activation.expires_at,
        failed_attempts=activation.failed_attempts, max_attempts=activation.max_attempts,
        consumed_at=activation.consumed_at, revoked_at=activation.revoked_at,
    ):
        if normalize_activation_code(code) is None:
            check_password("invalid", _DUMMY_CODE_HASH)
        # La caducidad puede alcanzarse durante la comprobación del hash.
        now = timezone.now()
        if activation.expires_at <= now:
            _revoke(activation, now)
            return invalid
        activation.failed_attempts += 1
        if activation.failed_attempts == activation.max_attempts:
            activation.revoked_at = now
        activation.save(update_fields=["failed_attempts", "revoked_at"])
        return invalid

    if not isinstance(new_password, str) or len(new_password) > settings.PASSWORD_MAX_LENGTH:
        return ActivationResult(ActivationStatus.PASSWORD_REJECTED, (
            f"Introduce una contraseña válida de hasta {settings.PASSWORD_MAX_LENGTH} caracteres.",
        ))
    try:
        with translation.override("es"):
            validate_password(new_password, user=user)
    except ValidationError as error:
        return ActivationResult(ActivationStatus.PASSWORD_REJECTED, tuple(error.messages))

    user.set_password(new_password)
    now = timezone.now()
    # El hash de contraseña también lleva tiempo: revalidar antes de escribir.
    if activation.expires_at <= now:
        _revoke(activation, now)
        return invalid
    user.is_active = True
    user.save(update_fields=["password", "is_active"])
    activation.consumed_at = now
    activation.save(update_fields=["consumed_at"])
    AuthSession.objects.filter(user=user, revoked_at__isnull=True).update(revoked_at=now)
    AccountAccessChange.objects.create(
        actor=user, target=user, previous_active=False, new_active=True,
    )
    return ActivationResult(ActivationStatus.ACTIVATED)
