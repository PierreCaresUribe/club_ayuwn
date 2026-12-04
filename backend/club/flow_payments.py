"""Reserve once, contact Flow outside transactions, verify and credit under one lock."""
import hashlib
import hmac
import re
import secrets
from datetime import timedelta
from urllib.parse import urlencode

from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, NotFound, ValidationError

from accounts.models import User, UserRole
from config.time_display import club_timezone, format_club_datetime
from .flow_client import FlowError, FlowSandboxClient, client_for_environment
from .flow_environment import creation_environment, production_merchant
from .models import (FlowOrder, FlowOrderEvent, PaymentCredit, MonthlyCharge,
                     ExtraordinaryCharge, Guardianship)
from .monthly_charges import financial_students
from .student_identity import command_digest
from .tariffs import lock_financial_writes
from .training_sessions import SessionConflict

ORIGIN = 'https://club-ayuwn.onrender.com'
OPEN_STATES = ('creating','unknown','pending','review')
EMAIL_REJECTION = 'provider_rejected:h400:f1620'


def fingerprint(key):
    return hashlib.sha256(key.encode()).hexdigest()


def source_filter(order):
    return {'monthly_charge_id':order.monthly_charge_id} if order.monthly_charge_id else {'extraordinary_charge_id':order.extraordinary_charge_id}


def source_model(kind):
    return MonthlyCharge if kind=='monthly' else ExtraordinaryCharge


def source(order):
    return order.monthly_charge if order.monthly_charge_id else order.extraordinary_charge


def event(order, action, code=''):
    latest = order.events.order_by('-id').first()
    if latest is None or (latest.action,latest.code)!=(action,code):
        FlowOrderEvent.objects.create(order=order,action=action,code=code)


def authorize(user, student_id):
    fresh = User.objects.filter(pk=user.pk,is_active=True).first()
    if fresh is None or fresh.role not in (UserRole.SUPER_ADMIN,UserRole.GUARDIAN):
        raise PermissionDenied('No tienes permiso para consultar este pago.')
    if not financial_students(fresh).filter(pk=student_id).exists():
        raise NotFound('Pago no disponible.')
    return fresh


def order_data(order, user):
    from .charge_cancellations import cancelled
    from django.conf import settings
    charge = source(order)
    fresh = authorize(user,charge.student_id)
    api_key = (settings.FLOW_PRODUCTION_API_KEY if order.environment == 'production'
               else settings.FLOW_API_KEY if order.environment == 'sandbox' else '')
    candidate = (settings.FLOW_ENABLED and bool(api_key) and order.merchant_digest==fingerprint(api_key)
                 and fresh.role==UserRole.GUARDIAN and fresh.pk==order.requested_by_id
                 and (order.environment=='sandbox' or settings.FLOW_PRODUCTION_ENABLED)
                 and order.state=='pending' and order.expires_at>timezone.now())
    checkout = order.checkout_url if candidate and not cancelled(charge) and not PaymentCredit.objects.filter(**source_filter(order)).exists() else None
    labels = {'creating':'Creación en curso','unknown':'Creación por confirmar','pending':'Pendiente de pago',
              'review':'Requiere revisión','paid':'Pagado · Flow real' if order.environment=='production' else 'Pagado en pruebas','excess':'Pago excedente: requiere conciliación',
              'rejected':'Rechazado por Flow','cancelled':'Anulado por Flow'}
    if order.state == 'rejected':
        rejection = order.events.filter(action='creation_rejected').first()
        if rejection and rejection.code in (EMAIL_REJECTION, 'reviewed_email'):
            labels['rejected'] = 'Correo no aceptado. Pulsa Nuevo intento e ingresa un correo válido.'
    result = {'id':str(order.pk),'kind':'monthly' if order.monthly_charge_id else 'extraordinary',
            'charge_id':str(charge.pk),'amount':order.amount,'currency':'CLP','environment':order.environment,
            'merchant_name':order.merchant_name or 'Flow Sandbox','is_test':order.environment=='sandbox','state':order.state,'state_name':labels[order.state],
            'checkout_url':checkout,'expires_at_display':format_club_datetime(order.expires_at),
            'created_at_display':format_club_datetime(order.created_at)}
    if order.state == 'excess':
        from .flow_excess import excess_summary
        result['excess_resolution'] = excess_summary(order)
        result['state_name'] = result['excess_resolution']['status_name']
    return result


