"""HU04: complete confirmation, RC01 eligibility and CA04.12 corrections."""
from datetime import timedelta
from django.db import transaction
from django.utils import timezone
from django.utils.crypto import constant_time_compare
from rest_framework.exceptions import PermissionDenied
from accounts.models import UserRole
from config.time_display import format_club_datetime, time_context
from .models import AttendanceChange, AttendanceRecord, AttendanceSubmission, TrainingSessionCommand
from .student_identity import command_digest
from .training_sessions import (SessionConflict, eligible_periods, lock_for_attendance, public_actor,
                                readable_sessions, replay, session_data)
from .views import readable_students
from .absence_notices import session_notices


def readable_session(user, session_id):
    row = readable_sessions(user).select_related('group','created_by','cancelled_by').filter(pk=session_id).first()
    if row is None:
        raise PermissionDenied('No tienes permiso para consultar esta asistencia.')
    return row


def roster_state(session):
    periods = list(eligible_periods(session.starts_at, session.group_id).select_related('student').order_by('student_id'))
    digest = command_digest({'session':str(session.pk), 'start':session.starts_at.isoformat(),
        'eligible':[(item.student_id,str(item.enrollment_id),item.pk) for item in periods]})
    return periods, digest


def record_data(record, user, session):
    return {'id':str(record.pk),'student_id':record.student_id,'display_name':record.student.display_name,
        'status':record.status,'revision':record.revision,
        'author_name':public_actor(record.submission.author),'updated_by_name':public_actor(record.updated_by),
        'updated_at_display':format_club_datetime(record.updated_at),
        'justification_applicable':record.justification_applicable,
        'can_correct':user.role == UserRole.TEACHER and session.status == 'scheduled'}


def roster_data(session, user):
    now = timezone.now(); deadline = session.ends_at + timedelta(hours=2)
    submission = AttendanceSubmission.objects.select_related('author').filter(session=session).first()
    if session.attendance_confirmed_at is not None and submission is None:
        raise SessionConflict('El cierre de asistencia requiere revisión administrativa.')
    periods, digest = roster_state(session) if submission is None else ([], None)
    records = AttendanceRecord.objects.filter(submission_id=session.pk).select_related('student','submission__author','updated_by').order_by('student__display_name','student_id')
    allowed = None
    if user.role == UserRole.GUARDIAN:
        allowed = set(readable_students(user).values_list('pk',flat=True))
        records = records.filter(student_id__in=allowed)
    if submission:
        items = [record_data(record,user,session) for record in records]
    elif session.status == 'cancelled':
        items = []
    else:
        items = [{'id':None,'student_id':period.student_id,'display_name':period.student.display_name,'status':None,
                  'revision':None,'can_correct':False,'justification_applicable':False}
                 for period in periods if allowed is None or period.student_id in allowed]
        items.sort(key=lambda item:(item['display_name'],item['student_id']))
    can_confirm = user.role == UserRole.TEACHER and session.status == 'scheduled' and submission is None and bool(periods) and session.starts_at <= now <= deadline
    if session.status == 'cancelled': message = 'Entrenamiento cancelado: no genera ausencias.'
    elif submission: message = 'Asistencia confirmada.'
    elif now < session.starts_at: message = 'La asistencia se confirma desde el inicio del entrenamiento.'
    elif now > deadline: message = 'Terminó el plazo ordinario de registro: dos horas después del término.'
    elif not periods: message = 'No hay alumnas elegibles registradas para el inicio de esta clase. Revisa los datos con Administración.'
    else: message = 'Sin confirmar: una marca pendiente no significa ausencia.'
    notices=session_notices(user,session,[item['student_id'] for item in items])
    for item in items:
        context=notices[item['student_id']]
        item['absence_notices']=context['items'];item['absence_notice_count']=context['count']
        if not context['count']:state,text='none',None
        elif session.status=='cancelled':state,text='cancelled','Aviso informativo; la clase está cancelada y no genera ausencia.'
        elif item['status']=='present':state,text='not_applicable','Aviso informativo; la marca actual es Presente.'
        elif item['status']=='absent':state,text='applicable','Aviso asociado a ausencia registrada; la marca sigue siendo Ausente.'
        else:state,text='pending','Aviso informativo; la asistencia sigue sin confirmar.'
        item['absence_notice_state']=state;item['absence_notice_message']=text
    return {'session':session_data(session,user),'confirmed':submission is not None,
        'confirmed_at_display':format_club_datetime(submission.confirmed_at) if submission else None,
        'author_name':public_actor(submission.author) if submission else None,
        'records':items,'can_confirm':can_confirm,'message':message,
        'roster_token':digest if user.role == UserRole.TEACHER else None,
        'entry_deadline_display':format_club_datetime(deadline), **time_context(now)}


