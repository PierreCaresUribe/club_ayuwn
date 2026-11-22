"""HU07 read model: per-student attendance, explicit denominator and exclusions."""
from datetime import date, datetime, time, timedelta
from decimal import Decimal, ROUND_HALF_UP
from django.db.models import Case, CharField, Count, Exists, OuterRef, Q, Subquery, Value, When, Window
from django.utils import timezone
from django.db.models.functions import TruncDate
from rest_framework import serializers
from rest_framework.exceptions import NotFound
from rest_framework.response import Response
from rest_framework.utils.urls import replace_query_param
from config.time_display import club_timezone, format_club_datetime, time_context
from .evaluations import authorized_student
from .models import AbsenceNotice, AttendanceRecord, EnrollmentChange, StudentGroupPeriod, TrainingSession
from .notice_views import active_assignments
from .student_categories import category_data
from accounts.models import UserRole

PAGE_SIZE = 20
LABELS = {'present':'Presente', 'absent':'Ausente', 'pending':'Sin confirmar',
          'cancelled':'Cancelada', 'future':'Programada', 'review':'Requiere revisión'}


class ProgressQuery(serializers.Serializer):
    from_date = serializers.DateField(required=False)
    to_date = serializers.DateField(required=False)
    page = serializers.IntegerField(min_value=1, max_value=10000, required=False, default=1)

    def validate(self, data):
        today = self.context['today']
        start = data.get('from_date', today - timedelta(days=29))
        end = data.get('to_date', today)
        if start > end:
            raise serializers.ValidationError('La fecha inicial no puede ser posterior a la final.')
        if start < date(1900, 1, 1) or end > today + timedelta(days=365):
            raise serializers.ValidationError('Selecciona fechas desde 1900 y hasta un año después del día actual del club.')
        if (end - start).days > 365:
            raise serializers.ValidationError('Consulta hasta 366 días por período.')
        return {**data, 'from_date': start, 'to_date': end}


def student_sessions(user, student, start, end, now):
    # Nested references mirror DEC-ENT-02: enrollment/group at scheduled start.
    state = EnrollmentChange.objects.filter(enrollment_id=OuterRef('enrollment_id'),
        effective_at__lte=OuterRef(OuterRef('starts_at'))).order_by('-effective_at','-created_at','-pk').values('after_status')[:1]
    periods = StudentGroupPeriod.objects.filter(student=student, group_id=OuterRef('group_id'),
        starts_at__lte=OuterRef('starts_at'), enrollment__starts_at__lte=OuterRef('starts_at')
        ).filter(Q(ends_at__isnull=True) | Q(ends_at__gt=OuterRef('starts_at'))
        ).filter(Q(enrollment__ends_at__isnull=True) | Q(enrollment__ends_at__gt=OuterRef('starts_at'))
        ).annotate(state_at_start=Subquery(state)).filter(state_at_start='habilitada')
    records = AttendanceRecord.objects.filter(student=student, submission_id=OuterRef('pk'))
    rows = TrainingSession.objects.filter(starts_at__gte=datetime.combine(start,time.min,tzinfo=club_timezone()),
        starts_at__lt=datetime.combine(end+timedelta(days=1),time.min,tzinfo=club_timezone()))
    if user.role == UserRole.TEACHER:
        rows = rows.filter(group_id__in=active_assignments(user,now).values('group_id'))
    # A confirmed mark keeps its stored eligibility evidence after later changes.
    rows = rows.annotate(eligible=Exists(periods), has_mark=Exists(records),
        mark_status=Subquery(records.values('status')[:1]), mark_id=Subquery(records.values('pk')[:1])
        ).filter(Q(eligible=True) | Q(has_mark=True))
    notices=AbsenceNotice.objects.filter(student=student,from_date__lte=OuterRef('class_day'),to_date__gte=OuterRef('class_day'))
    return rows.annotate(class_day=TruncDate('starts_at',tzinfo=club_timezone()),has_absence_notice=Exists(notices),bucket=Case(
        When(status='cancelled',then=Value('cancelled')),
        When(starts_at__gt=now,then=Value('future')),
        When(attendance_confirmed_at__isnull=False,mark_status='present',then=Value('present')),
        When(attendance_confirmed_at__isnull=False,mark_status='absent',then=Value('absent')),
        When(attendance_confirmed_at__isnull=True,has_mark=False,then=Value('pending')),
        default=Value('review'),output_field=CharField()))


def progress_response(request, student_id):
    student = authorized_student(request.user,student_id)
    now = timezone.now(); today = timezone.localdate(now,club_timezone())
    query = ProgressQuery(data=request.query_params,context={'today':today}); query.is_valid(raise_exception=True)
    filters = query.validated_data; page = filters['page']
    rows = student_sessions(request.user,student,filters['from_date'],filters['to_date'],now)
    # One SQL snapshot supplies both paged rows and full-period counters. Never
    # count only the visible page or mix a correction between summary/detail.
    windows = {'total_count':Window(Count('pk'))}
    windows.update({f'{key}_count':Window(Count('pk',filter=Q(bucket=key))) for key in LABELS if key != 'review'})
    rows = list(rows.annotate(**windows).select_related('group').order_by('-starts_at','-pk')[(page-1)*PAGE_SIZE:page*PAGE_SIZE])
    if not rows and page != 1:
        raise NotFound('Página inválida.')
    counts = {key:getattr(rows[0],f'{key}_count') if rows else 0 for key in LABELS if key != 'review'}
    total = rows[0].total_count if rows else 0
    counts['review'] = total - sum(counts.values())
    denominator = counts['present'] + counts['absent']
    percentage = str((Decimal(counts['present'])*100/denominator).quantize(Decimal('0.1'),rounding=ROUND_HALF_UP)) if denominator else None
    base = request.build_absolute_uri()
    return Response({'count':total,
        'next':replace_query_param(base,'page',page+1) if page*PAGE_SIZE<total else None,
        'previous':replace_query_param(base,'page',page-1) if page>1 else None,
        'student':{'id':student.pk,'display_name':student.display_name,
            'group_name':student.current_group.name if student.current_group_id else None, **category_data(student)},
        'period':{'from_date':filters['from_date'].isoformat(),'to_date':filters['to_date'].isoformat(),
            'today':today.isoformat(),'max_days':366},
        'summary':{**counts,'numerator':counts['present'],'denominator':denominator,'percentage':percentage,
            'formula':'Presentes / (presentes + ausentes) × 100',
            'scope_name':'Clases de grupos actualmente autorizados' if request.user.role==UserRole.TEACHER else 'Clases elegibles de esta alumna',
            'exclusions':'Se excluyen canceladas, programadas, sin confirmar y registros que requieren revisión.'},
        'results':[{'id':str(row.pk),'group_name':row.group.name,'starts_at_display':format_club_datetime(row.starts_at),
            'ends_at_display':format_club_datetime(row.ends_at),'status':row.bucket,'status_name':LABELS[row.bucket],
            'included_in_percentage':row.bucket in ('present','absent'),
            'has_absence_notice':row.has_absence_notice,
            'attendance_id':str(row.mark_id) if row.mark_id else None} for row in rows],
        'consulted_at_display':format_club_datetime(now), **time_context(now)})
