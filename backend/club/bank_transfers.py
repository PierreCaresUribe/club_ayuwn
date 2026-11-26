"""A verified manual transfer is independent of Flow and never calls its API."""
import re

from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from accounts.models import User, UserRole
from config.time_display import club_timezone, format_club_datetime
from .flow_payments import OPEN_STATES, source_model
from .models import BankTransfer, BankTransferEvent, PaymentCredit, FlowOrder
from .student_identity import command_digest
from .tariffs import lock_financial_writes
from .training_sessions import SessionConflict
from .charge_cancellations import cancelled


def transfer_data(row):
    credit = row.credit
    return {'id':str(row.pk), 'amount':row.amount, 'currency':'CLP',
        'reference':row.reference, 'received_on':row.received_on.isoformat(),
        'verified_at_display':format_club_datetime(row.verified_at),
        'verified_by_name':'Administración', 'verified_by_id':row.verified_by_id,
        'is_test':True, 'method':'bank_transfer',
        'kind':'monthly' if credit.monthly_charge_id else 'extraordinary',
        'charge_id':str(credit.monthly_charge_id or credit.extraordinary_charge_id)}


def transfer_preview(kind, charge_id):
    if kind not in ('monthly', 'extraordinary'):
        raise ValidationError('Tipo de cobro no válido.')
    charge = get_object_or_404(source_model(kind).objects.select_related('student'), pk=charge_id)
    target = {kind+'_charge':charge}
    today = timezone.localdate(timezone=club_timezone())
    month = charge.month if kind == 'monthly' else charge.collection_month
    reason = ('Este cobro está anulado y no admite pagos.' if cancelled(charge) else
        'El concepto no tiene un importe pendiente.' if charge.amount <= 0 else
        'Este concepto ya tiene un pago registrado.' if PaymentCredit.objects.filter(**target).exists() else
        'El concepto está programado para otro mes.' if month > today.replace(day=1) else
        'Hay un intento de Flow pendiente o incierto; debe conciliarse primero.'
        if FlowOrder.objects.filter(**target, state__in=OPEN_STATES).exists() else '')
    return {'server_date':today.isoformat(), 'can_register':not bool(reason), 'message':reason,
        'charge':{'id':str(charge.pk), 'kind':kind, 'amount':charge.amount,
                  'student_name':charge.student.display_name}}


@transaction.atomic
def confirm_transfer(user, kind, charge_id, data):
    lock_financial_writes()
    actor = User.objects.select_for_update(no_key=True).filter(
        pk=user.pk, is_active=True, role=UserRole.SUPER_ADMIN).first()
    if actor is None:
        raise PermissionDenied('Solo el Súper Admin puede verificar transferencias.')
    if kind not in ('monthly', 'extraordinary'):
        raise ValidationError('Tipo de cobro no válido.')
    if data['verified_received'] is not True:
        raise ValidationError('Debes verificar el ingreso en la cuenta del club, no solo un comprobante.')
    today = timezone.localdate(timezone=club_timezone())
    if data['received_on'] > today:
        raise ValidationError('La fecha de recepción no puede estar en el futuro.')
    reference = data['reference'].strip()
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9 ./_-]{0,99}', reference):
        raise ValidationError('Revisa la referencia bancaria; usa letras, números, espacios, puntos o guiones.')
    reference_key = ' '.join(reference.upper().split())
    digest = command_digest({'kind':kind, 'charge_id':str(charge_id), **data})
    previous = BankTransfer.objects.filter(verified_by=actor, request_id=data['request_id']).first()
    if previous:
        if previous.payload_digest != digest:
            raise SessionConflict('Este identificador ya se utilizó con otros datos.')
        return previous, True
    charge = get_object_or_404(source_model(kind).objects.select_for_update(), pk=charge_id)
    target = {kind+'_charge':charge}
    if cancelled(charge): raise SessionConflict('Este cobro está anulado y no admite pagos.')
    from .charge_corrections import guard_correction_lineage
    guard_correction_lineage(charge)
    if data['amount'] != charge.amount or charge.amount <= 0:
        raise ValidationError('La transferencia debe cubrir exactamente el importe pendiente del concepto.')
    month = charge.month if kind == 'monthly' else charge.collection_month
    if month > today.replace(day=1):
        raise SessionConflict('El concepto está programado para otro mes.')
    if PaymentCredit.objects.filter(**target).exists():
        raise SessionConflict('Este concepto ya tiene un pago registrado.')
    if FlowOrder.objects.filter(**target, state__in=OPEN_STATES).exists():
        raise SessionConflict('Hay un intento de Flow pendiente o incierto. Debe conciliarse antes de registrar una transferencia.')
    if BankTransfer.objects.filter(received_on=data['received_on'], reference_key=reference_key,
                                   amount=data['amount']).exists():
        raise SessionConflict('Esa operación bancaria ya fue registrada. Revisa referencia, fecha e importe.')
    row = BankTransfer.objects.create(amount=charge.amount, reference=reference,
        reference_key=reference_key, received_on=data['received_on'], verified_by=actor,
        request_id=data['request_id'], payload_digest=digest)
    PaymentCredit.objects.create(transfer=row, amount=row.amount, **target)
    BankTransferEvent.objects.create(transfer=row, actor=actor)
    return row, False
