"""Durable delivery bookkeeping; no notice content or provider credentials."""
import uuid

from django.db import models


class NoticePushDelivery(models.Model):
    class State(models.TextChoices):
        PENDING = 'pending', 'Pendiente'
        PROCESSING = 'processing', 'En proceso'
        ACCEPTED = 'accepted', 'Aceptada por Firebase'
        SUPPRESSED = 'suppressed', 'Omitida'
        FAILED = 'failed', 'No confirmada'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    notice = models.ForeignKey('club.Notice', on_delete=models.PROTECT)
    device = models.ForeignKey('accounts.NotificationDevice', on_delete=models.PROTECT)
    state = models.CharField(max_length=10, choices=State.choices, default=State.PENDING)
    attempts = models.PositiveSmallIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    available_at = models.DateTimeField()
    expires_at = models.DateTimeField()
    lease_until = models.DateTimeField(null=True)
    claim_token = models.UUIDField(null=True)
    completed_at = models.DateTimeField(null=True)
    last_code = models.CharField(max_length=32, blank=True, default='')

    class Meta:
        indexes = [models.Index(fields=['state', 'available_at'], name='club_push_pending')]
        constraints = [
            models.UniqueConstraint(fields=['notice', 'device'], name='club_push_notice_device'),
            models.CheckConstraint(condition=models.Q(state__in=[
                'pending', 'processing', 'accepted', 'suppressed', 'failed']), name='club_push_state'),
            models.CheckConstraint(condition=models.Q(attempts__lte=3), name='club_push_attempts'),
            models.CheckConstraint(condition=models.Q(expires_at__gt=models.F('created_at')),
                                   name='club_push_expiry'),
            models.CheckConstraint(condition=(
                models.Q(state='processing', claim_token__isnull=False, lease_until__isnull=False)
                | (~models.Q(state='processing') & models.Q(claim_token__isnull=True, lease_until__isnull=True))
            ), name='club_push_claim'),
        ]