@transaction.atomic
def reserve(user, kind, charge_id, data, merchant_digest, *, environment='sandbox'):
    lock_financial_writes()
    actor = User.objects.select_for_update(no_key=True).filter(pk=user.pk,is_active=True,role=UserRole.GUARDIAN).first()
    if actor is None:
        raise PermissionDenied('Solo un apoderado autorizado puede iniciar un pago.')
    charge = get_object_or_404(source_model(kind).objects.select_for_update(),pk=charge_id)
    now = timezone.now()
    links = Guardianship.objects.select_for_update().filter(guardian=actor,student_id=charge.student_id,
            can_pay=True,revoked_at__isnull=True,starts_at__lte=now).filter(Q(ends_at__isnull=True)|Q(ends_at__gt=now))
    if not list(links):
        raise NotFound('Cobro no disponible.')
    from .charge_cancellations import cancelled
    if cancelled(charge): raise SessionConflict('Este cobro está anulado y no admite pagos.')
    from .charge_corrections import guard_correction_lineage
    guard_correction_lineage(charge)
    if environment != creation_environment(kind, charge.pk, correction_root_id=charge.correction_root_id, real_demo=getattr(charge,'purpose',None)=='demo'):
        raise FlowError('invalid_environment')
    merchant_name = production_merchant(charge.amount) if environment=='production' else ''
    digest = command_digest({'kind':kind,'charge_id':str(charge.pk),**data})
    previous = FlowOrder.objects.filter(requested_by=actor,request_id=data['request_id']).first()
    if previous:
        if previous.payload_digest!=digest or previous.environment!=environment:
            raise SessionConflict('Este identificador ya se usó para otra solicitud.')
        return previous,None
    fields = {('monthly_charge' if kind=='monthly' else 'extraordinary_charge'):charge}
    if charge.amount<=0 or PaymentCredit.objects.filter(**fields).exists():
        raise SessionConflict('Este concepto no tiene un importe pendiente para pagar.')
    today = timezone.localdate(now,club_timezone())
    month = charge.month if kind=='monthly' else charge.collection_month
    if month>today.replace(day=1):
        raise SessionConflict('El cobro todavía está programado para otro mes.')
    existing = FlowOrder.objects.filter(**fields,state__in=OPEN_STATES).order_by('created_at').first()
    if existing:
        if existing.environment!=environment:
            raise SessionConflict('Existe un intento de otro entorno; solicita revisión antes de continuar.')
        if existing.requested_by_id!=actor.pk:
            raise SessionConflict('Ya hay una orden pendiente para este cobro. Debe verificarse antes de crear otra.')
        return existing,None
    nonce = secrets.token_urlsafe(32)
    order = FlowOrder.objects.create(**fields,requested_by=actor,request_id=data['request_id'],
        payload_digest=digest,amount=charge.amount,merchant_digest=merchant_digest,
        environment=environment,merchant_name=merchant_name,
        payer_email=data['email'],callback_digest=fingerprint(nonce),expires_at=now+timedelta(minutes=30))
    event(order,'reserved')
    return order,nonce


@transaction.atomic
def failure(order_id, code, *, action='verification_unconfirmed'):
    lock_financial_writes()
    order = FlowOrder.objects.select_for_update().get(pk=order_id)
    if order.state in ('creating','unknown'):
        order.state='unknown'
        order.save(update_fields=['state','updated_at'])
    elif action == 'verification_unconfirmed' and order.state in ('rejected','cancelled'):
        order.state='review'
        order.save(update_fields=['state','updated_at'])
    event(order,action,code)
    return order


