"""Narrow HMAC capability: current-month ordinary issuance, no arbitrary SQL/user input."""
import hashlib
import hmac
import re
import time
from datetime import date

from django.conf import settings
from django.db import connection, transaction
from django.utils import timezone
from rest_framework.exceptions import APIException, PermissionDenied
from rest_framework.permissions import BasePermission
from rest_framework.response import Response

from accounts.models import User, UserRole
from config.time_display import club_timezone
from . import monthly_charges
from .monthly_batch import emit_batch
from .notice_views import NoticeBaseView
from .tariffs import lock_financial_writes

JOB_PATH = '/api/jobs/mensualidades/'
JOB_LOCK = 792420180518


class JobUnavailable(APIException):
    status_code = 503
    default_detail = 'La tarea no está habilitada o requiere revisar su configuración.'


def signature(key, timestamp, body):
    message = b'club-monthly-v1\nPOST\n' + JOB_PATH.encode() + b'\n' + timestamp.encode() + b'\n' + body
    return hmac.new(key.encode(), message, hashlib.sha256).hexdigest()


class SignedJobPermission(BasePermission):
    def has_permission(self, request, view):
        key = settings.MONTHLY_JOB_SECRET
        if len(key.encode()) < 32 or key in (settings.SECRET_KEY, settings.JWT_SIGNING_KEY):
            raise JobUnavailable()
        if not request.is_secure():
            raise PermissionDenied('Esta tarea requiere HTTPS.')
        timestamp = request.headers.get('X-Club-Timestamp', '')
        provided = request.headers.get('X-Club-Signature', '')
        if not re.fullmatch(r'[0-9]{10}', timestamp) or abs(time.time() - int(timestamp)) > 300:
            raise PermissionDenied('Solicitud de tarea no válida.')
        if len(request.body) > 1024 or not re.fullmatch('[a-f0-9]{64}', provided):
            raise PermissionDenied('Solicitud de tarea no válida.')
        if not hmac.compare_digest(provided, signature(key, timestamp, request.body)):
            raise PermissionDenied('Solicitud de tarea no válida.')
        return True


class MonthlyJobView(NoticeBaseView):
    authentication_classes = []
    permission_classes = [SignedJobPermission]
    http_method_names = ['post']

    @transaction.atomic
    def post(self, request):
        if request.query_params or request.data not in ({'mode': 'simulation'}, {'mode': 'apply'}):
            return Response({'detail': 'Solo se admite mode: simulation o apply.'}, status=400)
        apply = request.data['mode'] == 'apply'
        if apply and not settings.MONTHLY_JOB_ENABLED:
            raise JobUnavailable()
        try:
            start = date.fromisoformat(settings.MONTHLY_JOB_START_MONTH + '-01')
            due_day = int(settings.MONTHLY_JOB_DUE_DAY)
            if not 1 <= due_day <= 31:
                raise ValueError
        except (TypeError, ValueError):
            raise JobUnavailable() from None
        month = timezone.localdate(monthly_charges.billing_now(), club_timezone()).replace(day=1)
        if month < start:
            raise JobUnavailable()
        with connection.cursor() as cursor:
            cursor.execute('SELECT pg_try_advisory_xact_lock(%s)', [JOB_LOCK])
            if not cursor.fetchone()[0]:
                return Response({'detail': 'Ya hay una tarea en ejecución.'}, status=409)
        lock_financial_writes()
        actor = User.objects.filter(username=settings.MONTHLY_JOB_ACTOR,
                                    is_active=True, role=UserRole.SUPER_ADMIN).first()
        if actor is None:
            raise JobUnavailable()
        actor = monthly_charges.locked_root(actor)
        result = emit_batch(actor, month, due_day, apply=apply, origin='scheduled')
        return Response(result, status=200 if not result['failed'] else 503)
