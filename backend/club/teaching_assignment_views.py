from datetime import timezone as datetime_timezone

from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers, status
from rest_framework.exceptions import ValidationError
from rest_framework.parsers import JSONParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.renderers import JSONRenderer
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.models import User, UserRole
from accounts.views import IsClubSuperAdmin
from config.time_display import club_timezone, format_club_datetime, time_context

from .models import TeachingAssignment, TeachingAssignmentChange, TrainingGroup


class ClubDateTimeField(serializers.DateTimeField):
    default_error_messages = {
        "make_aware": "Esta hora no existe o es ambigua por un cambio de horario. Elige otra hora.",
    }

    def default_timezone(self):
        return club_timezone()

    def enforce_timezone(self, value):
        if timezone.is_naive(value):
            zone = self.default_timezone()
            instants = set()
            try:
                for fold in (0, 1):
                    instant = value.replace(tzinfo=zone, fold=fold).astimezone(datetime_timezone.utc)
                    returned = instant.astimezone(zone).replace(tzinfo=None)
                    if returned == value:
                        instants.add(instant)
            except (ValueError, OverflowError):
                self.fail("overflow")
            if len(instants) != 1:
                self.fail("make_aware", timezone=zone)
        return super().enforce_timezone(value)


class TeachingAssignmentSerializer(serializers.Serializer):
    teacher_id = serializers.IntegerField(min_value=1, max_value=2**63 - 1)
    group_id = serializers.IntegerField(min_value=1, max_value=2**63 - 1)
    starts_at = ClubDateTimeField()
    ends_at = ClubDateTimeField(required=False, allow_null=True, default=None)
    is_substitution = serializers.BooleanField(default=False)

    def validate(self, attrs):
        end = attrs["ends_at"]
        if attrs["is_substitution"] and end is None:
            raise ValidationError({"ends_at": "Indica cuándo termina la sustitución."})
        if end is not None and end <= attrs["starts_at"]:
            raise ValidationError({"ends_at": "El término debe ser posterior al inicio."})
        return attrs


class AssignmentQuerySerializer(serializers.Serializer):
    group_id = serializers.IntegerField(min_value=1, max_value=2**63 - 1, required=False)

class TeachingAssignmentAdminView(APIView):
    permission_classes = [IsAuthenticated, IsClubSuperAdmin]
    parser_classes = [JSONParser]
    renderer_classes = [JSONRenderer]


def assignment_status(assignment, now):
    if assignment.revoked_at is not None:
        return "revoked"
    if assignment.ends_at is not None and assignment.ends_at <= now:
        return "finished"
    if assignment.starts_at > now:
        return "scheduled"
    return "active"


def assignment_data(assignment, now):
    state = assignment_status(assignment, now)
    return {
        "id": assignment.pk,
        "teacher_name": assignment.teacher.get_full_name() or assignment.teacher.username,
        "starts_at": assignment.starts_at,
        "ends_at": assignment.ends_at,
        "is_substitution": assignment.is_substitution,
        "revoked_at": assignment.revoked_at,
        "starts_at_display": format_club_datetime(assignment.starts_at),
        "ends_at_display": format_club_datetime(assignment.ends_at),
        "revoked_at_display": format_club_datetime(assignment.revoked_at),
        "status": state,
        "can_revoke": state in ("active", "scheduled"),
    }


class CreateTeachingAssignmentView(TeachingAssignmentAdminView):

    def get(self, request):
        query = AssignmentQuerySerializer(data=request.query_params)
        query.is_valid(raise_exception=True)
        group_id = query.validated_data.get("group_id")
        assignments = TeachingAssignment.objects.none()
        if group_id is not None:
            get_object_or_404(TrainingGroup, pk=group_id)
            assignments = TeachingAssignment.objects.select_related("teacher").filter(
                group_id=group_id
            ).order_by("-starts_at", "-pk")

        now = timezone.now()
        return Response(
            {
                **time_context(now),
                "groups": list(TrainingGroup.objects.order_by("name", "pk").values("id", "name")),
                "teachers": [
                    {"id": user.pk, "name": user.get_full_name() or user.username}
                    for user in User.objects.filter(
                        role=UserRole.TEACHER, is_active=True
                    ).order_by("first_name", "last_name", "pk")
                ],
                "assignments": [assignment_data(assignment, now) for assignment in assignments],
            },
            headers={"Cache-Control": "no-store"},
        )

    @transaction.atomic
    def post(self, request):
        serializer = TeachingAssignmentSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        # Evita duplicados al volver a enviar la misma asignación en paralelo.
        get_object_or_404(TrainingGroup.objects.select_for_update(), pk=data["group_id"])
        teacher = User.objects.select_for_update().filter(
            pk=data["teacher_id"], role=UserRole.TEACHER, is_active=True
        ).first()
        if teacher is None:
            raise ValidationError({"teacher_id": "Selecciona una cuenta docente activa."})

        assignment = (
            TeachingAssignment.objects.select_for_update()
            .filter(**data)
            .order_by("-pk")
            .first()
        )
        if assignment is not None:
            if assignment.revoked_at is not None:
                return Response(
                    {"detail": "Esta asignación ya fue revocada."},
                    status=status.HTTP_409_CONFLICT,
                )
            return Response({"id": assignment.pk}, status=status.HTTP_200_OK)

        assignment = TeachingAssignment.objects.create(**data)
        TeachingAssignmentChange.objects.create(
            actor=request.user,
            assignment=assignment,
            action=TeachingAssignmentChange.Action.CREATED,
        )
        return Response({"id": assignment.pk}, status=status.HTTP_201_CREATED)


class RevokeTeachingAssignmentView(TeachingAssignmentAdminView):
    @transaction.atomic
    def post(self, request, assignment_id):
        assignment = get_object_or_404(
            TeachingAssignment.objects.select_for_update(), pk=assignment_id
        )
        if assignment.revoked_at is None:
            assignment.revoked_at = timezone.now()
            assignment.save(update_fields=["revoked_at"])
            TeachingAssignmentChange.objects.create(
                actor=request.user,
                assignment=assignment,
                action=TeachingAssignmentChange.Action.REVOKED,
            )
        return Response(status=status.HTTP_204_NO_CONTENT)
