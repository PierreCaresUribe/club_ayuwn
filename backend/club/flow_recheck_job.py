"""Bounded scheduled verification. Never create orders, refund or infer timeout cancellation."""
import hashlib
import hmac
import re
import time
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.db.models import DateTimeField, Exists, F, OuterRef, Subquery
from django.db.models.functions import Coalesce
from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import APIException, PermissionDenied, ValidationError
from rest_framework.permissions import BasePermission
from rest_framework.response import Response

from accounts.models import User, UserRole
from accounts.pending_registration_views import StrictInputSerializer
from .flow_payments import verify_order
from .models import FlowOrder, FlowOrderEvent, FlowRecheckRun, PaymentCredit
from .monthly_job import JobUnavailable
from .notice_views import NoticeBaseView
from .tariffs import lock_financial_writes

JOB_PATH='/api/jobs/flow-reconsulta/'
COOLDOWN=timedelta(minutes=15)
COUNTERS=('eligible','checked','confirmed','unconfirmed','paid','review')


def signature(key,timestamp,body):
    message=b'club-flow-recheck-v1\nPOST\n'+JOB_PATH.encode()+b'\n'+timestamp.encode()+b'\n'+body
    return hmac.new(key.encode(),message,hashlib.sha256).hexdigest()


class SignedFlowPermission(BasePermission):
    def has_permission(self,request,view):
        # Same trusted scheduler authority; purpose and path are bound separately.
        key=settings.MONTHLY_JOB_SECRET
        if len(key.encode())<32 or key in (settings.SECRET_KEY,settings.JWT_SIGNING_KEY,
                                           settings.FLOW_API_KEY,settings.FLOW_SECRET_KEY):
            raise JobUnavailable()
        stamp=request.headers.get('X-Club-Timestamp','')
        provided=request.headers.get('X-Club-Signature','')
        if (not request.is_secure() or not re.fullmatch(r'[0-9]{10}',stamp) or
                abs(time.time()-int(stamp))>300 or len(request.body)>1024 or
                not re.fullmatch(r'[a-f0-9]{64}',provided) or
                not hmac.compare_digest(provided,signature(key,stamp,request.body))):
            raise PermissionDenied('Solicitud de tarea no válida.')
        return True


class Input(StrictInputSerializer):
    mode=serializers.ChoiceField(choices=['simulation','apply','probe'])
    run_id=serializers.UUIDField(required=False)

    def validate(self,data):
        if data['mode']!='simulation' and 'run_id' not in data:
            raise serializers.ValidationError('Falta el identificador de ejecución.')
        return data


class Running(APIException):
    status_code=409
    default_detail='La ejecución sigue en curso. Conserva el mismo identificador.'


def candidates():
    latest=FlowOrderEvent.objects.filter(order_id=OuterRef('pk')).order_by('-created_at','-id').values('created_at')[:1]
    return FlowOrder.objects.filter(state__in=['creating','unknown','pending','review']).annotate(
        activity=Coalesce(Subquery(latest,output_field=DateTimeField()),F('created_at'))).filter(
            activity__lte=timezone.now()-COOLDOWN).order_by('activity','created_at','pk')


def counters(mode,eligible=0):
    return {'mode':mode,**{key:eligible if key=='eligible' else 0 for key in COUNTERS}}


def configured_actor(*,lock=False):
    rows=User.objects
    if lock:rows=rows.select_for_update(no_key=True)
    actor=rows.filter(username=settings.MONTHLY_JOB_ACTOR,is_active=True,role=UserRole.SUPER_ADMIN).first()
    if actor is None:raise JobUnavailable()
    return actor


@transaction.atomic
def claim(mode,run_id):
    lock_financial_writes()
    actor=configured_actor(lock=True)
    previous=FlowRecheckRun.objects.select_for_update().filter(pk=run_id).first()
    if previous:
        if previous.mode!=mode or previous.actor_id!=actor.pk:
            raise ValidationError('Este identificador pertenece a otra ejecución.')
        if previous.status!='done':raise Running()
        return previous,None
    if mode=='apply' and not settings.FLOW_RECHECK_JOB_ENABLED:raise JobUnavailable()
    eligible=candidates().count()
    rows=candidates() if mode=='apply' else FlowOrder.objects.filter(state='paid').annotate(
        credited=Exists(PaymentCredit.objects.filter(order_id=OuterRef('pk')))).filter(credited=True).order_by('-created_at','pk')
    order=rows.select_for_update().first()
    result=counters(mode,eligible)
    if order is None:
        run=FlowRecheckRun.objects.create(id=run_id,mode=mode,actor=actor,status='done',
                                        result=result,completed_at=timezone.now())
        return run,None
    run=FlowRecheckRun.objects.create(id=run_id,mode=mode,actor=actor,order=order,result=result)
    FlowOrderEvent.objects.create(order=order,action='scheduled_recheck' if mode=='apply' else 'scheduled_probe',
                                 code=f'a:{actor.pk}:r:{run_id.hex}')
    return run,order


@transaction.atomic
def complete(run,result):
    locked=FlowRecheckRun.objects.select_for_update().get(pk=run.pk)
    if locked.status=='done':return locked.result
    locked.status='done';locked.result=result;locked.completed_at=timezone.now()
    locked.save(update_fields=['status','result','completed_at'])
    return result


def execute(mode,run_id=None):
    if mode=='simulation':
        configured_actor()
        return counters(mode,candidates().count())
    run,order=claim(mode,run_id)
    if order is None:return run.result
    # The durable claim is committed. No transaction/financial lock spans Flow HTTP.
    updated,verified=verify_order(order)
    result=counters(mode,run.result.get('eligible',0))
    result.update(checked=1,confirmed=int(verified),unconfirmed=int(not verified),
                  paid=int(verified and updated.state=='paid'),review=int(updated.state in ('review','excess')))
    return complete(run,result)


class FlowRecheckJobView(NoticeBaseView):
    authentication_classes=[]
    permission_classes=[SignedFlowPermission]
    http_method_names=['post']

    def post(self,request):
        if request.query_params:return Response({'detail':'Solicitud no válida.'},status=400)
        data=Input(data=request.data);data.is_valid(raise_exception=True)
        return Response(execute(data.validated_data['mode'],data.validated_data.get('run_id')))
