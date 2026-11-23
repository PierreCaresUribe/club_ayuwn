"""Manual authorized concepts, kept separate from ordinary issued monthly debt."""
import unicodedata
from calendar import monthrange
from datetime import date
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from .models import ExtraordinaryCharge, ExtraordinaryChargeEvent, MonthlyCharge, Student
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


def extraordinary_data(row, user, *, today=None):
    today = today or timezone.localdate(timezone=club_timezone())
    state = 'scheduled' if today < row.collection_month else 'overdue' if today > row.due_date else 'pending'
    return {'id':str(row.pk),'kind':'extraordinary','student_id':row.student_id,'student_name':row.student.display_name,
        'concept':row.concept,'purpose':row.purpose,'period':row.period.strftime('%Y-%m'),'amount':row.amount,
        'timing':row.timing,'collection_month':row.collection_month.strftime('%Y-%m'),
        'due_date':row.due_date.isoformat(),'status':state,
        'status_name':{'scheduled':'Programado','overdue':'Vencido','pending':'Pendiente'}[state],
        'reason':row.reason if user.role=='super_admin' else None,
        'issuer_name':'Administración','issued_at_display':format_club_datetime(row.issued_at),
        'payable':today>=row.collection_month,'can_pay_online':False}


@transaction.atomic
def register_extraordinary(user, data):
    lock_financial_writes(); actor=locked_root(user)
    student=get_object_or_404(Student.objects.select_for_update(),pk=data['student_id'])
    digest=command_digest(data)
    prior=ExtraordinaryCharge.objects.select_related('student').filter(issued_by=actor,request_id=data['request_id']).first()
    if prior:
        if prior.payload_digest!=digest:raise SessionConflict('El envío ya se utilizó con otros datos.')
        return prior,True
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
