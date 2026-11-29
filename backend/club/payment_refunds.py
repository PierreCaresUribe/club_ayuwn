"""Record completed refunds checked by Administration in Flow, without calling Flow."""
import re

from django.db import transaction
from django.db.models import Sum
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from accounts.models import User, UserRole
from accounts.pending_registration_views import StrictInputSerializer
from config.time_display import club_timezone, format_club_datetime
from .models import PaymentCredit, PaymentRefund, PaymentRefundEvent, FlowOrder
from .notice_views import NoticeBaseView
from .student_identity import command_digest
from .tariff_views import CLPField, paginate
from .tariffs import lock_financial_writes
from .training_sessions import SessionConflict


def summary(amount, refunded, count):
    return {'refunded_amount':refunded, 'retained_amount':amount-refunded, 'refund_count':count,
        'status_name':'Devolución total registrada' if refunded == amount else
                      'Devolución parcial registrada' if refunded else 'Sin devoluciones registradas'}


def refund_data(row, *, administrative):
    result = {'id':str(row.pk), 'amount':row.amount, 'currency':'CLP',
        'refunded_on':row.refunded_on.isoformat(), 'recorded_at_display':format_club_datetime(row.recorded_at),
        'recorded_by_name':'Administración', 'verification':'administrative',
        'is_test':row.environment == 'sandbox'}
    if administrative:
        result.update(reference=row.reference, reason=row.reason)
    return result


def validate_refund_evidence(order, data, paid_on):
    if data['verified_completed'] is not True:
        raise ValidationError('Comprueba en Flow la devolución completada y su correspondencia con este pago.')
    today = timezone.localdate(timezone=club_timezone())
    if not paid_on <= data['refunded_on'] <= today:
        raise ValidationError('La fecha debe estar entre la confirmación del pago y hoy.')
    reference = data['reference'].strip()
    if re.fullmatch(r'[0-9]{1,30}', reference) is None or int(reference) <= 0:
        raise ValidationError('Ingresa el número de reembolso de Flow, sin enlaces ni tokens.')
    reference_key = str(int(reference))
    if PaymentRefund.objects.filter(environment=order.environment, reference_key=reference_key).exists():
        raise SessionConflict('Este reembolso de Flow ya fue registrado. Revisa el historial.')
    return reference_key


@transaction.atomic
def record_refund(user, order_id, data):
    lock_financial_writes()
    actor = User.objects.select_for_update(no_key=True).filter(pk=user.pk, is_active=True,
        role=UserRole.SUPER_ADMIN).first()
    if actor is None:
        raise PermissionDenied('Solo Administración puede registrar devoluciones.')
    digest = command_digest({'order_id':str(order_id), **data})
    previous = PaymentRefund.objects.filter(recorded_by=actor, request_id=data['request_id']).first()
    if previous:
        if previous.payload_digest != digest:
            raise SessionConflict('Este identificador ya se utilizó con otros datos.')
        return previous, True
    if data['verified_completed'] is not True:
        raise ValidationError('Comprueba en Flow la devolución completada y su correspondencia con este pago.')
    # Only the immutable credited payment qualifies; no pending, excess or transfer operation.
    # PaymentCredit is append-only for this role. Its row never changes; the
    # financial advisory lock already serializes concurrent refund totals.
    # SELECT FOR UPDATE would unnecessarily require UPDATE on this evidence.
    payment = get_object_or_404(PaymentCredit.objects, order_id=order_id)
    order = get_object_or_404(FlowOrder.objects.select_for_update(), pk=order_id)
    if order.state != 'paid' or order.amount != payment.amount or order.currency != 'CLP':
        raise SessionConflict('Este pago necesita revisión antes de registrar una devolución.')
    paid_on = timezone.localtime(payment.created_at, club_timezone()).date()
    reference = data['reference'].strip()
    reference_key = validate_refund_evidence(order, data, paid_on)
    refunded = payment.refunds.aggregate(total=Sum('amount'))['total'] or 0
    if refunded != data['expected_refunded_amount']:
        raise SessionConflict('Las devoluciones cambiaron. Actualiza antes de continuar.')
    if data['amount'] > payment.amount - refunded:
        raise ValidationError('Las devoluciones no pueden superar el importe pagado.')
    row = PaymentRefund.objects.create(payment=payment, amount=data['amount'], reference=reference,
        reference_key=reference_key, environment=order.environment, refunded_on=data['refunded_on'],
        reason=data['reason'], recorded_by=actor, request_id=data['request_id'], payload_digest=digest)
    PaymentRefundEvent.objects.create(refund=row, actor=actor)
    return row, False


class RefundInput(StrictInputSerializer):
    request_id = serializers.UUIDField()
    amount = CLPField(min_value=1, max_value=2147483647)
    expected_refunded_amount = CLPField(min_value=0, max_value=2147483647)
    reference = serializers.CharField(max_length=30, trim_whitespace=True)
    refunded_on = serializers.DateField()
    reason = serializers.CharField(max_length=300, trim_whitespace=True)
    verified_completed = serializers.BooleanField()

    def validate_verified_completed(self, value):
        if self.initial_data.get('verified_completed') is not True:
            raise serializers.ValidationError('Debes comprobar la devolución completada en Flow.')
        return value


class RefundQuery(StrictInputSerializer):
    page = serializers.IntegerField(min_value=1, required=False)


class PaymentRefundView(NoticeBaseView):
    permission_classes = [IsAuthenticated]
    http_method_names = ['get','post','head','options']

    def get(self, request, order_id):
        from .monthly_charge_views import FinancialPermission
        from .payment_history import payment_rows, payment_data
        if not FinancialPermission().has_permission(request, self):
            raise PermissionDenied('No tienes autorización para consultar devoluciones.')
        query = RefundQuery(data=request.query_params); query.is_valid(raise_exception=True)
        payment = get_object_or_404(payment_rows(request.user,private=True), order_id=order_id)
        response = paginate(request,self,payment.refunds.order_by('-recorded_at','-pk'),
            lambda row:refund_data(row,administrative=request.user.role == UserRole.SUPER_ADMIN))
        response.data.update(payment=payment_data(payment,request.user,detail=True),
            server_date=timezone.localdate(timezone=club_timezone()).isoformat())
        return response

    def post(self, request, order_id):
        if request.query_params: raise ValidationError('Solicitud no válida.')
        if request.user.role != UserRole.SUPER_ADMIN:
            raise PermissionDenied('Solo Administración puede registrar devoluciones.')
        serializer = RefundInput(data=request.data); serializer.is_valid(raise_exception=True)
        row,repeated = record_refund(request.user,order_id,serializer.validated_data)
        return Response({'refund':refund_data(row,administrative=True), 'order_id':str(order_id),
                         'replayed':repeated},status=200 if repeated else 201)
