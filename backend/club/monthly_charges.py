"""Supervised HU09 issuance: server calculation, immutable debt, no money movement."""
from calendar import monthrange
from datetime import datetime, time, timedelta

from django.core import signing
from django.db import transaction
from django.db.models import Exists, OuterRef, Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied

from accounts.models import User, UserRole
from config.time_display import club_timezone, format_club_datetime
from .models import Enrollment, EnrollmentChange, Guardianship, MonthlyCharge, MonthlyChargeEvent, MonthlyTariff, Student, StudentGroupPeriod
from .student_identity import command_digest
from .tariffs import lock_financial_writes
from .training_sessions import SessionConflict

PREVIEW_SALT = 'club-monthly-charge-preview-v1'


def billing_now():
    return timezone.now()


def financial_students(user):
    if user.role == UserRole.SUPER_ADMIN:
        return Student.objects.all()
    if user.role != UserRole.GUARDIAN:
        raise PermissionDenied('No tienes permiso para consultar mensualidades.')
    now = timezone.now()
    links = Guardianship.objects.filter(guardian=user, student_id=OuterRef('pk'),
        can_pay=True, revoked_at__isnull=True, starts_at__lte=now).filter(Q(ends_at__isnull=True) | Q(ends_at__gt=now))
    return Student.objects.filter(Exists(links))


def charge_data(row, *, today=None):
    from .charge_corrections import correction_data
    from .charge_cancellations import cancellation_data
    from .flow_payments import credit_exists, credit_transfer_id, credit_production
    today = today or timezone.localdate(timezone=club_timezone())
    paid = credit_exists(row,'monthly')
    transfer_id = credit_transfer_id(row, 'monthly') if paid else None
    transferred = transfer_id is not None
    real = paid and credit_production(row,'monthly')
    cancellation = cancellation_data(row)
    state = 'cancelled' if cancellation else 'paid' if paid else 'no_charge' if row.amount == 0 else 'overdue' if today > row.due_date else 'pending'
    label = 'Anulada' if cancellation else ('Pagado · transferencia de prueba' if transferred else 'Pagado · Flow real' if real else 'Pagado en pruebas') if paid else ('Beca completa' if row.base_amount == 0 else 'Sin cobro por redondeo') if state == 'no_charge' else 'Vencida' if state == 'overdue' else 'Pendiente'
    legacy_prorated = row.covered_days != row.days_in_month or row.amount != row.base_amount
    if state == 'no_charge' and row.correction_of_id:
        label = 'Sin cobro · corregido'
    return {'id': str(row.pk), 'student_id': row.student_id, 'student_name': row.student.display_name,
        'month': row.month.strftime('%Y-%m'), 'base_amount': row.base_amount, 'amount': row.amount,
        'source': row.snapshot['source'], 'covered_from': row.covered_from.isoformat(),
        'covered_days': row.covered_days, 'days_in_month': row.days_in_month,
        'group_name': row.snapshot.get('group_name'), 'nominal_due_date': row.nominal_due_date.isoformat(),
        'due_date': row.due_date.isoformat(), 'due_day': row.due_day,
        'late_issue': row.snapshot['late_issue'], 'status': state, 'status_name': label,
        'issued_at_display': format_club_datetime(row.issued_at), 'issuer_name': 'Administración',
        'payable': row.amount > 0 and not paid and not cancellation, 'can_pay_online': False,'payment_is_test':paid and not real,
        'cancellation':cancellation, 'can_cancel':not paid and not cancellation,
        'can_correct':not paid and not cancellation, 'correction':correction_data(row),
        'payment_method':'bank_transfer' if transferred else 'flow_production' if real else 'flow_sandbox' if paid else None,
        'transfer_id':str(transfer_id) if transferred else None,
        'calculation_kind': 'corrected' if row.correction_of_id else 'legacy_prorated' if legacy_prorated else 'ordinary',
        'calculation_label': 'Monto corregido por Administración' if row.correction_of_id else 'Cálculo anterior conservado' if legacy_prorated else 'Tarifa mensual completa',
        'rounding': 'Regla anterior conservada.' if legacy_prorated else None}


