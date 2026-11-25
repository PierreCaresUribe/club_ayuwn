"""Operational notification consent, independent from permission to read club data."""
import uuid
from datetime import timedelta

from django.db import models


class DeviceChallenge(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    session = models.ForeignKey('accounts.AuthSession', on_delete=models.PROTECT)
    fid = models.CharField(max_length=22)
    proof_hash = models.CharField(max_length=64)
    created_at = models.DateTimeField()
    expires_at = models.DateTimeField()
    failed_attempts = models.PositiveSmallIntegerField(default=0)
    consumed_at = models.DateTimeField(null=True)

    class Meta:
        indexes = [models.Index(fields=['session', 'created_at'], name='accounts_device_challenge_rate')]
        constraints = [
            models.CheckConstraint(condition=models.Q(fid__regex=r'^[A-Za-z0-9_-]{22}$'), name='accounts_device_challenge_fid'),
            models.CheckConstraint(condition=models.Q(proof_hash__regex=r'^[0-9a-f]{64}$'), name='accounts_device_proof_hash'),
            models.CheckConstraint(condition=models.Q(failed_attempts__lte=5), name='accounts_device_proof_attempts'),
            models.CheckConstraint(condition=models.Q(expires_at__gt=models.F('created_at'),
                expires_at__lte=models.F('created_at')+timedelta(minutes=2)), name='accounts_device_proof_expiry'),
            models.CheckConstraint(condition=models.Q(consumed_at__isnull=True) | models.Q(
                consumed_at__gte=models.F('created_at'), consumed_at__lt=models.F('expires_at'),
                failed_attempts__lt=5), name='accounts_device_proof_consumed'),
        ]


class NotificationDevice(models.Model):
    # The challenge UUID is also the immutable logical registration identifier.
    id = models.UUIDField(primary_key=True, editable=False)
    session = models.ForeignKey('accounts.AuthSession', on_delete=models.PROTECT)
    fid = models.CharField(max_length=22)
    initiated_at = models.DateTimeField()
    registered_at = models.DateTimeField()
    expires_at = models.DateTimeField()
    revoked_at = models.DateTimeField(null=True)

    class Meta:
        indexes = [models.Index(fields=['fid', 'initiated_at'], name='accounts_device_fid_history')]
        constraints = [
            models.UniqueConstraint(fields=['fid'], condition=models.Q(revoked_at__isnull=True),
                                    name='accounts_device_one_active_fid'),
            models.CheckConstraint(condition=models.Q(fid__regex=r'^[A-Za-z0-9_-]{22}$'), name='accounts_device_fid'),
            models.CheckConstraint(condition=models.Q(registered_at__gte=models.F('initiated_at')),
                                   name='accounts_device_registered_after_start'),
            models.CheckConstraint(condition=models.Q(expires_at__gt=models.F('registered_at'),
                expires_at__lte=models.F('registered_at')+timedelta(days=30)), name='accounts_device_expiry'),
            models.CheckConstraint(condition=models.Q(revoked_at__isnull=True) | models.Q(
                revoked_at__gte=models.F('registered_at')), name='accounts_device_revocation'),
        ]