@transaction.atomic
def reject_email_creation(order_id):
    """A structured 400/1620 rejects creation; a timeout never takes this path."""
    lock_financial_writes()
    order = FlowOrder.objects.select_for_update().get(pk=order_id)
    if (order.state not in ('creating', 'unknown') or order.flow_id is not None or
            order.token is not None or order.checkout_url or
            PaymentCredit.objects.filter(**source_filter(order)).exists()):
        # Preserve an independently verified result, including an early callback.
        event(order, 'creation_unconfirmed', EMAIL_REJECTION)
        return order
    order.state = 'rejected'
    order.active = False
    order.save(update_fields=['state', 'active', 'updated_at'])
    event(order, 'creation_rejected', EMAIL_REJECTION)
    return order


@transaction.atomic
def review_legacy_email_rejection(user, order_id, evidence_digest):
    """Explicit admin reconciliation of the legacy sandbox incident, never automatic."""
    lock_financial_writes()
    actor = User.objects.select_for_update(no_key=True).filter(
        pk=user.pk, is_active=True, role=UserRole.SUPER_ADMIN).first()
    if actor is None:
        raise PermissionDenied('La revisión exige una cuenta activa de Administración.')
    if not re.fullmatch(r'[0-9a-f]{64}', evidence_digest):
        raise SessionConflict('La evidencia de revisión no es válida.')
    order = FlowOrder.objects.select_for_update().get(pk=order_id)
    if order.state == 'rejected' and order.events.filter(
            action='creation_rejected', code='reviewed_email').exists():
        return order
    first = order.events.exclude(action='reserved').order_by('id').first()
    if (order.environment != 'sandbox' or order.state != 'unknown' or
            order.flow_id is not None or order.token is not None or order.checkout_url or
            PaymentCredit.objects.filter(**source_filter(order)).exists() or first is None or
            (first.action, first.code) != ('verification_unconfirmed', 'provider_rejected')):
        raise SessionConflict('Este intento no admite la revisión del incidente antiguo de correo.')
    order.state = 'rejected'
    order.active = False
    order.save(update_fields=['state', 'active', 'updated_at'])
    event(order, 'admin_email_review', f'actor:{actor.pk}:e:{evidence_digest[:32]}')
    event(order, 'creation_rejected', 'reviewed_email')
    return order


@transaction.atomic
def attach_created(order_id, result):
    lock_financial_writes()
    order = FlowOrder.objects.select_for_update().get(pk=order_id)
    if ((order.flow_id is not None and order.flow_id!=result['flow_id']) or
        (order.token is not None and order.token!=result['token']) or
        FlowOrder.objects.filter(Q(flow_id=result['flow_id'])|Q(token=result['token']),environment=order.environment).exclude(pk=order.pk).exists()):
        event(order,'mismatch','creation_identity')
        if order.state not in ('paid','excess'):
            order.state='review';order.save(update_fields=['state','updated_at'])
        return order
    order.flow_id=result['flow_id'];order.token=result['token'];order.checkout_url=result['checkout_url']
    if order.state in ('creating','unknown'):
        order.state='pending'
    order.save(update_fields=['flow_id','token','checkout_url','state','updated_at'])
    event(order,'created')
    return order


def create_order(user, kind, charge_id, data):
    from django.conf import settings
    if user.role!=UserRole.GUARDIAN:
        raise PermissionDenied('Solo un apoderado autorizado puede iniciar un pago.')
    if not settings.FLOW_ENABLED:
        raise FlowError('disabled')
    fields = ['correction_root_id'] + (['purpose'] if kind=='extraordinary' else [])
    charge = get_object_or_404(source_model(kind).objects.only(*fields), pk=charge_id)
    environment = creation_environment(kind,charge_id,correction_root_id=charge.correction_root_id, real_demo=getattr(charge,'purpose',None)=='demo')
    if (environment == 'production') != (data.get('confirm_real_payment') is True):
        raise ValidationError({'detail':'Confirma expresamente el entorno y el importe del pago antes de continuar.'})
    client = client_for_environment(environment)
    order,nonce = reserve(user,kind,charge_id,data,fingerprint(client.api_key),environment=environment)
    if nonce is None:
        return order,True
    callback = ORIGIN+f'/api/pagos/flow/confirmacion/{order.pk}/?'+urlencode({'nonce':nonce})
    try:
        result = client.create_payment(str(order.pk),order.amount,order.payer_email,callback,ORIGIN+'/pagos/flow/retorno/')
    except FlowError as error:
        if error.audit_code == EMAIL_REJECTION:
            return reject_email_creation(order.pk), False
        return failure(order.pk,error.audit_code,action='creation_unconfirmed'),False
    return attach_created(order.pk,result),False


