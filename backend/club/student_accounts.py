"""Shared atomic creation for first enrollment and existing pupil accounts."""
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied
from accounts.activation_service import IN_PERSON_ACTIVATION_MODE, issue_activation_code
from accounts.models import AccountRegistration, RoleChange, User, UserRole
from accounts.registration_views import AccountRegistrationConflict, create_named_account
from .models import Enrollment, Student, StudentAccount


def current_enrollment(student):
    return Enrollment.objects.filter(student=student, starts_at__lte=timezone.now(),
        ends_at__isnull=True, status__in=['habilitada', 'suspendida']).exists()


@sensitive_variables()
@transaction.atomic
def create_student_account(*, actor_id, student_id, request_id):
    actor = User.objects.select_for_update().filter(pk=actor_id,
        is_active=True, role=UserRole.SUPER_ADMIN).first()
    if actor is None:
        raise PermissionDenied('Solo Administración puede crear una cuenta de alumna.')
    student = get_object_or_404(Student.objects.select_for_update(), pk=student_id)
    previous = AccountRegistration.objects.select_related('target').filter(
        actor=actor, request_id=request_id).first()
    if previous is not None:
        if previous.payload.get('student_public_id') != str(student.public_id):
            raise AccountRegistrationConflict('Este envío corresponde a otro registro.')
        return previous.target, None, True
    if StudentAccount.objects.filter(student=student).exists():
        raise AccountRegistrationConflict('Esta alumna ya tiene una cuenta. Gestiona su acceso desde Cuentas y acceso.')
    if not current_enrollment(student):
        raise serializers.ValidationError({'detail':'La alumna necesita una matrícula vigente para crear su cuenta.'})
    names = student.display_name.split(maxsplit=1)
    if len(names) < 2:
        raise serializers.ValidationError({'detail':'Completa los nombres y apellidos de la alumna antes de crear su cuenta.'})
    user = create_named_account({'first_name':names[0],
        'last_name':names[1], 'role':UserRole.STUDENT},
        password=None, is_active=False)
    StudentAccount.objects.create(student=student, user=user, created_by=actor)
    RoleChange.objects.create(actor=actor, target=user, previous_role='', new_role=UserRole.STUDENT)
    AccountRegistration.objects.create(actor=actor, target=user, request_id=request_id,
        payload={'first_name':user.first_name, 'last_name':user.last_name,
            'role':UserRole.STUDENT, 'username':user.username,
            'student_public_id':str(student.public_id), 'identity_verified':True,
            'activation_mode':IN_PERSON_ACTIVATION_MODE})
    activation = issue_activation_code(actor_id=actor.pk, user_id=user.pk)
    return user, activation, False
