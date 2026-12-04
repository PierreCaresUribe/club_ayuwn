"""Manual authorized concepts, kept separate from ordinary issued monthly debt."""
import unicodedata
from calendar import monthrange
from datetime import date
from datetime import datetime, time, timedelta
from decimal import Decimal, ROUND_HALF_UP
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.db.models import Q
from django.utils import timezone
from .models import ExtraordinaryCharge, ExtraordinaryChargeEvent, MonthlyCharge, MonthlyTariff, Enrollment, Student, StudentGroupPeriod
from .monthly_charges import billing_now, locked_root
from .student_identity import command_digest
from .tariffs import lock_financial_writes
from .training_sessions import SessionConflict
from config.time_display import club_timezone, format_club_datetime


def collection_dates(timing, due_day, *, today=None):
    today = today or timezone.localdate(billing_now(),club_timezone())
    if timing == 'immediate': return today.replace(day=1), today
    month = date(today.year + (today.month == 12), 1 if today.month == 12 else today.month + 1, 1)
    return month, month.replace(day=min(due_day,monthrange(month.year,month.month)[1]))


@transaction.atomic
def entry_suggestion(user, student_id, period):
    """Optional orientation only; register_extraordinary never enforces this amount."""
    lock_financial_writes(); locked_root(user)
    student=get_object_or_404(Student.objects.select_for_update(),pk=student_id)
    unavailable=lambda message:{'amount':None,'is_binding':False,'message':message}
    if MonthlyCharge.objects.filter(student=student,month=period).exists() or ExtraordinaryCharge.objects.filter(student=student,period=period,purpose='entry').exists():
        return unavailable('Ya existe un cobro de ingreso o una mensualidad para ese período. Consulta el registro antes de crear otro.')
    today=timezone.localdate(billing_now(),club_timezone())
    if period>today.replace(day=1):return unavailable('Consulta el ingreso cuando la matrícula haya comenzado.')
    days=monthrange(period.year,period.month)[1]
    start=datetime.combine(period,time.min,tzinfo=club_timezone())
    end=datetime.combine(period.replace(day=days)+timedelta(days=1),time.min,tzinfo=club_timezone())
    enrollments=list(Enrollment.objects.filter(student=student,starts_at__lt=end).filter(Q(ends_at__isnull=True)|Q(ends_at__gt=start)))
    if len(enrollments)!=1 or enrollments[0].status!='habilitada':
        return unavailable('La matrícula del período requiere revisión. Puedes registrar únicamente el monto autorizado.')
    enrollment=enrollments[0];entered=timezone.localdate(enrollment.starts_at,club_timezone())
    if entered<=period or entered>today:
        return unavailable('No consta un ingreso parcial vigente en ese mes. Revisa el concepto y el monto autorizado.')
    tariff=MonthlyTariff.objects.filter(student=student,month=period,amount__isnull=False).first()
    source='student'
    basis='individual';basis_label='Tarifa individual excepcional del mes'
    if tariff is None:
        membership=StudentGroupPeriod.objects.filter(student=student,enrollment=enrollment,starts_at__lte=enrollment.starts_at).filter(Q(ends_at__isnull=True)|Q(ends_at__gt=enrollment.starts_at)).select_related('group').first()
        group=membership.group if membership else student.current_group
        if group is None:return unavailable('No hay grupo de referencia ni tarifa configurada para orientar el monto. Puedes usar el importe autorizado.')
        basis='historical_group' if membership else 'current_group_reference'
        basis_label=(f'Tarifa de {group.name} al ingresar' if membership else f'Referencia con {group.name}, grupo actual; historial de ingreso incompleto')
        tariff=MonthlyTariff.objects.filter(group_id=group.pk,month=period).first();source='group'
        if tariff is None:return unavailable(f'Falta configurar la tarifa de {group.name} para {period.strftime("%m/%Y")}. Configura el monto del grupo una sola vez; no hace falta una excepción individual.')
    if tariff is None:return unavailable('Falta la tarifa del mes para orientar el monto. Puedes registrar el importe autorizado.')
    covered=days-entered.day+1
    amount=int((Decimal(tariff.amount)*covered/days).quantize(Decimal('1'),rounding=ROUND_HALF_UP))
    return {'amount':amount,'is_binding':False,'base_amount':tariff.amount,'covered_days':covered,
        'days_in_month':days,'source':source,'period':period.strftime('%Y-%m'),
        'basis':basis,'basis_label':basis_label,
        'message':'Sugerencia por días calendario; no obliga a usar ese monto. Administración confirma el importe autorizado.' if amount>0 else 'La referencia es cero. No se sugiere generar un cobro; cualquier importe distinto debe estar autorizado.'}


