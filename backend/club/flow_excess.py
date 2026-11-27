"""Follow-up and completed refund evidence for verified, uncredited Flow payments.

An excess payment never becomes a second credit. No gateway request or money
movement happens here; full return evidence closes the administrative case.
"""
from django.core.paginator import Paginator, EmptyPage
from django.db import transaction
from django.db.models import Sum
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied, ValidationError, NotFound
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from accounts.models import User, UserRole
from accounts.pending_registration_views import StrictInputSerializer
from config.time_display import club_timezone, format_club_datetime
from .models import FlowOrder, PaymentCredit, PaymentRefund, PaymentRefundEvent, FlowExcessReviewEvent
from .notice_views import NoticeBaseView
from .payment_refunds import RefundInput, refund_data, validate_refund_evidence
from .student_identity import command_digest
from .tariffs import lock_financial_writes
from .training_sessions import SessionConflict


def require_root(user, *, lock=False):
    rows = User.objects.select_for_update(no_key=True) if lock else User.objects
    actor = rows.filter(pk=user.pk, is_active=True, role=UserRole.SUPER_ADMIN).first()
    if actor is None:
        raise PermissionDenied('Solo Administración puede conciliar pagos excedentes.')
    return actor


def excess_order(order_id, *, lock=False):
    rows = FlowOrder.objects.select_for_update() if lock else FlowOrder.objects
    order = get_object_or_404(rows, pk=order_id)
    if (order.state != 'excess' or order.currency != 'CLP' or not order.flow_id or
            not order.events.filter(action='verified_excess').exists() or
            PaymentCredit.objects.filter(order=order).exists()):
        raise SessionConflict('Este intento no es un pago excedente verificado y sin acreditar.')
    return order


def excess_summary(order):
    total = getattr(order, 'excess_refunded_total', None)
    if total is None:
        total = order.excess_refunds.aggregate(total=Sum('amount'))['total'] or 0
    closed = total == order.amount
    return {'refunded_amount':total, 'remaining_amount':order.amount-total,
            'closed':closed, 'verification':'administrative',
            'status_name':'Resuelto · devolución total registrada' if closed else
                          'Devolución parcial · requiere seguimiento' if total else 'Pendiente de conciliación'}


def review_data(row):
    return {'id':row.pk, 'note':row.note, 'actor_name':'Administración',
            'recorded_at_display':format_club_datetime(row.created_at)}


class ReviewInput(StrictInputSerializer):
    request_id = serializers.UUIDField()
    note = serializers.CharField(max_length=300, trim_whitespace=True)


@transaction.atomic
def record_review(user, order_id, data):
    lock_financial_writes()
    actor = require_root(user, lock=True)
    digest = command_digest({'order_id':str(order_id), **data})
    previous = FlowExcessReviewEvent.objects.filter(actor=actor, request_id=data['request_id']).first()
    if previous:
        if previous.payload_digest != digest:
            raise SessionConflict('Este envío ya se utilizó con otros datos.')
        return previous, True
    order = excess_order(order_id, lock=True)
    if excess_summary(order)['closed']:
        raise SessionConflict('Este caso ya tiene registrada su devolución total.')
    return FlowExcessReviewEvent.objects.create(order=order, actor=actor, note=data['note'],
        request_id=data['request_id'], payload_digest=digest), False


@transaction.atomic
def record_excess_refund(user, order_id, data):
    lock_financial_writes()
    actor = require_root(user, lock=True)
    digest = command_digest({'order_id':str(order_id), 'scope':'excess', **data})
    previous = PaymentRefund.objects.filter(recorded_by=actor, request_id=data['request_id']).first()
    if previous:
        if previous.payload_digest != digest:
            raise SessionConflict('Este envío ya se utilizó con otros datos.')
        return previous, True
    order = excess_order(order_id, lock=True)
    confirmed_at = order.events.filter(action='verified_excess').order_by('created_at','pk').first().created_at
    reference_key = validate_refund_evidence(order, data, timezone.localtime(confirmed_at, club_timezone()).date())
    total = excess_summary(order)['refunded_amount']
    if total != data['expected_refunded_amount']:
        raise SessionConflict('Las devoluciones cambiaron. Actualiza antes de continuar.')
    if data['amount'] > order.amount-total:
        raise ValidationError('Las devoluciones no pueden superar el pago excedente recibido.')
    row = PaymentRefund.objects.create(excess_order=order, amount=data['amount'],
        reference=data['reference'].strip(), reference_key=reference_key, environment=order.environment,
        refunded_on=data['refunded_on'], reason=data['reason'], recorded_by=actor,
        request_id=data['request_id'], payload_digest=digest)
    PaymentRefundEvent.objects.create(refund=row, actor=actor)
    return row, False


class CaseQuery(StrictInputSerializer):
    review_page = serializers.IntegerField(min_value=1, required=False, default=1)
    refund_page = serializers.IntegerField(min_value=1, required=False, default=1)


def history_page(rows, page_number, serialize):
    paginator = Paginator(rows, 20)
    try:
        page = paginator.page(page_number)
    except EmptyPage:
        raise NotFound('Página no disponible.') from None
    return {'results':[serialize(row) for row in page], 'page':page.number,
            'count':paginator.count, 'has_next':page.has_next()}


class ExcessCaseView(NoticeBaseView):
    permission_classes = [IsAuthenticated]
    http_method_names = ['get','head','options']

    def get(self, request, order_id):
        require_root(request.user)
        query = CaseQuery(data=request.query_params); query.is_valid(raise_exception=True)
        order = excess_order(order_id)
        charge = order.monthly_charge if order.monthly_charge_id else order.extraordinary_charge
        confirmed_at = order.events.filter(action='verified_excess').order_by('created_at','pk').first().created_at
        return Response({'id':str(order.pk), 'amount':order.amount, 'currency':'CLP',
            'student_name':charge.student.display_name,
            'concept':'Mensualidad ordinaria' if order.monthly_charge_id else charge.concept,
            'environment':order.environment, 'is_test':order.environment == 'sandbox',
            'flow_order_number':str(order.flow_id), 'summary':excess_summary(order),
            'confirmed_on':timezone.localtime(confirmed_at, club_timezone()).date().isoformat(),
            'server_date':timezone.localdate(timezone=club_timezone()).isoformat(),
            'reviews':history_page(order.excess_reviews.order_by('-created_at','-pk'),
                query.validated_data['review_page'], review_data),
            'refunds':history_page(order.excess_refunds.order_by('-recorded_at','-pk'),
                query.validated_data['refund_page'], lambda row:refund_data(row, administrative=True))})


class ExcessReviewView(ExcessCaseView):
    http_method_names = ['post','options']

    def post(self, request, order_id):
        if request.query_params: raise ValidationError('Solicitud no válida.')
        require_root(request.user)
        data = ReviewInput(data=request.data); data.is_valid(raise_exception=True)
        row, repeated = record_review(request.user, order_id, data.validated_data)
        return Response({'id':str(order_id), 'review':review_data(row), 'replayed':repeated}, status=200 if repeated else 201)


class ExcessRefundView(ExcessCaseView):
    http_method_names = ['post','options']

    def post(self, request, order_id):
        if request.query_params: raise ValidationError('Solicitud no válida.')
        require_root(request.user)
        data = RefundInput(data=request.data); data.is_valid(raise_exception=True)
        row, repeated = record_excess_refund(request.user, order_id, data.validated_data)
        return Response({'id':str(order_id), 'refund':refund_data(row, administrative=True),
            'replayed':repeated}, status=200 if repeated else 201)
