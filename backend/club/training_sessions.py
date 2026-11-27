"""DEC-ENT-01/02/03. Session scheduling, authorized reads and atomic cancellation."""
from uuid import uuid4
from django.db import IntegrityError, transaction
from django.db.models import Exists, OuterRef, Q, Subquery
from django.utils import timezone
from rest_framework.exceptions import APIException, PermissionDenied
from accounts.models import User, UserRole
from config.time_display import format_club_datetime
from .models import (CancellationRecipient, EnrollmentChange, Guardianship, Notice, StudentGroupPeriod,
                     TrainingSession, TrainingSessionChange, TrainingSessionCommand)
from .notice_views import active_assignments, require_current_teaching_assignment
from .student_identity import command_digest
from .views import readable_students


class SessionConflict(APIException):
    status_code = 409


def eligible_periods(at, group_id):
    state = EnrollmentChange.objects.filter(enrollment_id=OuterRef('enrollment_id'), effective_at__lte=at
        ).order_by('-effective_at', '-created_at', '-pk').values('after_status')[:1]
    return StudentGroupPeriod.objects.filter(group_id=group_id, starts_at__lte=at,
        enrollment__starts_at__lte=at).filter(Q(ends_at__isnull=True) | Q(ends_at__gt=at)
        ).filter(Q(enrollment__ends_at__isnull=True) | Q(enrollment__ends_at__gt=at)
        ).annotate(state_at_start=Subquery(state)).filter(state_at_start='habilitada')


def readable_sessions(user):
    rows = TrainingSession.objects.all()
    if user.role == UserRole.SUPER_ADMIN:
        return rows
    if user.role == UserRole.TEACHER:
        return rows.filter(group_id__in=active_assignments(user, timezone.now()).values('group_id'))
    if user.role != UserRole.GUARDIAN:
        raise PermissionDenied('No tienes permiso para consultar entrenamientos.')
    # The nested reference is the scheduled start of the outer TrainingSession.
    state = EnrollmentChange.objects.filter(enrollment_id=OuterRef('enrollment_id'),
        effective_at__lte=OuterRef(OuterRef('starts_at'))).order_by('-effective_at', '-created_at', '-pk').values('after_status')[:1]
    periods = StudentGroupPeriod.objects.filter(group_id=OuterRef('group_id'), starts_at__lte=OuterRef('starts_at'),
        enrollment__starts_at__lte=OuterRef('starts_at'), student_id__in=readable_students(user).values('pk')
        ).filter(Q(ends_at__isnull=True) | Q(ends_at__gt=OuterRef('starts_at'))
        ).filter(Q(enrollment__ends_at__isnull=True) | Q(enrollment__ends_at__gt=OuterRef('starts_at'))
        ).annotate(state_at_start=Subquery(state)).filter(state_at_start='habilitada')
    return rows.filter(Exists(periods))


def public_actor(user):
    return 'Administración' if user.role == UserRole.SUPER_ADMIN else user.get_full_name().strip() or 'Docente'


def session_data(row, user):
    return {'id': str(row.pk), 'group_id': row.group_id, 'group_name': row.group.name,
        'starts_at': row.starts_at.isoformat(), 'ends_at': row.ends_at.isoformat(),
        'starts_at_display': format_club_datetime(row.starts_at), 'ends_at_display': format_club_datetime(row.ends_at),
        'created_at': row.created_at.isoformat(), 'created_by_name': public_actor(row.created_by),
        'status': row.status, 'status_name': row.get_status_display(), 'revision': row.revision,
        'attendance_confirmed': row.attendance_confirmed_at is not None,
        'cancelled_at_display': format_club_datetime(row.cancelled_at),
        'cancelled_by_name': public_actor(row.cancelled_by) if row.cancelled_by else None,
        'cancellation_reason': row.cancellation_reason,
        'can_cancel': user.role in (UserRole.SUPER_ADMIN, UserRole.TEACHER)
            and row.status == 'scheduled' and row.attendance_confirmed_at is None}


def locked_operator(user):
    actor = User.objects.select_for_update(no_key=True).filter(pk=user.pk, is_active=True,
        role__in=[UserRole.SUPER_ADMIN, UserRole.TEACHER]).first()
    if actor is None:
        raise PermissionDenied('No tienes permiso para gestionar entrenamientos.')
    return actor


def authorize_group(actor, group_id):
    if actor.role == UserRole.TEACHER:
        require_current_teaching_assignment(actor, group_id)


