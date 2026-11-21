"""HU05: numerical evaluations; own-grade correction only. VP14 stays pending."""
from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied
from accounts.models import User, UserRole
from config.time_display import club_timezone, format_club_datetime, time_context
from .models import Enrollment, Evaluation, EvaluationChange, EvaluationCommand, Student
from .notice_views import active_assignments, require_current_teaching_assignment
from .student_identity import command_digest
from .training_sessions import SessionConflict, public_actor
from .views import readable_students


def authorized_student(user, student_id):
    row = readable_students(user).filter(pk=student_id).first()
    if row is None:
        raise PermissionDenied('No tienes permiso para consultar estas evaluaciones.')
    return row


def visible_evaluations(user, student_id):
    rows = Evaluation.objects.filter(student_id=student_id)
    if user.role == UserRole.TEACHER:
        rows = rows.filter(group_id__in=active_assignments(user, timezone.now()).values('group_id'))
    return rows.select_related('author', 'group')


def readable_evaluation(user, evaluation_id):
    row = Evaluation.objects.filter(pk=evaluation_id).only('student_id').first()
    if row is None:
        raise PermissionDenied('No tienes permiso para consultar esta evaluación.')
    authorized_student(user, row.student_id)
    row = visible_evaluations(user, row.student_id).filter(pk=evaluation_id).first()
    if row is None:
        raise PermissionDenied('No tienes permiso para consultar esta evaluación.')
    return row


def evaluation_data(row, user):
    return {'id': str(row.pk), 'student_id': row.student_id, 'group_name': row.group.name,
        'evaluation_date': row.evaluation_date.isoformat(), 'evaluation_date_display': row.evaluation_date.strftime('%d/%m/%Y'),
        'criterion': row.criterion, 'grade': format(row.grade, '.1f'), 'revision': row.revision,
        'author_name': public_actor(row.author), 'created_at_display': format_club_datetime(row.created_at),
        'updated_at_display': format_club_datetime(row.updated_at),
        'can_correct': user.role == UserRole.TEACHER and row.author_id == user.pk}


def student_context(student, user):
    now = timezone.now()
    return {'student': {'id': student.pk, 'display_name': student.display_name, 'revision': student.revision},
        'can_create': user.role == UserRole.TEACHER and Enrollment.objects.filter(
            student=student, status='habilitada', starts_at__lte=now, ends_at__isnull=True).exists(),
        'today': timezone.localdate(now, club_timezone()).isoformat(), **time_context(now)}


def locked_teacher(user):
    actor = User.objects.select_for_update(no_key=True).filter(pk=user.pk, role=UserRole.TEACHER, is_active=True).first()
    if actor is None:
        raise PermissionDenied('Solo una docente autorizada registra o corrige evaluaciones.')
    return actor


def locked_student(actor, student_id):
    # Match administrative writers: lock student before its assignment/enrollment.
    student = Student.objects.select_for_update(of=('self',)).filter(pk=student_id).first()
    if student is None or not readable_students(actor).filter(pk=student_id).exists():
        raise PermissionDenied('No tienes permiso para evaluar a esta alumna.')
    require_current_teaching_assignment(actor, student.current_group_id)
    return student


def replay(actor, data, action, student_id, evaluation_id=None):
    previous = EvaluationCommand.objects.select_related('evaluation__author', 'evaluation__group').filter(
        actor=actor, request_id=data['request_id']).first()
    if previous is None:
        return None
    require_current_teaching_assignment(actor, previous.evaluation.group_id)
    if previous.action != action or previous.payload_digest != command_digest(data) or (
            previous.evaluation.student_id != student_id) or (
            evaluation_id is not None and previous.evaluation_id != evaluation_id):
        raise SessionConflict('Este envío ya fue utilizado con otros datos.')
    return previous.evaluation


@transaction.atomic
def create_evaluation(user, student_id, data):
    actor = locked_teacher(user)
    student = locked_student(actor, student_id)
    previous = replay(actor, data, 'created', student_id)
    if previous:
        return previous, False
    if student.revision != data['student_revision']:
        raise SessionConflict('La ficha cambió. Actualiza antes de registrar la evaluación.')
    now = timezone.now()
    enrollment = Enrollment.objects.select_for_update().filter(student=student, status='habilitada',
        starts_at__lte=now, ends_at__isnull=True).first()
    if enrollment is None:
        raise SessionConflict('La alumna necesita una matrícula habilitada para una nueva evaluación.')
    row = Evaluation.objects.create(student=student, enrollment=enrollment, group_id=student.current_group_id,
        author=actor, evaluation_date=data['evaluation_date'], criterion=data['criterion'], grade=data['grade'], updated_at=now)
    EvaluationChange.objects.create(evaluation=row, actor=actor, after_grade=row.grade, action='created',
        reason='Registro inicial de evaluación', effective_at=row.created_at)
    EvaluationCommand.objects.create(actor=actor, request_id=data['request_id'], evaluation=row,
        action='created', payload_digest=command_digest(data))
    return row, True


@transaction.atomic
def correct_evaluation(user, evaluation_id, data):
    actor = locked_teacher(user)
    student_id = Evaluation.objects.filter(pk=evaluation_id).values_list('student_id', flat=True).first()
    if student_id is None:
        raise PermissionDenied('No tienes permiso para corregir esta evaluación.')
    locked_student(actor, student_id)
    row = Evaluation.objects.select_for_update(of=('self',)).select_related('author', 'group').get(pk=evaluation_id)
    require_current_teaching_assignment(actor, row.group_id)
    if row.author_id != actor.pk:
        raise PermissionDenied('Solo la docente autora puede corregir esta nota. La corrección ajena sigue pendiente de definición.')
    previous = replay(actor, data, 'corrected', student_id, evaluation_id)
    if previous:
        return previous
    if row.revision != data['revision']:
        raise SessionConflict('La evaluación cambió. Actualiza antes de corregirla.')
    if row.grade == data['grade']:
        raise SessionConflict('La nota ya tiene ese valor. Actualiza antes de continuar.')
    before = row.grade
    row.grade = data['grade']; row.revision += 1; row.updated_at = timezone.now()
    row.save(update_fields=['grade', 'revision', 'updated_at'])
    EvaluationChange.objects.create(evaluation=row, actor=actor, before_grade=before, after_grade=row.grade,
        action='corrected', reason=data['reason'], effective_at=row.updated_at)
    EvaluationCommand.objects.create(actor=actor, request_id=data['request_id'], evaluation=row,
        action='corrected', payload_digest=command_digest(data))
    return row
