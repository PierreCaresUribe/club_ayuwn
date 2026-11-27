from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied
from rest_framework.parsers import JSONParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.renderers import JSONRenderer
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.models import User, UserRole
from accounts.pending_registration_views import StrictInputSerializer
from accounts.views import IsClubSuperAdmin
from .enrollments import EnrollmentConflict
from .group_periods import open_group_period
from .guardianship_views import lock_active_guardian, pending_guardianships, record_guardianship_creation
from .models import (Enrollment, EnrollmentChange, EnrollmentStatus, Guardianship, GuardianshipKind,
                     ReentryConfirmation, Student, StudentCategory, StudentChange, TeachingAssignment, TrainingGroup)
from .student_categories import category_options
from .student_identity import (IdentityFieldsMixin, PROFILE_FIELDS, check_identity, command_digest,
                               lock_identity_writes, private_profile_data, profile_values, record_profile_changes)


class StudentReentryInput(IdentityFieldsMixin, StrictInputSerializer):
    request_id = serializers.UUIDField()
    revision = serializers.IntegerField(min_value=0)
    previous_enrollment_id = serializers.UUIDField()
    guardian_id = serializers.IntegerField(min_value=1, max_value=2**63 - 1)
    group_id = serializers.IntegerField(min_value=1, max_value=2**63 - 1)
    category = serializers.ChoiceField(choices=StudentCategory.choices)
    confirmed_by_id = serializers.IntegerField(min_value=1, max_value=2**63 - 1)
    confirmation_date = serializers.DateField()
    confirmation_received = serializers.BooleanField()
    reason = serializers.CharField(max_length=300)

    def validate_confirmation_received(self, value):
        if value is not True:
            raise serializers.ValidationError("Debes haber recibido la confirmación de la docente.")
        return value


def reentry_response(student_id, event):
    return Response({"id": student_id, "revision": event.request_revision + 1,
                     "enrollment_id": str(event.enrollment_id), "status": "habilitada"},
                    headers={"Cache-Control": "no-store"})


