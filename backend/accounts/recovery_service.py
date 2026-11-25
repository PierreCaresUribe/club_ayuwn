"""Identity is checked externally by administration, never by knowing a RUN."""
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import Enum
from uuid import UUID

from django.conf import settings
from django.contrib.auth.hashers import check_password, make_password
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone, translation
from django.views.decorators.debug import sensitive_variables
from rest_framework.exceptions import NotFound, PermissionDenied
from axes.utils import reset as reset_login_attempts

from club.training_sessions import SessionConflict
from .activation_codes import generate_activation_code, hash_activation_code, normalize_activation_code, verify_activation_code
from .models import User, UserRole, PasswordRecovery, RecoveryEvent, AuthSession

_DUMMY = make_password('recovery-unavailable')


class RecoveryStatus(str, Enum):
    COMPLETED = 'completed'
    INVALID = 'invalid'
    PASSWORD_REJECTED = 'password_rejected'


@dataclass(frozen=True)
class IssuedRecovery:
    id: UUID
    expires_at: datetime
    code: str | None = field(repr=False)


@dataclass(frozen=True)
class RecoveryResult:
    status: RecoveryStatus
    password_errors: tuple[str, ...] = ()


def eligible(user):
    return user is not None and user.is_active and user.role in UserRole.values and user.has_usable_password()


def revoke_open(user, *, actor=None):
    # Caller holds the user's row lock. No anonymous user can revoke an active code.
    for row in PasswordRecovery.objects.select_for_update().filter(user=user, consumed_at__isnull=True, revoked_at__isnull=True):
        row.revoked_at=timezone.now(); row.save(update_fields=['revoked_at'])
        RecoveryEvent.objects.create(recovery=row, actor=actor, action='revoked')


@sensitive_variables()
@transaction.atomic
def issue_recovery(*, actor_id, user_id, request_id, identity_verified):
    if identity_verified is not True:
        raise PermissionDenied('Verifica la identidad mediante un procedimiento autorizado. El RUN por sí solo no basta.')
    users={u.pk:u for u in User.objects.select_for_update().filter(pk__in=[actor_id,user_id]).order_by('pk')}
    actor=users.get(actor_id); user=users.get(user_id)
    if actor is None or not actor.is_active or actor.role!=UserRole.SUPER_ADMIN:
        raise PermissionDenied('Solo el Súper Admin puede iniciar una recuperación.')
    if not eligible(user): raise NotFound('Esta cuenta no admite recuperación. Revisa su estado de acceso.')
    previous=PasswordRecovery.objects.filter(pk=request_id).first()
    if previous:
        if previous.user_id!=user_id or previous.issued_by_id!=actor_id:
            raise SessionConflict('Este identificador pertenece a otra emisión.')
        return IssuedRecovery(previous.pk, previous.expires_at, None)
    code=generate_activation_code(); encoded=hash_activation_code(code)
    revoke_open(user, actor=actor)
    row=PasswordRecovery.objects.create(id=request_id, user=user, issued_by=actor, code_hash=encoded,
        expires_at=timezone.now()+timedelta(minutes=30))
    RecoveryEvent.objects.create(recovery=row, actor=actor, action='issued')
    return IssuedRecovery(row.pk,row.expires_at,code)


@sensitive_variables()
def unavailable(code):
    check_password(normalize_activation_code(code) or 'invalid',_DUMMY)
    return RecoveryResult(RecoveryStatus.INVALID)


def close(row, action):
    row.revoked_at=timezone.now(); row.save(update_fields=['revoked_at'])
    RecoveryEvent.objects.create(recovery=row, action=action)


@sensitive_variables()
@transaction.atomic(durable=True)
def recover_password(*, username, code, new_password):
    invalid=RecoveryResult(RecoveryStatus.INVALID)
    if not isinstance(username,str) or not 1<=len(username.strip())<=150: return unavailable(code)
    user=User.objects.select_for_update().filter(username__iexact=username.strip()).first()
    if not eligible(user):
        if user is not None: revoke_open(user)
        return unavailable(code)
    row=PasswordRecovery.objects.select_for_update().filter(user=user, consumed_at__isnull=True, revoked_at__isnull=True).first()
    if row is None: return unavailable(code)
    if row.expires_at<=timezone.now() or row.failed_attempts>=5:
        close(row,'expired' if row.expires_at<=timezone.now() else 'exhausted'); return unavailable(code)
    if not verify_activation_code(code,row.code_hash,expires_at=row.expires_at,failed_attempts=row.failed_attempts,max_attempts=5):
        if normalize_activation_code(code) is None: check_password('invalid',_DUMMY)
        if row.expires_at<=timezone.now(): close(row,'expired'); return invalid
        row.failed_attempts+=1
        if row.failed_attempts==5: row.revoked_at=timezone.now()
        row.save(update_fields=['failed_attempts','revoked_at'])
        RecoveryEvent.objects.create(recovery=row,action='exhausted' if row.failed_attempts==5 else 'failed')
        return invalid
    try:
        if not isinstance(new_password,str) or len(new_password)>settings.PASSWORD_MAX_LENGTH:
            raise ValidationError('La contraseña debe tener entre 15 y 72 caracteres.')
        with translation.override('es'): validate_password(new_password,user=user)
    except ValidationError as error:
        if row.expires_at<=timezone.now(): close(row,'expired'); return invalid
        RecoveryEvent.objects.create(recovery=row,action='password_rejected')
        return RecoveryResult(RecoveryStatus.PASSWORD_REJECTED,tuple(error.messages))
    user.set_password(new_password)
    now=timezone.now()
    if row.expires_at<=now: close(row,'expired'); return invalid
    user.save(update_fields=['password'])
    row.consumed_at=now; row.save(update_fields=['consumed_at'])
    AuthSession.objects.filter(user=user,revoked_at__isnull=True).update(revoked_at=now)
    reset_login_attempts(username=user.username)
    RecoveryEvent.objects.create(recovery=row,actor=user,action='completed')
    return RecoveryResult(RecoveryStatus.COMPLETED)