@transaction.atomic
def record_verified(order_id, result, token=None):
    lock_financial_writes()
    order = FlowOrder.objects.select_for_update().get(pk=order_id)
    mismatched = (result['reference']!=str(order.pk) or result['amount']!=order.amount or
                  source(order).amount!=order.amount or
                  (order.flow_id is not None and order.flow_id!=result['flow_id']) or
                  (order.token is not None and token is not None and not hmac.compare_digest(order.token,token)) or
                  FlowOrder.objects.filter(flow_id=result['flow_id'],environment=order.environment).exclude(pk=order.pk).exists())
    if mismatched:
        if order.state not in ('paid','excess'):
            order.state='review';order.save(update_fields=['state','updated_at'])
        event(order,'mismatch','payment_identity')
        return order,False
    if order.state in ('paid','excess'):
        if result['status']!=2:
            event(order,'stale_status','confirmed_payment_preserved')
        return order,result['status']==2
    order.flow_id=result['flow_id']
    if token and not order.token:
        if FlowOrder.objects.filter(token=token,environment=order.environment).exclude(pk=order.pk).exists():
            event(order,'mismatch','token_identity');return order,False
        order.token=token
    if result['status']==2:
        from .charge_cancellations import cancelled
        was_cancelled = cancelled(source(order))
        existing = PaymentCredit.objects.filter(**source_filter(order)).first()
        order.state='paid' if not was_cancelled and (existing is None or existing.order_id==order.pk) else 'excess'
        order.active=False
        order.save()
        if existing is None and not was_cancelled:
            PaymentCredit.objects.create(order=order,amount=order.amount,**source_filter(order))
        event(order,'verified_paid' if order.state=='paid' else 'verified_excess')
    elif result['status'] in (3,4):
        order.state='rejected' if result['status']==3 else 'cancelled';order.active=False
        order.save();event(order,'verified_'+order.state)
    else:
        order.state='pending'
        order.save();event(order,'verified_pending')
    return order,True


def verify_order(order, *, token=None):
    if token is None and order.flow_id is None and order.token is None and order.state == 'rejected' and order.events.filter(
            action='creation_rejected', code__in=(EMAIL_REJECTION, 'reviewed_email')).exists():
        return order, True
    try:
        client = client_for_environment(order.environment)
        if fingerprint(client.api_key)!=order.merchant_digest:
            raise FlowError('merchant_changed')
        selected = token or order.token
        result = client.payment_status(str(order.pk),token=selected)
    except FlowError as error:
        return failure(order.pk,error.audit_code),False
    return record_verified(order.pk,result,selected)


def credit_exists(row, kind):
    cached = getattr(row,'payment_recorded',None)
    if cached is not None:
        return cached
    return PaymentCredit.objects.filter(**{kind+'_charge_id':row.pk}).exists()


def credit_transfer_id(row, kind):
    if hasattr(row, 'recorded_transfer_id'):
        return row.recorded_transfer_id
    return PaymentCredit.objects.filter(**{kind+'_charge_id':row.pk}).values_list('transfer_id',flat=True).first()


def credit_production(row, kind):
    cached = getattr(row,'recorded_production',None)
    if cached is not None:
        return cached
    return PaymentCredit.objects.filter(**{kind+'_charge_id':row.pk},order__environment='production').exists()