class StudentReentryView(APIView):
    permission_classes = [IsAuthenticated, IsClubSuperAdmin]
    parser_classes = [JSONParser]
    renderer_classes = [JSONRenderer]

    def get(self, request, student_id):
        student = get_object_or_404(Student, pk=student_id)
        if student.enrollments.exclude(status=EnrollmentStatus.FINALIZED).exists():
            raise EnrollmentConflict("La alumna ya tiene una matrícula vigente.")
        last = student.enrollments.order_by("-starts_at", "-created_at", "-pk").first()
        if last is None:
            raise EnrollmentConflict("La ficha no tiene una matrícula anterior finalizada.")
        now = timezone.now()
        assignments = TeachingAssignment.objects.filter(
            Q(ends_at__isnull=True) | Q(ends_at__gt=now), starts_at__lte=now, revoked_at__isnull=True,
            teacher__role=UserRole.TEACHER, teacher__is_active=True,
        ).select_related("teacher").order_by("teacher_id", "group_id")
        teachers = {}
        for assignment in assignments:
            teacher = assignment.teacher
            item = teachers.setdefault(teacher.pk, {"id": teacher.pk, "name": teacher.get_full_name() or teacher.username, "group_ids": []})
            if assignment.group_id not in item["group_ids"]:
                item["group_ids"].append(assignment.group_id)
        return Response({"student_name": student.display_name, "revision": student.revision,
                         **private_profile_data(student),
                         "previous_enrollment_id": str(last.pk), "today": timezone.localdate(now).isoformat(),
                         "groups": list(TrainingGroup.objects.order_by("name", "pk").values("id", "name")),
                         "categories": category_options(), "teachers": list(teachers.values()),
                         "guardians": [{"id": user.pk, "name": user.get_full_name() or user.username}
                             for user in User.objects.filter(role=UserRole.GUARDIAN, is_active=True).order_by("first_name", "last_name", "pk")]},
                        headers={"Cache-Control": "no-store"})

    @transaction.atomic
    def post(self, request, student_id):
        serializer = StudentReentryInput(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        lock_identity_writes()
        actor = User.objects.select_for_update(no_key=True).filter(pk=request.user.pk, role=UserRole.SUPER_ADMIN, is_active=True).first()
        if actor is None:
            raise PermissionDenied("No tienes permiso para registrar el reingreso.")
        previous = EnrollmentChange.objects.select_related("enrollment").filter(actor=actor, request_id=data["request_id"]).first()
        if previous:
            if previous.origin != EnrollmentChange.Origin.REENTRY or previous.enrollment.student_id != student_id:
                raise EnrollmentConflict("Este envío ya fue utilizado con otros datos.")
            if previous.command_digest:
                if previous.command_digest != command_digest(data):
                    raise EnrollmentConflict("Este envío ya fue utilizado con otros datos.")
                return reentry_response(student_id, previous)
            if any(field in data for field in (*PROFILE_FIELDS, "duplicate_review_reason")):
                raise EnrollmentConflict("Revisa los datos del envío original antes de repetirlo.")
            confirmation = ReentryConfirmation.objects.select_related("guardianship").get(enrollment=previous.enrollment)
            if (previous.request_revision != data["revision"] or previous.reason != data["reason"]
                    or confirmation.previous_enrollment_id != data["previous_enrollment_id"]
                    or confirmation.guardianship.guardian_id != data["guardian_id"] or confirmation.group_id != data["group_id"]
                    or confirmation.category != data["category"] or confirmation.confirmed_by_id != data["confirmed_by_id"]
                    or confirmation.confirmation_date != data["confirmation_date"]):
                raise EnrollmentConflict("Este envío ya fue utilizado con otros datos.")
            return reentry_response(student_id, previous)
        student = get_object_or_404(Student.objects.select_for_update(), pk=student_id)
        if student.revision != data["revision"] or student.enrollments.exclude(status=EnrollmentStatus.FINALIZED).exists():
            raise EnrollmentConflict("La ficha o matrícula cambió. Recarga antes de continuar.")
        last = student.enrollments.select_for_update().order_by("-starts_at", "-created_at", "-pk").first()
        if last is None or last.pk != data["previous_enrollment_id"]:
            raise EnrollmentConflict("Selecciona la última matrícula finalizada de esta alumna.")
        guardian = lock_active_guardian(data["guardian_id"])
        group = get_object_or_404(TrainingGroup.objects.select_for_update(), pk=data["group_id"])
        teacher = User.objects.select_for_update(no_key=True).filter(pk=data["confirmed_by_id"], role=UserRole.TEACHER, is_active=True).first()
        if teacher is None:
            raise serializers.ValidationError({"confirmed_by_id": "Selecciona una docente activa."})
        assignments = list(TeachingAssignment.objects.select_for_update().filter(teacher=teacher, group=group, revoked_at__isnull=True))
        now = timezone.now()
        if not any(item.starts_at <= now and (item.ends_at is None or item.ends_at > now) for item in assignments):
            raise serializers.ValidationError({"confirmed_by_id": "La docente debe tener asignación vigente en el grupo seleccionado."})
        if data["confirmation_date"] > timezone.localdate(now):
            raise serializers.ValidationError({"confirmation_date": "La confirmación no puede tener fecha futura."})
        if last.ends_at is None or last.ends_at > now:
            raise EnrollmentConflict("La matrícula anterior tiene una fecha de término incompatible.")
        if pending_guardianships(student, now).exists():
            raise EnrollmentConflict("Revisa las tutelas pendientes antes del reingreso; no se restaurarán automáticamente.")
        profile = profile_values(data, student, guardian=guardian)
        reviewed = check_identity(student.display_name, profile, exclude_id=student.pk, review_reason=data.get("duplicate_review_reason", ""))
        changes = {"enrollment": {"before": "Finalizada", "after": "Habilitada", "reason": data["reason"]}}
        record_profile_changes(changes, {field: getattr(student, field) for field in PROFILE_FIELDS}, profile,
                               reviewed=reviewed, reason=data.get("duplicate_review_reason", ""))
        if student.current_group_id != group.pk:
            changes["group"] = {"before": {"id": student.current_group_id, "name": student.current_group.name} if student.current_group else None,
                                "after": {"id": group.pk, "name": group.name}}
        if student.category != data["category"]:
            changes["category"] = {"before": {"code": student.category, "name": student.get_category_display()} if student.category else None,
                                   "after": {"code": data["category"], "name": StudentCategory(data["category"]).label}}
        student.current_group = group
        student.category = data["category"]
        student.revision += 1
        for field, value in profile.items():
            setattr(student, field, value)
        student.save(update_fields=["current_group", "category", "revision", *PROFILE_FIELDS])
        enrollment = Enrollment.objects.create(student=student, starts_at=now)
        open_group_period(actor, student, enrollment, at=now, reason=data["reason"], origin="reentry")
        link = Guardianship.objects.create(student=student, guardian=guardian, kind=GuardianshipKind.PRIMARY, starts_at=now, can_view=True)
        record_guardianship_creation(actor, link)
        ReentryConfirmation.objects.create(enrollment=enrollment, previous_enrollment=last, guardianship=link,
            group=group, category=data["category"], confirmed_by=teacher, confirmation_date=data["confirmation_date"], recorded_by=actor)
        event = EnrollmentChange.objects.create(enrollment=enrollment, actor=actor, before_status=None,
            after_status=EnrollmentStatus.ENABLED, effective_at=now, reason=data["reason"], origin=EnrollmentChange.Origin.REENTRY,
            request_id=data["request_id"], request_revision=data["revision"], command_digest=command_digest(data))
        changes["confirmation"] = {"before": None,
            "after": f"{StudentCategory(data['category']).label} · {teacher.get_full_name() or teacher.username} · {data['confirmation_date']:%d/%m/%Y}",
            "reason": "Confirmación docente externa recibida y registrada por Administración"}
        StudentChange.objects.create(student=student, actor=actor, changes=changes)
        return reentry_response(student_id, event)
