from django.db import transaction
from django.shortcuts import get_object_or_404
from rest_framework import serializers, status
from rest_framework.exceptions import APIException
from rest_framework.parsers import JSONParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.renderers import JSONRenderer
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.models import User, UserRole
from accounts.views import IsClubSuperAdmin

from .guardianship_views import lock_active_guardian, record_guardianship_creation
from .models import Guardianship, GuardianshipKind, Student, StudentRegistration, TrainingGroup


class RegistrationConflict(APIException):
    status_code = status.HTTP_409_CONFLICT


class StudentRegistrationSerializer(serializers.Serializer):
    request_id = serializers.UUIDField()
    display_name = serializers.CharField(max_length=150)
    group_id = serializers.IntegerField(min_value=1, max_value=2**63 - 1)
    guardian_id = serializers.IntegerField(min_value=1, max_value=2**63 - 1)


class StudentRegistrationView(APIView):
    permission_classes = [IsAuthenticated, IsClubSuperAdmin]
    parser_classes = [JSONParser]
    renderer_classes = [JSONRenderer]

    def get(self, request):
        return Response(
            {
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

        # La misma petición, incluso si llega en paralelo, crea una sola ficha.
        actor = User.objects.select_for_update().get(pk=request.user.pk)
        existing = StudentRegistration.objects.filter(
            actor=actor, request_id=request_id
        ).first()
        if existing is not None:
            if existing.payload != data:
                raise RegistrationConflict(
                    "Este envío ya registró una ficha con otros datos. Revisa la lista antes de crear otra."
                )
            return Response({"id": existing.student_id}, headers={"Cache-Control": "no-store"})

        guardian = lock_active_guardian(data["guardian_id"])
        group = get_object_or_404(
            TrainingGroup.objects.select_for_update(), pk=data["group_id"]
        )
        student = Student.objects.create(
            display_name=data["display_name"], current_group=group
        )
        link = Guardianship.objects.create(
            student=student,
            guardian=guardian,
            kind=GuardianshipKind.PRIMARY,
            can_view=True,
        )
        record_guardianship_creation(actor, link)
        StudentRegistration.objects.create(
            actor=actor, student=student, request_id=request_id, payload=data
        )
        return Response(
            {"id": student.pk},
            status=status.HTTP_201_CREATED,
            headers={"Cache-Control": "no-store"},
        )
