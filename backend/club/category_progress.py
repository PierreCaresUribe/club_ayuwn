"""HU05: explicit teacher category decisions, never inferred from grades."""
from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied
from accounts.models import UserRole
from config.time_display import format_club_datetime, time_context
from .evaluations import locked_student, locked_teacher
from .models import CategoryChangeCommand, Enrollment, StudentCategory, StudentChange
from .student_categories import category_data, category_options
from .student_identity import command_digest
from .training_sessions import SessionConflict, public_actor


def category_context(student, user):
    now = timezone.now()
    enabled = Enrollment.objects.filter(student=student, status='habilitada', starts_at__lte=now, ends_at__isnull=True).exists()
    return {'student': {'id': student.pk, 'display_name': student.display_name, 'revision': student.revision,
            'group_id': student.current_group_id, **category_data(student)},
        'categories': category_options(), 'can_change': user.role == UserRole.TEACHER and student.category is not None and enabled,
        **time_context(now)}


def public_category(value):
    if not isinstance(value, dict) or value.get('code') not in StudentCategory.values:
        return None
    code = value['code']
    return {'code': code, 'name': StudentCategory(code).label}


def history_data(event, user):
    # Deliberate projection: never return profile/enrollment/tutela JSON here.
    change = event.changes['category']
    if change.get('origin') == 'teacher':
        source, label = 'teacher', 'Decisión docente'
    elif 'confirmation' in event.changes:
        source, label = 'reentry', 'Confirmación externa de reingreso'
    elif change.get('before') is None:
        source, label = 'initial', 'Categoría inicial'
    else:
        source, label = 'record', 'Registro de categoría'
    return {'id': event.pk, 'before': public_category(change.get('before')), 'after': public_category(change.get('after')),
        'source': source, 'source_name': label, 'actor_name': public_actor(event.actor),
        'reason': change.get('reason') if user.role != UserRole.GUARDIAN else None,
        'created_at_display': format_club_datetime(event.created_at)}


@transaction.atomic
def change_category(user, student_id, data):
    actor = locked_teacher(user)
    student = locked_student(actor, student_id)
    previous = CategoryChangeCommand.objects.select_related('change').filter(actor=actor, request_id=data['request_id']).first()
    if previous:
        if previous.change.student_id != student_id or previous.payload_digest != command_digest(data):
            raise SessionConflict('Este envío ya fue utilizado con otros datos.')
        return student
    if student.revision != data['revision']:
        raise SessionConflict('La ficha cambió. Actualiza antes de cambiar la categoría.')
    enrollment = Enrollment.objects.select_for_update().filter(student=student, status='habilitada',
        starts_at__lte=timezone.now(), ends_at__isnull=True).first()
    if enrollment is None:
        raise SessionConflict('La alumna necesita matrícula habilitada para cambiar su categoría.')
    if student.category is None:
        raise SessionConflict('Administración debe registrar primero la categoría inicial confirmada.')
    if student.category == data['category']:
        raise SessionConflict('La alumna ya tiene esa categoría. Actualiza antes de continuar.')
    before = {'code': student.category, 'name': student.get_category_display()}
    student.category = data['category']; student.revision += 1
    student.save(update_fields=['category', 'revision'])
    event = StudentChange.objects.create(actor=actor, student=student, changes={'category': {
        'before': before, 'after': {'code': student.category, 'name': student.get_category_display()},
        'reason': data['reason'], 'origin': 'teacher',
    }})
    CategoryChangeCommand.objects.create(actor=actor, request_id=data['request_id'], change=event, payload_digest=command_digest(data))
    return student
