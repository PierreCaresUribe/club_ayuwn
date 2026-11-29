"""Minimal security evidence; never persist request bodies or credentials."""
import uuid

from django.conf import settings
from django.db import models
from django.utils import timezone


class AccessDenialEvent(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    occurred_at = models.DateTimeField(default=timezone.now, editable=False, db_index=True)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                              on_delete=models.PROTECT, editable=False)
    status = models.PositiveSmallIntegerField(editable=False)
    method = models.CharField(max_length=8, editable=False)
    endpoint = models.CharField(max_length=120, editable=False)
    route = models.CharField(max_length=200, editable=False)
    # Attempted numeric/UUID identifiers, not proof that a resource exists.
    resource_refs = models.JSONField(default=dict, editable=False)

    class Meta:
        ordering = ('-occurred_at', '-id')
        verbose_name = 'acceso denegado'
        verbose_name_plural = 'accesos denegados'
        constraints = [models.CheckConstraint(condition=models.Q(status__in=[401, 403, 404, 429]),
                                             name='accounts_denial_status')]
