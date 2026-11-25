"""FCM possession challenge: code only travels to the target installation."""
from datetime import timedelta
import hashlib
import hmac
import re
import secrets

from django.db import connection, transaction
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables
from rest_framework.exceptions import AuthenticationFailed, NotFound, Throttled

from club.firebase_client import FirebaseClient
from club.training_sessions import SessionConflict
from .models import AuthSession, DeviceChallenge, NotificationDevice, User, UserRole


def current_session(session_id):
    # Shared ordering with login/password recovery: user first, then session.
    owner_id = AuthSession.objects.filter(pk=session_id).values_list('user_id', flat=True).first()
    user = User.objects.select_for_update().filter(pk=owner_id).first()
    session = AuthSession.objects.select_for_update().filter(pk=session_id,
        revoked_at__isnull=True, expires_at__gt=timezone.now()).first()
    if (user is None or not user.is_active or user.role not in UserRole.values
            or session is None or session.user_id != user.pk):
        raise AuthenticationFailed('Tu sesión ya no es válida. Vuelve a iniciar sesión.')
    return session


def eligible_devices():
    # Access-token expiry still protects the API. Notification consent lasts at most
    # 30 days, and stops on logout, password recovery, deactivation or withdrawal.
    return NotificationDevice.objects.filter(revoked_at__isnull=True, expires_at__gt=timezone.now(),
        session__revoked_at__isnull=True, session__user__is_active=True,
        session__user__role__in=UserRole.values)


@sensitive_variables()
@transaction.atomic(durable=True)
def create_challenge(*, session_id, request_id, fid):
    session = current_session(session_id)
    if not isinstance(fid, str) or not re.fullmatch(r'[A-Za-z0-9_-]{22}', fid):
        raise NotFound('Solicitud de dispositivo no válida.')
    previous = DeviceChallenge.objects.filter(pk=request_id).first()
    if previous:
        if previous.session_id != session.pk or previous.fid != fid:
            raise NotFound('Solicitud de dispositivo no válida.')
        # No repeat delivery, no code in the response and no renewed expiration.
        return previous, None
    now = timezone.now()
    recent = DeviceChallenge.objects.filter(session__user_id=session.user_id,
        created_at__gt=now-timedelta(minutes=15)).count()
    if recent >= 5:
        raise Throttled(wait=900, detail='Espera antes de volver a preparar las notificaciones.')
    nonce = secrets.token_urlsafe(32)
    row = DeviceChallenge.objects.create(id=request_id, session=session, fid=fid,
        proof_hash=hashlib.sha256(nonce.encode()).hexdigest(), created_at=now,
        expires_at=now+timedelta(minutes=2))
    return row, nonce


@sensitive_variables()
def dispatch_challenge(row, nonce):
    """Only after create_challenge commits. Never hold DB locks over HTTP."""
    if connection.in_atomic_block:
        raise RuntimeError('A device challenge must be committed before contacting FCM')
    if nonce is None:
        return
    FirebaseClient.from_settings().send_binding_challenge(row.fid, row.pk, nonce)


@sensitive_variables()
@transaction.atomic(durable=True)
def confirm_challenge(*, session_id, request_id, nonce):
    session = current_session(session_id)
    row = DeviceChallenge.objects.select_for_update().filter(pk=request_id, session=session).first()
    if row is None:
        return False
    matches = (isinstance(nonce, str) and bool(re.fullmatch(r'[A-Za-z0-9_-]{43}', nonce))
               and hmac.compare_digest(row.proof_hash, hashlib.sha256(nonce.encode()).hexdigest()))
    if row.consumed_at is not None:
        return matches and eligible_devices().filter(pk=row.pk, session=session).exists()
    now = timezone.now()
    if row.expires_at <= now or row.failed_attempts >= 5:
        return False
    if not matches:
        row.failed_attempts += 1
        row.save(update_fields=['failed_attempts'])
        return False
    # Serialize all users competing for the same installation without a global lock.
    lock_id = int.from_bytes(hashlib.sha256(('device-fid-v1:'+row.fid).encode()).digest()[:8], 'big', signed=True)
    with connection.cursor() as cursor:
        cursor.execute('SELECT pg_advisory_xact_lock(%s)', [lock_id])
    # Read time again after waiting for a competing registration.
    now = timezone.now()
    if row.expires_at <= now or session.expires_at <= now:
        return False
    if NotificationDevice.objects.filter(fid=row.fid, initiated_at__gte=row.created_at).exists():
        # A late callback from an older screen/account cannot take back the device.
        raise SessionConflict('Existe una preparación más reciente. Vuelve a preparar este dispositivo.')
    NotificationDevice.objects.filter(fid=row.fid, revoked_at__isnull=True).update(revoked_at=now)
    NotificationDevice.objects.create(id=row.pk, session=session, fid=row.fid,
        initiated_at=row.created_at, registered_at=now, expires_at=now+timedelta(days=30))
    row.consumed_at = now
    row.save(update_fields=['consumed_at'])
    return True


@transaction.atomic(durable=True)
def disable_device(*, session_id, fid):
    session = current_session(session_id)
    # Cannot remove another account's binding merely by knowing its public FID.
    eligible_devices().filter(fid=fid, session__user_id=session.user_id).update(revoked_at=timezone.now())