def extraordinary_data(row, user, *, today=None):
    from .charge_corrections import correction_data
    from .charge_cancellations import cancellation_data
    from .flow_payments import credit_exists, credit_transfer_id, credit_production
    today = today or timezone.localdate(timezone=club_timezone())
    paid = credit_exists(row,'extraordinary')
    transfer_id = credit_transfer_id(row,'extraordinary') if paid else None
    transferred = transfer_id is not None
    real = paid and credit_production(row,'extraordinary')
    cancellation = cancellation_data(row)
    state = 'cancelled' if cancellation else 'paid' if paid else 'scheduled' if today < row.collection_month else 'overdue' if today > row.due_date else 'pending'
    return {'id':str(row.pk),'kind':'extraordinary','student_id':row.student_id,'student_name':row.student.display_name,
        'concept':row.concept,'purpose':row.purpose,'period':row.period.strftime('%Y-%m'),'amount':row.amount,
        'timing':row.timing,'collection_month':row.collection_month.strftime('%Y-%m'),
        'due_date':row.due_date.isoformat(),'status':state,
        'status_name':{'cancelled':'Anulada','paid':'Pagado · transferencia de prueba' if transferred else 'Pagado · Flow real' if real else 'Pagado en pruebas','scheduled':'Programado','overdue':'Vencido','pending':'Pendiente'}[state],
        'cancellation':cancellation if user.role=='super_admin' else None,
        'can_cancel':user.role=='super_admin' and not paid and not cancellation,
        'can_correct':user.role=='super_admin' and row.purpose!='demo' and not paid and not cancellation,
        'correction':correction_data(row, administrative=user.role=='super_admin'),
        'payment_method':'bank_transfer' if transferred else 'flow_production' if real else 'flow_sandbox' if paid else None,
        'transfer_id':str(transfer_id) if transferred and user.role=='super_admin' else None,
        'reason':row.reason if user.role=='super_admin' else None,
        'issuer_name':'Administración','issued_at_display':format_club_datetime(row.issued_at),
        'payable':today>=row.collection_month and not paid and not cancellation,'can_pay_online':False,'payment_is_test':paid and not real}


@transaction.atomic
def register_extraordinary(user, data):
    lock_financial_writes(); actor=locked_root(user)
    student=get_object_or_404(Student.objects.select_for_update(),pk=data['student_id'])
    digest=command_digest(data)
    prior=ExtraordinaryCharge.objects.select_related('student').filter(issued_by=actor,request_id=data['request_id']).first()
    if prior:
        if prior.payload_digest!=digest:raise SessionConflict('El envío ya se utilizó con otros datos.')
        return prior,True
    if data['purpose']=='demo':
        from rest_framework.exceptions import ValidationError
        from .flow_environment import automatic_demo_available
        if data['amount']!=351 or data['timing']!='immediate':
            raise ValidationError('La demostración real requiere exactamente $351 y cobro inmediato.')
        if not automatic_demo_available():
            raise ValidationError('Los cobros reales de demostración no están habilitados. Actualiza o consulta a Administración.')
    key=' '.join(unicodedata.normalize('NFKC',data['concept']).casefold().split())
    if data['purpose']=='entry' and (MonthlyCharge.objects.filter(student=student,month=data['period']).exists()
            or ExtraordinaryCharge.objects.filter(student=student,period=data['period'],purpose='entry').exists()):
        raise SessionConflict('Ya existe un cobro de ingreso o una mensualidad para ese período. No se puede duplicar: requiere una corrección autorizada y auditada.')
    if ExtraordinaryCharge.objects.filter(student=student,period=data['period'],concept_key=key).exists():
        raise SessionConflict('Ese concepto ya fue registrado para la alumna y el período. Consulta el cobro existente; no lo dupliques como corrección.')
    month,due=collection_dates(data['timing'],data['due_day'])
    if month!=data['expected_collection_month']:
        raise SessionConflict('El mes de cobro cambió desde que abriste el formulario. Actualiza antes de registrar.')
    row=ExtraordinaryCharge.objects.create(student=student,concept=data['concept'],concept_key=key,purpose=data['purpose'],
        period=data['period'],amount=data['amount'],reason=data['reason'],timing=data['timing'],
        collection_month=month,due_date=due,issued_by=actor,request_id=data['request_id'],payload_digest=digest)
    ExtraordinaryChargeEvent.objects.create(charge=row,actor=actor)
    return row,False
