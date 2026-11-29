from django.db import transaction
from django.shortcuts import get_object_or_404
from rest_framework import serializers, status
from rest_framework.exceptions import APIException, PermissionDenied
from rest_framework.parsers import JSONParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.renderers import JSONRenderer
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.models import User, UserRole
from accounts.views import IsClubSuperAdmin
from accounts.pending_registration_views import StrictInputSerializer, PendingAccountRegistrationView
from .student_accounts import create_student_account
from .models import StudentAccount

from .guardianship_views import lock_active_guardian, record_guardianship_creation
from .models import Guardianship, GuardianshipKind, Student, StudentCategory, StudentRegistration, TrainingGroup
from .student_categories import category_options, record_initial_category
from .enrollments import create_initial_enrollment
from .student_identity import (IdentityFieldsMixin, check_identity, command_digest, lock_identity_writes,
                               profile_values, record_profile_changes)
from django.utils import timezone


class RegistrationConflict(APIException):
    status_code = status.HTTP_409_CONFLICT


class StudentRegistrationSerializer(IdentityFieldsMixin, StrictInputSerializer):
    request_id = serializers.UUIDField()
    identity_verified = serializers.BooleanField(required=False)
    display_name = serializers.CharField(max_length=150)
    group_id = serializers.IntegerField(min_value=1, max_value=2**63 - 1)
    guardian_id = serializers.IntegerField(min_value=1, max_value=2**63 - 1)
    # Optional only for replaying registrations created before category support.
    category = serializers.ChoiceField(choices=StudentCategory.choices, required=False)


class StudentRegistrationView(APIView):
    permission_classes = [IsAuthenticated, IsClubSuperAdmin]
    parser_classes = [JSONParser]
    renderer_classes = [JSONRenderer]

    def get(self, request):
        return Response(
            {
                "categories": category_options(),
                "today": timezone.localdate().isoformat(),
                "groups": list(TrainingGroup.objects.order_by("name", "pk").values("id", "name")),
                "guardians": [
                    {"id": user.pk, "name": user.get_full_name() or user.username}
                    for user in User.objects.filter(
                        role=UserRole.GUARDIAN, is_active=True
                    ).order_by("first_name", "last_name", "pk")
                ],
            },
            headers={"Cache-Control": "no-store"},
        )

    @transaction.atomic
    def post(self, request):
        serializer = StudentRegistrationSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = dict(serializer.validated_data)
        request_id = data.pop("request_id")
        identity_verified = data.pop('identity_verified', False)
        lock_identity_writes()

        # La misma petición, incluso si llega en paralelo, crea una sola ficha.
        actor = User.objects.select_for_update(no_key=True).filter(
            pk=request.user.pk, is_active=True, role=UserRole.SUPER_ADMIN,
        ).first()
        if actor is None:
            raise PermissionDenied("No tienes permiso para registrar alumnas.")
        existing = StudentRegistration.objects.filter(
            actor=actor, request_id=request_id
        ).first()
        if existing is not None:
            if not (existing.payload == data or (existing.payload_digest and existing.payload_digest == command_digest(data))):
                raise RegistrationConflict(
                    "Este envío ya registró una ficha con otros datos. Revisa la lista antes de crear otra."
                )
            link = StudentAccount.objects.select_related('user').filter(student_id=existing.student_id).first()
            return self.registration_response(existing.student_id, user=link.user if link else None)

        if identity_verified is not True:
            raise serializers.ValidationError({'detail':'Verifica la identidad y utiliza el formulario actualizado para registrar la alumna y su acceso.'})
        if "category" not in data:
            raise serializers.ValidationError({"category": "Selecciona la categoría inicial de la alumna."})
        guardian = lock_active_guardian(data["guardian_id"])
        profile = profile_values(data, guardian=guardian)
        reviewed = check_identity(data["display_name"], profile, review_reason=data.get("duplicate_review_reason", ""))
        group = get_object_or_404(
            TrainingGroup.objects.select_for_update(), pk=data["group_id"]
        )
        student = Student.objects.create(
            display_name=data["display_name"], current_group=group, category=data["category"], **profile
        )
        link = Guardianship.objects.create(
            student=student,
            guardian=guardian,
            kind=GuardianshipKind.PRIMARY,
            can_view=True,
        )
        record_guardianship_creation(actor, link)
        changes = {}
        record_profile_changes(changes, {}, profile, reviewed=reviewed, reason=data.get("duplicate_review_reason", ""))
        record_initial_category(actor, student, changes)
        create_initial_enrollment(actor, student)
        StudentRegistration.objects.create(
            actor=actor, student=student, request_id=request_id,
            payload={field: data[field] for field in ("display_name", "group_id", "guardian_id", "category")},
            payload_digest=command_digest(data),
        )
        user, activation, _ = create_student_account(
            actor_id=actor.pk, student_id=student.pk, request_id=request_id)
        return self.registration_response(student.pk, user=user, activation=activation,
            response_status=status.HTTP_201_CREATED)

    @staticmethod
    def registration_response(student_id, *, user=None, activation=None, response_status=status.HTTP_200_OK):
        account = None if user is None else PendingAccountRegistrationView.account_response(
            user, response_status, activation=activation).data
        return Response({'id':student_id, 'account':account}, status=response_status,
            headers={'Cache-Control':'no-store', 'Pragma':'no-cache'})
