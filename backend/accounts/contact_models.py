from django.conf import settings
from django.db import models


class AccountContactChange(models.Model):
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='contact_updates_made')
    target = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='contact_updates')
    request_id = models.UUIDField()
    payload_digest = models.CharField(max_length=64)
    before_digest = models.CharField(max_length=64)
    after_digest = models.CharField(max_length=64)
    revision = models.PositiveIntegerField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['actor','request_id'], name='accounts_contact_request'),
                       models.UniqueConstraint(fields=['target','revision'], name='accounts_contact_revision')]
