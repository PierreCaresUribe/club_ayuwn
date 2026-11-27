"""Committed outbox, bounded retries and generic push to currently authorized devices.

FCM acceptance is not proof of delivery/read. An ambiguous network response can
cause a repeated signal; a stable Android tag reduces duplicate visible cards.
"""
from datetime import timedelta
import logging
from threading import Lock, Thread
from uuid import uuid4

from django.conf import settings
from django.db import close_old_connections, connection, connections, transaction
from django.db.models import Q
from django.utils import timezone

from accounts.device_service import eligible_devices
from accounts.models import NotificationDevice
from .firebase_client import FirebaseClient, FirebaseError
from .models import NoticePushDelivery

LIMIT = 2
LEASE = timedelta(minutes=2)
LIFETIME = timedelta(hours=24)
_worker_lock = Lock()
_log = logging.getLogger(__name__)


def enqueue_notice(notice):
    """Called inside publication/cancellation transaction, never sends HTTP."""
    from .notice_views import readable_notices
    now = timezone.now()
    allowed = {}
    rows = []
    for device in eligible_devices().exclude(session__user_id=notice.author_id).select_related('session__user').iterator():
        user = device.session.user
        if user.pk not in allowed:
            allowed[user.pk] = readable_notices(user).filter(pk=notice.pk, withdrawn_at__isnull=True).exists()
        if allowed[user.pk]:
            rows.append(NoticePushDelivery(notice=notice, device=device,
                available_at=now, expires_at=now + LIFETIME))
    NoticePushDelivery.objects.bulk_create(rows, ignore_conflicts=True, batch_size=200)
    transaction.on_commit(wake_worker, robust=True)


def due_rows():
    now = timezone.now()
    return NoticePushDelivery.objects.filter(
        Q(state='pending', available_at__lte=now) | Q(state='processing', lease_until__lte=now)
    ).order_by('-notice__is_urgent', 'available_at', 'created_at', 'pk')


def current_destination(row):
    from .notice_views import readable_notices
    device = eligible_devices().select_related('session__user').filter(pk=row.device_id).first()
    if device is None:
        return None
    if not readable_notices(device.session.user).filter(pk=row.notice_id, withdrawn_at__isnull=True).exists():
        return None
    return device


@transaction.atomic(durable=True)
def claim():
    row = due_rows().select_for_update(of=('self',), skip_locked=True).select_related('notice').first()
    if row is None:
        return None
    now = timezone.now()
    if row.expires_at <= now or current_destination(row) is None:
        row.state, row.last_code = 'suppressed', 'expired_or_unauthorized'
        row.completed_at = now
        row.lease_until = row.claim_token = None
    elif row.attempts >= 3:
        row.state, row.last_code = 'failed', 'attempts_exhausted'
        row.completed_at = now
        row.lease_until = row.claim_token = None
    else:
        row.state = 'processing'
        row.attempts += 1
        row.claim_token, row.lease_until = uuid4(), now + LEASE
    row.save(update_fields=['state', 'attempts', 'claim_token', 'lease_until', 'completed_at', 'last_code'])
    return row


@transaction.atomic(durable=True)
def finish(row, state, code=''):
    current = NoticePushDelivery.objects.select_for_update().filter(
        pk=row.pk, state='processing', claim_token=row.claim_token).first()
    if current is None:
        return 'superseded'
    now = timezone.now()
    current.state, current.last_code = state, code
    current.claim_token = current.lease_until = None
    if state == 'pending':
        current.available_at = now + timedelta(minutes=1 if current.attempts == 1 else 5)
    else:
        current.completed_at = now
    current.save(update_fields=['state', 'last_code', 'claim_token', 'lease_until', 'available_at', 'completed_at'])
    if code == 'recipient_unregistered':
        # Revoke only this proven registration, never a newer binding of the FID.
        NotificationDevice.objects.filter(pk=current.device_id, revoked_at__isnull=True).update(revoked_at=now)
    return state


def dispatch(*, limit=LIMIT):
    if connection.in_atomic_block:
        raise RuntimeError('Push dispatch must run after the business transaction commits')
    if type(limit) is not int or not 1 <= limit <= LIMIT:
        raise ValueError('Invalid dispatch limit')
    result = dict(checked=0, accepted=0, pending=0, failed=0, suppressed=0, superseded=0)
    if not settings.NOTICE_PUSH_ENABLED:
        return result
    client = None
    for _ in range(limit):
        row = claim()
        if row is None:
            break
        result['checked'] += 1
        if row.state != 'processing':
            result[row.state] += 1
            continue
        # Permission/consent are checked again after committing the claim, right
        # before HTTP. No locks or SQL transactions span an external request.
        device = current_destination(row)
        if device is None:
            state = finish(row, 'suppressed', 'expired_or_unauthorized')
        else:
            try:
                client = client or FirebaseClient.from_settings()
                response = client.send_notice_signal(device.fid, event_key=row.pk.hex, urgent=row.notice.is_urgent)
                if response != {'accepted': True, 'validation_only': False}:
                    raise FirebaseError('invalid_response')
            except FirebaseError as error:
                # Only enumerated local codes are persisted; never provider text.
                code = error.code if error.code in SAFE_CODES else 'transport_error'
                terminal = code in ('recipient_unregistered', 'invalid_recipient') or row.attempts >= 3
                state = finish(row, 'failed' if terminal else 'pending', code)
            else:
                state = finish(row, 'accepted')
        result[state] += 1
    return result


SAFE_CODES = frozenset(('not_configured', 'credentials_invalid', 'invalid_response', 'provider_rejected',
    'redirect_rejected', 'auth_rejected', 'provider_unavailable', 'recipient_unregistered',
    'auth_unconfirmed', 'send_unconfirmed', 'auth_endpoint_rejected', 'invalid_recipient'))


def _background():
    try:
        close_old_connections()
        dispatch()
    except Exception:
        # The durable claim/lease permits later recovery. Do not log exception
        # payloads, FIDs, headers, keys or notice contents.
        _log.warning('Notice push worker stopped; pending deliveries remain queued.')
    finally:
        connections.close_all()
        _worker_lock.release()


def wake_worker():
    """Best-effort acceleration, not the durable scheduler or delivery guarantee."""
    if not settings.NOTICE_PUSH_ENABLED or not _worker_lock.acquire(blocking=False):
        return
    try:
        Thread(target=_background, name='club-notice-push', daemon=True).start()
    except Exception:
        _worker_lock.release()
        _log.warning('Notice push worker not started; pending deliveries remain queued.')