@transaction.atomic
def confirm_attendance(user, session_id, data):
    session = lock_for_attendance(user, session_id)
    if replay(user,data['request_id'],'confirmed',data,session.pk):
        return session
    if session.attendance_confirmed_at is not None or session.revision != data['revision']:
        raise SessionConflict('La asistencia o el entrenamiento cambiaron. Actualiza la lista.')
    now = timezone.now()
    if not session.starts_at <= now <= session.ends_at + timedelta(hours=2):
        raise SessionConflict('El registro ordinario está permitido desde el inicio hasta dos horas después del término.')
    periods, digest = roster_state(session)
    if not periods or not constant_time_compare(digest,data['roster_token']):
        raise SessionConflict('La lista de alumnas elegibles cambió o no está disponible. Actualiza antes de confirmar.')
    marks = {item['student_id']:item['status'] for item in data['records']}
    if set(marks) != {item.student_id for item in periods}:
        raise SessionConflict('Debes resolver la lista completa, sin agregar ni omitir alumnas. Actualiza antes de confirmar.')
    submission = AttendanceSubmission.objects.create(session=session,author=user,confirmed_at=now,roster_digest=digest)
    records = AttendanceRecord.objects.bulk_create([AttendanceRecord(submission=submission,student_id=period.student_id,
        enrollment_id=period.enrollment_id,group_period=period,status=marks[period.student_id],updated_by=user,updated_at=now)
        for period in periods])
    AttendanceChange.objects.bulk_create([AttendanceChange(record=record,actor=user,before_status=None,after_status=record.status,
        action='confirmed',reason='Confirmación inicial de asistencia',effective_at=now) for record in records])
    session.attendance_confirmed_at = now;session.revision += 1
    session.save(update_fields=['attendance_confirmed_at','revision'])
    TrainingSessionCommand.objects.create(actor=user,session=session,request_id=data['request_id'],action='confirmed',payload_digest=command_digest(data))
    return session


def readable_record(user, record_id):
    record = AttendanceRecord.objects.select_related('student','submission__author','updated_by').filter(pk=record_id).first()
    if record is None:
        raise PermissionDenied('No tienes permiso para consultar esta marca.')
    session = readable_session(user,record.submission_id)
    if user.role == UserRole.GUARDIAN and not readable_students(user).filter(pk=record.student_id).exists():
        raise PermissionDenied('No tienes permiso para consultar esta marca.')
    return record, session


@transaction.atomic
def correct_attendance(user, record_id, data):
    # Read the class identifier without exposing data; the lock enforces current teacher authorization.
    session_id = AttendanceRecord.objects.filter(pk=record_id).values_list('submission_id',flat=True).first()
    if session_id is None:
        raise PermissionDenied('No tienes permiso para corregir esta marca.')
    session = lock_for_attendance(user,session_id)
    record = AttendanceRecord.objects.select_for_update(of=('self',)).select_related('student','submission__author','updated_by').get(pk=record_id)
    payload = {**data,'record_id':str(record_id)}
    if replay(user,data['request_id'],'corrected',payload,session.pk):
        return record, session
    if session.attendance_confirmed_at is None or record.revision != data['revision']:
        raise SessionConflict('La asistencia cambió desde que la abriste. Actualiza antes de corregir.')
    if record.status == data['status']:
        raise SessionConflict('La marca ya tiene ese valor. Actualiza antes de continuar.')
    now = timezone.now();before = record.status
    record.status = data['status'];record.revision += 1;record.updated_at = now;record.updated_by = user
    record.save(update_fields=['status','revision','updated_at','updated_by'])
    AttendanceChange.objects.create(record=record,actor=user,before_status=before,after_status=record.status,
        action='corrected',reason=data['reason'],effective_at=now)
    TrainingSessionCommand.objects.create(actor=user,session=session,request_id=data['request_id'],action='corrected',payload_digest=command_digest(payload))
    return record, session