def replay(actor, request_id, action, data, session_id=None):
    previous = TrainingSessionCommand.objects.select_related('session__group', 'session__created_by', 'session__cancelled_by'
        ).filter(actor=actor, request_id=request_id).first()
    if previous:
        authorize_group(actor, previous.session.group_id)
        if previous.action != action or previous.payload_digest != command_digest(data) or (
                session_id is not None and previous.session_id != session_id):
            raise SessionConflict('Este envío ya fue utilizado con otros datos.')
        return previous.session


@transaction.atomic
def create_session(user, data):
    actor = locked_operator(user)
    authorize_group(actor, data['group_id'])
    existing = replay(actor, data['request_id'], 'created', data)
    if existing:
        return existing, False
    try:
        with transaction.atomic():
            row = TrainingSession.objects.create(group_id=data['group_id'], starts_at=data['starts_at'],
                ends_at=data['ends_at'], created_by=actor)
    except IntegrityError as error:
        if getattr(error.__cause__, 'constraint_name', None) == 'club_session_unique_scheduled' or (
                getattr(getattr(error.__cause__, 'diag', None), 'constraint_name', None) == 'club_session_unique_scheduled'):
            raise SessionConflict('Ya existe un entrenamiento programado para ese grupo y horario.') from None
        raise
    TrainingSessionChange.objects.create(session=row, actor=actor, action='created', effective_at=row.created_at,
        changes={'group_id': row.group_id, 'starts_at': row.starts_at.isoformat(), 'ends_at': row.ends_at.isoformat()})
    TrainingSessionCommand.objects.create(session=row, actor=actor, request_id=data['request_id'], action='created', payload_digest=command_digest(data))
    return row, True


def locked_session(actor, session_id):
    row = TrainingSession.objects.select_for_update(of=('self',)).select_related('group','created_by','cancelled_by').filter(pk=session_id).first()
    if row is None:
        raise PermissionDenied('No tienes permiso para consultar este entrenamiento.')
    authorize_group(actor, row.group_id)
    return row


def lock_for_attendance(actor, session_id):
    # The future attendance writer must share this row lock with cancellation.
    actor = locked_operator(actor)
    if actor.role != UserRole.TEACHER:
        raise PermissionDenied('Solo una docente autorizada registra la asistencia.')
    row = locked_session(actor, session_id)
    if row.status != 'scheduled':
        raise SessionConflict('No se registra asistencia en un entrenamiento cancelado.')
    return row


@transaction.atomic
def cancel_session(user, session_id, data):
    actor = locked_operator(user)
    row = locked_session(actor, session_id)
    existing = replay(actor, data['request_id'], 'cancelled', data, session_id)
    if existing:
        return existing
    if row.status != 'scheduled' or row.attendance_confirmed_at is not None or row.revision != data['revision']:
        raise SessionConflict('El entrenamiento cambió, ya fue cancelado o tiene asistencia confirmada. Actualiza antes de continuar.')
    now = timezone.now()
    students = eligible_periods(row.starts_at, row.group_id).values('student_id')
    links = list(Guardianship.objects.filter(student_id__in=students, guardian__is_active=True,
        guardian__role=UserRole.GUARDIAN, can_view=True, revoked_at__isnull=True, starts_at__lte=now
        ).filter(Q(ends_at__isnull=True) | Q(ends_at__gt=now)).values_list('guardian_id','student_id').distinct())
    notice = Notice.objects.create(author=actor, request_id=uuid4(), scope='group', group_id=row.group_id,
        is_urgent=True, title='Entrenamiento cancelado',
        body=f'{row.group.name} · {format_club_datetime(row.starts_at)}. Motivo: {data["reason"]}. No se ha programado una recuperación automática.')
    CancellationRecipient.objects.bulk_create([CancellationRecipient(notice=notice, guardian_id=guardian, student_id=student)
        for guardian, student in links])
    row.status = 'cancelled'; row.cancelled_at = now; row.cancelled_by = actor
    row.cancellation_reason = data['reason']; row.cancellation_notice = notice; row.revision += 1
    row.save(update_fields=['status','cancelled_at','cancelled_by','cancellation_reason','cancellation_notice','revision'])
    TrainingSessionChange.objects.create(session=row, actor=actor, action='cancelled', effective_at=now,
        changes={'before':'scheduled','after':'cancelled','reason':data['reason'],'notice_id':str(notice.pk)})
    TrainingSessionCommand.objects.create(session=row, actor=actor, request_id=data['request_id'], action='cancelled', payload_digest=command_digest(data))
    from .notice_push import enqueue_notice
    enqueue_notice(notice)
    return row
