"""HU08 approved MVP: informational notices, never attendance mutations."""
from datetime import date, timedelta
from django.db import IntegrityError, transaction
from django.db.models import Count, Exists, F, OuterRef, Q, Window
from django.db.models.functions import RowNumber, TruncDate
from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied
from accounts.models import User, UserRole
from config.time_display import club_timezone, format_club_datetime
from .models import (AbsenceNotice, AbsenceNoticeEvent, Enrollment, Guardianship, Student, StudentGroupPeriod)
from .notice_views import active_assignments
from .student_identity import command_digest
from .training_sessions import SessionConflict
from .views import readable_students


def active_links(user, now):
    return Guardianship.objects.filter(guardian=user, revoked_at__isnull=True, starts_at__lte=now
        ).filter(Q(ends_at__isnull=True)|Q(ends_at__gt=now))


def current_students():
    now=timezone.now()
    return Student.objects.filter(Exists(Enrollment.objects.filter(student_id=OuterRef('pk'),starts_at__lte=now).exclude(status='finalizada')))


def notifying_students(user):
    if user.role!=UserRole.GUARDIAN:return Student.objects.none()
    return current_students().filter(pk__in=active_links(user,timezone.now()).filter(can_justify_absence=True).values('student_id'))


def visible_notices(user):
    rows=AbsenceNotice.objects.all()
    if user.role==UserRole.SUPER_ADMIN:return rows
    if user.role==UserRole.GUARDIAN:
        consultable=readable_students(user).values('pk')
        return rows.filter(Q(student_id__in=consultable)|Q(author=user,student_id__in=notifying_students(user).values('pk')))
    if user.role==UserRole.TEACHER:
        periods=StudentGroupPeriod.objects.filter(student_id=OuterRef('student_id'),
            group_id__in=active_assignments(user,timezone.now()).values('group_id')).annotate(
                first_day=TruncDate('starts_at',tzinfo=club_timezone()),
                last_day=TruncDate(F('ends_at')-timedelta(microseconds=1),tzinfo=club_timezone())
            ).filter(first_day__lte=OuterRef('to_date')).filter(Q(ends_at__isnull=True)|Q(last_day__gte=OuterRef('from_date')))
        return rows.filter(Exists(periods))
    raise PermissionDenied('No tienes permiso para consultar avisos de ausencia.')


def notice_students(user):
    if user.role==UserRole.SUPER_ADMIN:return Student.objects.all()
    if user.role==UserRole.GUARDIAN:
        return Student.objects.filter(Q(pk__in=readable_students(user).values('pk'))|Q(pk__in=notifying_students(user).values('pk')))
    if user.role==UserRole.TEACHER:
        return Student.objects.filter(Q(pk__in=readable_students(user).values('pk'))|Q(pk__in=visible_notices(user).values('student_id')))
    raise PermissionDenied('No tienes permiso para consultar avisos de ausencia.')


def scoped_periods(user,rows):
    if user.role!=UserRole.TEACHER:return {}
    result={row.student_id:[] for row in rows}
    periods=StudentGroupPeriod.objects.filter(student_id__in=result,
        group_id__in=active_assignments(user,timezone.now()).values('group_id')).annotate(
            first_day=TruncDate('starts_at',tzinfo=club_timezone()),
            last_day=TruncDate(F('ends_at')-timedelta(microseconds=1),tzinfo=club_timezone()))
    for period in periods.values('student_id','first_day','last_day'):
        result[period['student_id']].append((period['first_day'],period['last_day']))
    return result


