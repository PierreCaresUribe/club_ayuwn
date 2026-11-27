from django.conf import settings
from django.db import models


class NoticeRead(models.Model):
    notice = models.ForeignKey('club.Notice', on_delete=models.PROTECT, related_name='reads')
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    read_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['notice', 'user'], name='club_notice_read_once')]
