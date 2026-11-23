"""HU09 configuration only. No invoices, balances or payment orders are created."""
from django.db import connection, transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied

from accounts.models import User, UserRole
from config.time_display import format_club_datetime
from .models import MonthlyTariff, Student, TariffChange, TrainingGroup
from .student_identity import command_digest
from .training_sessions import SessionConflict


def tariff_data(row):
    return {'id': str(row.pk), 'kind': 'student' if row.student_id else 'group',
        'target_id': row.student_id or row.group_id,
        'target_name': row.student.display_name if row.student_id else row.group.name,
        'month': row.month.strftime('%Y-%m'), 'amount': row.amount,
        'revision': row.revision, 'updated_at_display': format_club_datetime(row.updated_at)}


def effective_tariff(student, month):
    """Preview for a supplied group and month, not a historical invoice calculation."""
    individual = MonthlyTariff.objects.filter(student=student, month=month).first()
    if individual is not None and individual.amount is not None:
        return {'amount': individual.amount, 'source': 'student', 'tariff_id': str(individual.pk),
                'revision': individual.revision}
    group = MonthlyTariff.objects.filter(group_id=student.current_group_id, student__isnull=True, month=month).first() if student.current_group_id else None
    if group:
        return {'amount': group.amount, 'source': 'group', 'tariff_id': str(group.pk), 'revision': group.revision}
    return {'amount': None, 'source': 'missing', 'tariff_id': None, 'revision': None}


def lock_financial_writes():
    # Small MVP: serialize configuration and issuance before taking row locks.
    # This also protects absence/creation of an individual override during issue.
    with connection.cursor() as cursor:
        cursor.execute('SELECT pg_advisory_xact_lock(%s)', [792420180517])


@transaction.atomic
def configure_tariff(user, data):
    lock_financial_writes()
    actor = User.objects.select_for_update(no_key=True).filter(pk=user.pk, is_active=True, role=UserRole.SUPER_ADMIN).first()
    if actor is None:
        raise PermissionDenied('Solo Administración puede configurar tarifas.')
    kind = data['kind']
    target_model = Student if kind == 'student' else TrainingGroup
    # Parent lock serializes first creation as well as updates by different admins.
    target = get_object_or_404(target_model.objects.select_for_update(), pk=data['target_id'])
    previous = TariffChange.objects.select_related('tariff__student', 'tariff__group').filter(actor=actor, request_id=data['request_id']).first()
    if previous:
        if previous.payload_digest != command_digest(data):
            raise SessionConflict('Este envío ya se utilizó con otros datos.')
        return previous.tariff, previous, True
    selector = {kind: target, 'month': data['month']}
    tariff = MonthlyTariff.objects.select_for_update().filter(**selector).first()
    if data['revision'] != (tariff.revision if tariff else 0):
        raise SessionConflict('La tarifa cambió. Actualiza antes de guardar.')
    before = tariff.amount if tariff else None
    if before == data['amount']:
        raise SessionConflict('No hay un cambio de monto que registrar.')
    if tariff is None:
        tariff = MonthlyTariff(**selector, amount=data['amount'], updated_at=timezone.now())
        tariff.save()
    else:
        tariff.amount = data['amount']; tariff.revision += 1; tariff.updated_at = timezone.now()
        tariff.save(update_fields=['amount', 'revision', 'updated_at'])
    event = TariffChange.objects.create(tariff=tariff, actor=actor, request_id=data['request_id'],
        payload_digest=command_digest(data), revision=tariff.revision, before_amount=before,
        after_amount=tariff.amount, reason=data['reason'])
    return tariff, event, False