def calculation(student, month, due_day, *, now=None):
    now = now or billing_now(); tz = club_timezone(); today = timezone.localdate(now, tz)
    if month > today.replace(day=1):
        raise SessionConflict('La emisión de un período futuro todavía no está habilitada.')
    days = monthrange(month.year, month.month)[1]
    end = month.replace(day=days)
    start_at = datetime.combine(month, time.min, tzinfo=tz)
    end_at = datetime.combine(end + timedelta(days=1), time.min, tzinfo=tz)
    enrollments = list(Enrollment.objects.filter(student=student, starts_at__lt=end_at).filter(
        Q(ends_at__isnull=True) | Q(ends_at__gt=start_at)).order_by('starts_at','pk'))
    if len(enrollments) != 1:
        raise SessionConflict('Este período no tiene una única matrícula. Requiere revisión antes de emitir.')
    enrollment = enrollments[0]
    if enrollment.status != 'habilitada' or enrollment.ends_at is not None or enrollment.starts_at > now:
        raise SessionConflict('La matrícula está retirada, suspendida o aún no comenzó. Requiere revisión financiera.')
    if EnrollmentChange.objects.filter(enrollment=enrollment, effective_at__gte=start_at,
            effective_at__lt=end_at, after_status='suspendida').exists():
        raise SessionConflict('El período tiene una suspensión no financiera pendiente de revisar.')
    anchor = max(start_at, enrollment.starts_at)
    covered_from = max(month, timezone.localdate(enrollment.starts_at, tz))
    if covered_from > month:
        raise SessionConflict('El ingreso a mitad de mes requiere un cobro extraordinario con monto definido por Administración. La mensualidad ordinaria comienza el mes siguiente.')
    period = StudentGroupPeriod.objects.filter(student=student, enrollment=enrollment,
        starts_at__lte=anchor).filter(Q(ends_at__isnull=True) | Q(ends_at__gt=anchor)).select_related('group').first()
    individual = MonthlyTariff.objects.filter(student=student, month=month).first()
    if individual is not None and individual.amount is not None:
        tariff, source = individual, 'student'
    else:
        if period is None:
            raise SessionConflict('Falta historial de grupo al inicio del período. No se emitirá un cobro estimado.')
        tariff = MonthlyTariff.objects.filter(group=period.group, month=month).first()
        source = 'group'
    if tariff is None:
        raise SessionConflict('Falta configurar la tarifa de este mes antes de emitir.')
    covered_days = days
    amount = tariff.amount
    nominal = month.replace(day=min(due_day, days))
    late = today > nominal
    due = today + timedelta(days=5) if late else nominal
    return {'student_id': student.pk, 'student_revision': student.revision,
        'enrollment_id': str(enrollment.pk), 'enrollment_starts_at': enrollment.starts_at.isoformat(),
        'month': month.isoformat(), 'group_id': period.group_id if period else None,
        'group_name': period.group.name if period else None, 'group_period_id': period.pk if period else None,
        'source': source, 'tariff_id': str(tariff.pk), 'tariff_revision': tariff.revision,
        'base_amount': tariff.amount, 'amount': amount, 'covered_from': covered_from.isoformat(),
        'covered_days': covered_days, 'days_in_month': days, 'due_day': due_day,
        'nominal_due_date': nominal.isoformat(), 'due_date': due.isoformat(), 'late_issue': late,
        'calculated_on': today.isoformat(), 'rounding': 'NOT_APPLICABLE', 'version': 2}


def locked_root(user):
    actor = User.objects.select_for_update(no_key=True).filter(pk=user.pk, is_active=True, role=UserRole.SUPER_ADMIN).first()
    if actor is None:
        raise PermissionDenied('Solo Administración puede emitir mensualidades.')
    return actor


@transaction.atomic
def preview_charge(user, student_id, month, due_day):
    lock_financial_writes(); actor = locked_root(user)
    student = get_object_or_404(Student.objects.select_for_update(), pk=student_id)
    existing = MonthlyCharge.objects.filter(student=student, month=month, replacement__isnull=True).select_related('student','replacement').first()
    if existing:
        return {'can_issue': False, 'existing': charge_data(existing), 'message': 'La mensualidad ya fue emitida. No se duplicará.'}
    try:
        result = calculation(student, month, due_day)
    except SessionConflict as error:
        return {'can_issue': False, 'message': str(error.detail), 'existing': None}
    token = signing.dumps({'actor_id': actor.pk, 'calculation': result}, salt=PREVIEW_SALT, compress=True)
    return {'can_issue': True, 'existing': None, 'preview_token': token,
        'calculation': result, 'message': 'Revisa el cálculo antes de emitir. Esta vista previa no crea deuda ni mueve dinero.'}


@transaction.atomic
def issue_charge(user, student_id, data, *, origin='supervised'):
    lock_financial_writes(); actor = locked_root(user)
    student = get_object_or_404(Student.objects.select_for_update(), pk=student_id)
    digest = command_digest({'student_id': student_id, **data})
    previous = MonthlyCharge.objects.select_related('student').filter(issued_by=actor, request_id=data['request_id']).first()
    if previous:
        if previous.payload_digest != digest:
            raise SessionConflict('El envío ya se utilizó con otros datos.')
        return previous, True
    try:
        payload = signing.loads(data['preview_token'], salt=PREVIEW_SALT, max_age=600)
    except signing.BadSignature:
        raise SessionConflict('La vista previa venció o no es válida. Consulta una nueva.') from None
    expected = payload.get('calculation', {})
    if payload.get('actor_id') != actor.pk or expected.get('student_id') != student_id:
        raise SessionConflict('La vista previa no corresponde a esta operación.')
    from datetime import date
    month = date.fromisoformat(expected['month'])
    if MonthlyCharge.objects.filter(student=student, month=month).exists():
        raise SessionConflict('La mensualidad ya fue emitida. Actualiza para consultar el registro existente.')
    result = calculation(student, month, expected['due_day'])
    if result != expected:
        raise SessionConflict('La tarifa, matrícula, grupo o fecha cambió. Revisa una nueva vista previa.')
    row = MonthlyCharge.objects.create(student=student, enrollment_id=result['enrollment_id'], month=month,
        group_id=result['group_id'], tariff_id=result['tariff_id'], tariff_revision=result['tariff_revision'],
        base_amount=result['base_amount'], amount=result['amount'], covered_from=result['covered_from'],
        covered_days=result['covered_days'], days_in_month=result['days_in_month'], due_day=result['due_day'],
        nominal_due_date=result['nominal_due_date'], due_date=result['due_date'],
        snapshot={**result, 'issuance_origin': origin},
        issued_by=actor, request_id=data['request_id'], payload_digest=digest)
    MonthlyChargeEvent.objects.create(charge=row, actor=actor)
    # DateField values supplied as ISO strings are normalized for this response.
    row.refresh_from_db()
    return row, False
