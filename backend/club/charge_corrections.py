"""Replace an unpaid amount atomically; never edit issuance or move money."""
from datetime import timedelta

from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from accounts.pending_registration_views import StrictInputSerializer
from accounts.views import IsClubSuperAdmin
from config.time_display import club_timezone, format_club_datetime
from . import charge_cancellations as cancellations
from .models import MonthlyCharge, MonthlyChargeEvent, ExtraordinaryChargeEvent, PaymentCredit, FlowOrder
from .notice_views import NoticeBaseView
from .student_identity import command_digest
from .tariffs import lock_financial_writes
from .training_sessions import SessionConflict
from .tariff_views import CLPField


def correction_data(row, *, administrative=True):
    replacement = getattr(row, 'replacement', None)
    if row.correction_of_id is None and replacement is None:
        return None
    result = {
        'replaces_id': str(row.correction_of_id) if row.correction_of_id else None,
        'replacement_id': str(replacement.pk) if replacement else None,
    }
    if administrative and row.correction_of_id:
        result.update(reason=row.correction_reason, at=format_club_datetime(row.issued_at),
                      actor_name='Administración')
    return result


def replay(row, actor, data, digest):
    replacement = type(row).objects.filter(correction_of=row, issued_by=actor,
                                           request_id=data['request_id']).first()
    if replacement is None or replacement.payload_digest != digest:
        raise SessionConflict('La solicitud no corresponde a esta corrección. Actualiza los cobros.')
    return replacement


def guard_correction_lineage(row):
    """A late payment for an older version must stop collection on its successor."""
    if row.correction_root_id is None:
        return
    family = type(row).objects.filter(Q(pk=row.correction_root_id) |
        Q(correction_root_id=row.correction_root_id)).exclude(pk=row.pk).values('pk')
    field = 'monthly_charge_id__in' if isinstance(row, MonthlyCharge) else 'extraordinary_charge_id__in'
    if (PaymentCredit.objects.filter(**{field:family}).exists() or
        FlowOrder.objects.filter(**{field:family}).exclude(state__in=['rejected','cancelled']).exists()):
        raise SessionConflict('Un cobro anterior de esta corrección tiene un pago o intento pendiente de revisar. Administración debe conciliarlo antes de continuar.')


@transaction.atomic
def prepare(user, kind, identifier, data, digest):
    lock_financial_writes()
    actor = cancellations.root(user)
    row, _ = cancellations.target(kind, identifier)
    collision = type(row).objects.filter(issued_by=actor, request_id=data['request_id']).first()
    if collision and (collision.correction_of_id != row.pk or collision.payload_digest != digest):
        raise SessionConflict('Este identificador ya se utilizó para otro cobro.')
    if row.amount != data['expected_amount']:
        raise SessionConflict('El importe consultado cambió. Actualiza antes de corregir.')
    if kind == 'extraordinary' and row.purpose == 'demo':
        raise ValidationError('Una demostración real tiene importe fijo de $351. Anula el cobro si corresponde y registra otra demostración.')
    if row.amount == data['amount']:
        raise ValidationError('El monto corregido debe ser distinto del original.')
    if kind == 'extraordinary' and data['amount'] == 0:
        raise ValidationError('Un extraordinario debe ser mayor que cero; para retirarlo utiliza Anular cobro.')
    guard_correction_lineage(row)
    receipt, orders = cancellations.prepare(user, kind, identifier, data, digest)
    return (replay(row, actor, data, digest) if receipt else None), orders


@transaction.atomic
def finish(user, kind, identifier, data, digest, proofs):
    lock_financial_writes()
    actor = cancellations.root(user)
    row, _ = cancellations.target(kind, identifier)
    if row.amount != data['expected_amount']:
        raise SessionConflict('El importe consultado cambió. Actualiza antes de corregir.')
    guard_correction_lineage(row)
    _, repeated = cancellations.finish(user, kind, identifier, data, digest, proofs)
    if repeated:
        return replay(row, actor, data, digest), True
    today = timezone.localdate(timezone=club_timezone())
    due = max(row.due_date, today + timedelta(days=5))
    common = dict(student=row.student, amount=data['amount'], due_date=due,
                  issued_by=actor, request_id=data['request_id'], payload_digest=digest,
                  correction_of=row, correction_reason=data['reason'],
                  correction_root_id=row.correction_root_id or row.pk)
    if kind == 'monthly':
        snapshot = {**row.snapshot, 'source': 'correction', 'amount': data['amount'],
                    'base_amount': data['amount'], 'due_date': due.isoformat(),
                    'late_issue': today > row.nominal_due_date,
                    'issuance_origin': 'correction', 'correction_of': str(row.pk),
                    'corrected_from_amount': row.amount, 'original_source': row.snapshot['source']}
        replacement = type(row).objects.create(**common, enrollment=row.enrollment, month=row.month,
            group=row.group, tariff=row.tariff, tariff_revision=row.tariff_revision,
            base_amount=data['amount'], covered_from=row.covered_from, covered_days=row.covered_days,
            days_in_month=row.days_in_month, due_day=row.due_day,
            nominal_due_date=row.nominal_due_date, snapshot=snapshot)
        MonthlyChargeEvent.objects.create(charge=replacement, actor=actor)
    else:
        replacement = type(row).objects.create(**common, concept=row.concept, concept_key=row.concept_key,
            purpose=row.purpose, period=row.period, reason=row.reason, timing=row.timing,
            collection_month=row.collection_month)
        ExtraordinaryChargeEvent.objects.create(charge=replacement, actor=actor)
    return replacement, False


def correct_charge(user, kind, identifier, data):
    digest = command_digest({'operation':'correct', 'kind':kind, 'charge_id':str(identifier), **data})
    previous, orders = prepare(user, kind, identifier, data, digest)
    if previous:
        return previous, True
    proofs = cancellations.verify_closed_orders(orders)
    return finish(user, kind, identifier, data, digest, proofs)


class CorrectionInput(StrictInputSerializer):
    request_id = serializers.UUIDField()
    expected_amount = CLPField(min_value=0, max_value=2147483647)
    amount = CLPField(min_value=0, max_value=2147483647)
    reason = serializers.CharField(max_length=300, trim_whitespace=True)


class ChargeCorrectionView(NoticeBaseView):
    permission_classes = [IsAuthenticated, IsClubSuperAdmin]
    http_method_names = ['post']

    def post(self, request, kind, charge_id):
        if request.query_params:
            raise ValidationError('Solicitud no válida.')
        data = CorrectionInput(data=request.data)
        data.is_valid(raise_exception=True)
        row, repeated = correct_charge(request.user, kind, charge_id, data.validated_data)
        return Response({'correction': {'original_id':str(charge_id), 'replacement_id':str(row.pk),
            'kind':kind, 'amount':row.amount, 'previous_amount':data.validated_data['expected_amount'],
            'reason':row.correction_reason, 'due_date':row.due_date.isoformat(),
            'at':format_club_datetime(row.issued_at), 'actor_name':'Administración'},
            'replayed':repeated}, status=200 if repeated else 201)
