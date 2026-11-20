from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers, status
from rest_framework.exceptions import APIException, ValidationError
from rest_framework.parsers import JSONParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.renderers import JSONRenderer
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.models import User, UserRole
from accounts.views import IsClubSuperAdmin

from .models import Guardianship, GuardianshipChange, GuardianshipKind, Student
from .enrollments import require_current_enrollment


class GuardianshipConflict(APIException):
    status_code = status.HTTP_409_CONFLICT


class FacultiesSerializer(serializers.Serializer):
    can_view = serializers.BooleanField(required=False)
    can_justify_absence = serializers.BooleanField(required=False)
    can_pay = serializers.BooleanField(required=False)


class CreateGuardianshipSerializer(FacultiesSerializer):
    student_id = serializers.IntegerField(min_value=1, max_value=2**63 - 1)
    guardian_id = serializers.IntegerField(min_value=1, max_value=2**63 - 1)
    kind = serializers.ChoiceField(
        choices=[GuardianshipKind.PRIMARY], default=GuardianshipKind.PRIMARY
    )


class GuardianshipAdminView(APIView):
    permission_classes = [IsAuthenticated, IsClubSuperAdmin]
    parser_classes = [JSONParser]
    renderer_classes = [JSONRenderer]



def record_guardianship_creation(actor, link):
    GuardianshipChange.objects.create(
        actor=actor,
        guardianship=link,
        action=GuardianshipChange.Action.CREATED,
        changes=FacultiesSerializer(link).data,
    )


def revoke_guardianship(actor, link, timestamp):
    link.revoked_at = timestamp
    link.save(update_fields=["revoked_at"])
    GuardianshipChange.objects.create(
        actor=actor,
        guardianship=link,
        action=GuardianshipChange.Action.REVOKED,
    )


def lock_active_guardian(guardian_id):
    guardian = (
        User.objects.select_for_update()
        .filter(pk=guardian_id, role=UserRole.GUARDIAN, is_active=True)
        .first()
    )
    if guardian is None:
        raise ValidationError({"guardian_id": "Selecciona una cuenta activa de apoderado."})
    return guardian


def pending_guardianships(student, now):
    return Guardianship.objects.filter(
        Q(ends_at__isnull=True) | Q(ends_at__gt=now),
        student=student,
        revoked_at__isnull=True,
    )


class ReplacementGuardianSerializer(serializers.Serializer):
    guardian_id = serializers.IntegerField(min_value=1, max_value=2**63 - 1)
    current_guardianship_id = serializers.IntegerField(min_value=1, max_value=2**63 - 1)

class CreateGuardianshipView(GuardianshipAdminView):
    @transaction.atomic
    def post(self, request):
        serializer = CreateGuardianshipSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        # Serializa las altas sobre una misma alumna, aunque todavía no exista tutela.
        student = get_object_or_404(
            Student.objects.select_for_update(), pk=data["student_id"]
        )
        require_current_enrollment(student)
        lock_active_guardian(data["guardian_id"])

        now = timezone.now()
        overlapping = pending_guardianships(student, now)
        if overlapping.filter(
            Q(kind=GuardianshipKind.PRIMARY) | Q(guardian_id=data["guardian_id"])
        ).exists():
            raise GuardianshipConflict("Ya existe una tutela incompatible para esta alumna.")

        link = Guardianship.objects.create(starts_at=now, **data)
        record_guardianship_creation(request.user, link)
        return Response({"id": link.pk}, status=status.HTTP_201_CREATED)


class UpdateGuardianshipView(GuardianshipAdminView):
    @transaction.atomic
    def patch(self, request, guardianship_id):
        serializer = FacultiesSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        link = get_object_or_404(Guardianship.objects.select_for_update(), pk=guardianship_id)
        now = timezone.now()
        if (
            link.revoked_at is not None
            or link.starts_at > now
            or (link.ends_at is not None and link.ends_at <= now)
        ):
            raise GuardianshipConflict("Solo puedes modificar una tutela vigente.")

        changes = {}
        for field, value in serializer.validated_data.items():
            previous = getattr(link, field)
            if previous != value:
                setattr(link, field, value)
                changes[field] = {"before": previous, "after": value}

        if changes:
            link.save(update_fields=list(changes))
            GuardianshipChange.objects.create(
                actor=request.user,
                guardianship=link,
                action=GuardianshipChange.Action.UPDATED,
                changes=changes,
            )
        return Response(status=status.HTTP_204_NO_CONTENT)


class RevokeGuardianshipView(GuardianshipAdminView):
    @transaction.atomic
    def post(self, request, guardianship_id):
        link = get_object_or_404(Guardianship.objects.select_for_update(), pk=guardianship_id)
        if link.revoked_at is None:
            if link.kind == GuardianshipKind.PRIMARY:
                raise GuardianshipConflict("Selecciona un reemplazo para la tutela principal.")
            revoke_guardianship(request.user, link, timezone.now())
        return Response(status=status.HTTP_204_NO_CONTENT)


class PrimaryGuardianshipView(GuardianshipAdminView):
    def get(self, request, student_id):
        student = get_object_or_404(Student, pk=student_id)
        now = timezone.now()
        link = (
            Guardianship.objects.select_related("guardian")
            .filter(
                Q(ends_at__isnull=True) | Q(ends_at__gt=now),
                student=student,
                kind=GuardianshipKind.PRIMARY,
                starts_at__lte=now,
                revoked_at__isnull=True,
            )
            .order_by("pk")
            .first()
        )

        candidates = User.objects.filter(role=UserRole.GUARDIAN, is_active=True).exclude(
            pk__in=pending_guardianships(student, now).values("guardian_id")
        )
        if link is None:
            guardianship = None
        else:
            guardianship = {
                "id": link.pk,
                "guardian_name": link.guardian.get_full_name() or link.guardian.username,
                **FacultiesSerializer(link).data,
            }

        return Response(
            {
                "guardianship": guardianship,
                "guardians": [
                    {"id": user.pk, "name": user.get_full_name() or user.username}
                    for user in candidates.order_by("first_name", "last_name", "pk")
                ],
            },
            headers={"Cache-Control": "no-store"},
        )

    @transaction.atomic
    def post(self, request, student_id):
        serializer = ReplacementGuardianSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        student = get_object_or_404(Student.objects.select_for_update(), pk=student_id)
        require_current_enrollment(student)
        guardian = lock_active_guardian(data["guardian_id"])
        now = timezone.now()
        open_links = pending_guardianships(student, now)
        current = (
            open_links.select_for_update()
            .filter(
                pk=data["current_guardianship_id"],
                kind=GuardianshipKind.PRIMARY,
                starts_at__lte=now,
            )
            .first()
        )
        if current is None:
            raise GuardianshipConflict("La tutela principal cambió. Actualiza la ficha.")
        if (
            guardian.pk == current.guardian_id
            or open_links.exclude(pk=current.pk)
            .filter(Q(kind=GuardianshipKind.PRIMARY) | Q(guardian=guardian))
            .exists()
        ):
            raise GuardianshipConflict("El apoderado o la tutela seleccionada no se pueden reemplazar.")

        revoke_guardianship(request.user, current, now)
        link = Guardianship.objects.create(
            guardian=guardian,
            student=student,
            kind=GuardianshipKind.PRIMARY,
            starts_at=now,
        )
        record_guardianship_creation(request.user, link)
        return Response({"id": link.pk}, status=status.HTTP_201_CREATED)
