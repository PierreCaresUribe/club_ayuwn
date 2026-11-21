from django.db import transaction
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
from .group_periods import close_group_period
from .guardianship_views import pending_guardianships, revoke_guardianship
from .models import Enrollment, EnrollmentChange, EnrollmentStatus, Student, StudentChange


class StudentWithdrawalInput(StrictInputSerializer):
    request_id = serializers.UUIDField()
    revision = serializers.IntegerField(min_value=0)
    enrollment_id = serializers.UUIDField()
    reason = serializers.CharField(max_length=300)


def withdrawal_response(student_id, event):
    return Response({"id": student_id, "revision": event.request_revision + 1,
                     "enrollment_id": str(event.enrollment_id), "status": "finalizada"},
                    headers={"Cache-Control": "no-store"})


class StudentWithdrawalView(APIView):
    permission_classes = [IsAuthenticated, IsClubSuperAdmin]
    parser_classes = [JSONParser]
    renderer_classes = [JSONRenderer]
    http_method_names = ["post", "options"]

    @transaction.atomic
    def post(self, request, student_id):
        serializer = StudentWithdrawalInput(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        # Keep role/active stable while permitting FK references from concurrent
        # administrative audit writes that already hold a student lock.
        actor = User.objects.select_for_update(no_key=True).filter(pk=request.user.pk, role=UserRole.SUPER_ADMIN, is_active=True).first()
        if actor is None:
            raise PermissionDenied("No tienes permiso para registrar el retiro.")
        previous = EnrollmentChange.objects.select_related("enrollment").filter(actor=actor, request_id=data["request_id"]).first()
        if previous:
            if (previous.origin != EnrollmentChange.Origin.WITHDRAWAL or previous.enrollment.student_id != student_id or previous.enrollment_id != data["enrollment_id"]
                    or previous.reason != data["reason"] or previous.request_revision != data["revision"]):
                raise EnrollmentConflict("Este envío ya fue utilizado con otros datos.")
            return withdrawal_response(student_id, previous)
        student = get_object_or_404(Student.objects.select_for_update(), pk=student_id)
        enrollment = Enrollment.objects.select_for_update().filter(pk=data["enrollment_id"], student=student).first()
        if enrollment is None or enrollment.status == EnrollmentStatus.FINALIZED:
            raise EnrollmentConflict("La matrícula cambió o ya está finalizada. Recarga la ficha.")
        if student.revision != data["revision"]:
            raise EnrollmentConflict("La ficha cambió desde que la abriste. Recárgala antes de continuar.")
        now = timezone.now()
        if enrollment.starts_at > now:
            raise EnrollmentConflict("La matrícula todavía no ha comenzado.")
        before = enrollment.status
        close_group_period(actor, student, enrollment, at=now, reason=data["reason"])
        enrollment.status = EnrollmentStatus.FINALIZED
        enrollment.ends_at = now
        enrollment.save(update_fields=["status", "ends_at"])
        for link in pending_guardianships(student, now).select_for_update().order_by("pk"):
            revoke_guardianship(actor, link, now)
        student.revision += 1
        student.save(update_fields=["revision"])
        event = EnrollmentChange.objects.create(
            enrollment=enrollment, actor=actor, before_status=before, after_status=EnrollmentStatus.FINALIZED,
            effective_at=now, reason=data["reason"], origin=EnrollmentChange.Origin.WITHDRAWAL,
            request_id=data["request_id"], request_revision=data["revision"],
        )
        StudentChange.objects.create(actor=actor, student=student, changes={"enrollment": {
            "before": EnrollmentStatus(before).label, "after": "Finalizada", "reason": data["reason"],
        }})
        return withdrawal_response(student_id, event)
