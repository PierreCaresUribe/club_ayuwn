"""Narrow scheduler capability: generic queued notifications, no recipient input."""
import hashlib
import hmac
import re
import time

from django.conf import settings
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import BasePermission
from rest_framework.response import Response

from accounts.pending_registration_views import StrictInputSerializer
from rest_framework import serializers
from .monthly_job import JobUnavailable
from .notice_push import dispatch
from .models import NoticePushDelivery
from .notice_views import NoticeBaseView

JOB_PATH = '/api/jobs/notificaciones/'


def signature(key, timestamp, body):
    message = b'club-notice-push-v1\nPOST\n' + JOB_PATH.encode() + b'\n' + timestamp.encode() + b'\n' + body
    return hmac.new(key.encode(), message, hashlib.sha256).hexdigest()


class SignedPushPermission(BasePermission):
    def has_permission(self, request, view):
        key = settings.MONTHLY_JOB_SECRET
        if len(key.encode()) < 32 or key in (settings.SECRET_KEY, settings.JWT_SIGNING_KEY,
                                            settings.FLOW_API_KEY, settings.FLOW_SECRET_KEY):
            raise JobUnavailable()
        stamp = request.headers.get('X-Club-Timestamp', '')
        provided = request.headers.get('X-Club-Signature', '')
        if (not request.is_secure() or not re.fullmatch(r'[0-9]{10}', stamp)
                or abs(time.time() - int(stamp)) > 300 or len(request.body) > 1024
                or not re.fullmatch(r'[a-f0-9]{64}', provided)
                or not hmac.compare_digest(provided, signature(key, stamp, request.body))):
            raise PermissionDenied('Solicitud de tarea no válida.')
        return True


class PushInput(StrictInputSerializer):
    mode = serializers.ChoiceField(choices=['simulation', 'apply'])


class NoticePushJobView(NoticeBaseView):
    authentication_classes = []
    permission_classes = [SignedPushPermission]
    http_method_names = ['post']

    def post(self, request):
        if request.query_params:
            raise ValidationError('Solicitud no válida.')
        serializer = PushInput(data=request.data)
        serializer.is_valid(raise_exception=True)
        mode = serializer.validated_data['mode']
        if mode == 'apply' and not settings.NOTICE_PUSH_ENABLED:
            raise JobUnavailable()
        result = (dispatch() if mode == 'apply' else
                  dict(checked=0, accepted=0, pending=0, failed=0, suppressed=0, superseded=0))
        waiting = NoticePushDelivery.objects.filter(state__in=['pending', 'processing']).count()
        return Response({'mode': mode, 'waiting': waiting, **result})