def notice_data(row,user,*,minimal=False,allowed_periods=None,session_day=None):
    if session_day is not None:periods=[(session_day,session_day)]
    elif user.role==UserRole.TEACHER:
        periods=sorted({(max(row.from_date,start),min(row.to_date,end or row.to_date))
            for start,end in (allowed_periods or []) if start<=row.to_date and (end is None or end>=row.from_date)})
    else:periods=[(row.from_date,row.to_date)]
    first=min((start for start,end in periods),default=None);last=max((end for start,end in periods),default=None)
    registered_day=timezone.localdate(row.created_at,club_timezone())
    if first is not None and first>registered_day:timing,name='anticipated','Aviso anticipado'
    elif last is not None and last<registered_day:timing,name='retrospective','Aviso posterior'
    elif first==last==registered_day:timing,name='same_day','Aviso del mismo día'
    else:timing,name='mixed','Aviso de período combinado'
    data={'id':str(row.pk),'student_id':row.student_id,'student_name':row.student.display_name,
        'periods':[{'from_date':start.isoformat(),'to_date':end.isoformat(),
            'from_date_display':start.strftime('%d/%m/%Y'),'to_date_display':end.strftime('%d/%m/%Y')} for start,end in periods],
        'scope_label':'Fecha de esta clase' if session_day else 'Fechas de grupos autorizados' if user.role==UserRole.TEACHER else 'Fechas informadas',
        'reported_at_display':format_club_datetime(row.created_at),
        'author_name':row.author.get_full_name().strip() or 'Apoderado',
        'timing':timing,'timing_name':name,'source':'app'}
    if not minimal:data['reason']=row.reason if user.role==UserRole.SUPER_ADMIN or row.author_id==user.pk else None
    return data


def validate_period(start,end):
    today=timezone.localdate(timezone=club_timezone())
    if start>end:raise serializers.ValidationError('La fecha inicial no puede ser posterior a la final.')
    if start<date(1900,1,1) or end>today+timedelta(days=365) or (end-start).days>365:
        raise serializers.ValidationError('Selecciona hasta 366 días, desde 1900 y hasta un año después del día actual del club.')


@transaction.atomic
def register_notice(user,data):
    # Student first matches tutela replacement/reentry order; NO KEY actor lock
    # preserves FK concurrency without granting any administrative capability.
    student=Student.objects.select_for_update().filter(pk=data['student_id']).first()
    actor=User.objects.select_for_update(no_key=True).filter(pk=user.pk,is_active=True,role=UserRole.GUARDIAN).first()
    if student is None or actor is None:raise PermissionDenied('No tienes permiso para avisar ausencias de esta alumna.')
    now=timezone.now()
    links=list(active_links(actor,now).select_for_update().filter(student=student,can_justify_absence=True).order_by('pk'))
    if not links or not current_students().filter(pk=student.pk).exists():
        raise PermissionDenied('Necesitas tutela vigente y facultad para justificar ausencias.')
    previous=AbsenceNotice.objects.select_related('author','student').filter(author=actor,request_id=data['request_id']).first()
    if previous:
        if previous.payload_digest!=command_digest(data):raise SessionConflict('Este envío ya fue utilizado con otros datos.')
        return previous,False
    if student.birth_date and data['from_date']<student.birth_date:
        raise serializers.ValidationError('Las fechas no son compatibles con la ficha. Revisa el período con Administración.')
    try:
        with transaction.atomic():
            row=AbsenceNotice.objects.create(student=student,author=actor,guardianship=links[0],
                from_date=data['from_date'],to_date=data['to_date'],reason=data['reason'],
                request_id=data['request_id'],payload_digest=command_digest(data))
    except IntegrityError as error:
        if getattr(getattr(error.__cause__,'diag',None),'constraint_name',None)=='club_absence_unique_period':
            raise SessionConflict('Ya registraste un aviso para esta alumna y esas fechas. Consulta el aviso existente.') from None
        raise
    AbsenceNoticeEvent.objects.create(notice=row,actor=actor,effective_at=row.created_at)
    return row,True


def session_notices(user,session,student_ids):
    day=timezone.localdate(session.starts_at,club_timezone())
    rows=AbsenceNotice.objects.filter(student_id__in=student_ids,from_date__lte=day,to_date__gte=day)
    if user.role==UserRole.GUARDIAN:rows=rows.filter(pk__in=visible_notices(user).values('pk'))
    # Caller already authorized this class and its roster. This also covers
    # frozen historical attendance evidence after a later transfer/withdrawal.
    result={student_id:{'items':[],'count':0} for student_id in student_ids}
    rows=rows.annotate(total=Window(Count('pk'),partition_by=[F('student_id')]),
        position=Window(RowNumber(),partition_by=[F('student_id')],order_by=[F('created_at').desc(),F('pk').desc()])).filter(position__lte=3)
    for row in rows.select_related('student','author').order_by('-created_at','-pk'):
        result[row.student_id]['items'].append(notice_data(row,user,minimal=True,session_day=day))
        result[row.student_id]['count']=row.total
    return result
