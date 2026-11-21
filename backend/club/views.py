from django.db import transaction
from django.shortcuts import get_object_or_404
from django.db.models import Exists, OuterRef, Q
from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import APIException, PermissionDenied
from rest_framework.permissions import IsAuthenticated
from rest_framework.pagination import PageNumberPagination
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.models import User, UserRole
from accounts.views import IsClubSuperAdmin
from accounts.pending_registration_views import StrictInputSerializer

from .models import Enrollment, EnrollmentStatus, Guardianship, Student, StudentChange, TeachingAssignment, TrainingGroup
from .student_categories import category_data, category_options
from .enrollments import enrollment_data, require_current_enrollment
from .group_periods import transfer_group
from .student_identity import (IdentityFieldsMixin, PROFILE_FIELDS, check_identity, lock_identity_writes,
                               private_profile_data, profile_values, record_profile_changes)


def readable_students(user):
    students = Student.objects.all()
    if user.role == UserRole.SUPER_ADMIN:
        return students

    now = timezone.now()
    current = Enrollment.objects.filter(student_id=OuterRef("pk"), starts_at__lte=now).exclude(status=EnrollmentStatus.FINALIZED)
    students = students.filter(Exists(current))
    active = Q(starts_at__lte=now, revoked_at__isnull=True) & (
        Q(ends_at__isnull=True) | Q(ends_at__gt=now)
    )
    if user.role == UserRole.GUARDIAN:
        links = Guardianship.objects.filter(
            active, guardian=user, student_id=OuterRef("pk"), can_view=True
        )
        return students.filter(Exists(links))
    if user.role == UserRole.TEACHER:
        assignments = TeachingAssignment.objects.filter(
            active, teacher=user, group_id=OuterRef("current_group_id")
        )
        return students.filter(Exists(assignments))
    raise PermissionDenied("No tienes permiso para acceder a este recurso.")



class StudentListQuerySerializer(serializers.Serializer):
    search = serializers.CharField(required=False, default="", allow_blank=True, max_length=150)
    group_id = serializers.IntegerField(required=False, min_value=1, max_value=2**63 - 1)
    page = serializers.IntegerField(required=False, min_value=1)


class StudentListPagination(PageNumberPagination):
    page_size = 20


class StudentListView(APIView):
    def get(self, request):
        query = StudentListQuerySerializer(data=request.query_params)
        query.is_valid(raise_exception=True)
        filters = query.validated_data
        students = readable_students(request.user).order_by("display_name", "pk")
        groups = TrainingGroup.objects.order_by("name", "pk")
        if request.user.role != UserRole.SUPER_ADMIN:
            groups = groups.filter(pk__in=students.values("current_group_id"))
        if "group_id" in filters:
            if not groups.filter(pk=filters["group_id"]).exists():
                raise PermissionDenied("No tienes permiso para consultar este grupo.")
            students = students.filter(current_group_id=filters["group_id"])
        for term in filters["search"].split():
            students = students.filter(display_name__icontains=term)

        if "page" not in filters:
            return Response(
                list(students.values("id", "display_name")),
                headers={"Cache-Control": "no-store"},
            )
        paginator = StudentListPagination()
        page = paginator.paginate_queryset(
            students.select_related("current_group").prefetch_related("enrollments"), request, view=self
        )
        response = paginator.get_paginated_response([
            {
                "id": student.pk,
                "display_name": student.display_name,
                "group_name": student.current_group.name if student.current_group else None,
                **category_data(student),
                **enrollment_data(student),
            }
            for student in page
        ])
        response.data["groups"] = list(groups.values("id", "name"))
        response["Cache-Control"] = "no-store"
        return response


class StudentEditSerializer(IdentityFieldsMixin, StrictInputSerializer):
    revision = serializers.IntegerField(min_value=0)
    group_change_reason = serializers.CharField(required=False, allow_blank=True, max_length=300)
    display_name = serializers.CharField(max_length=150, required=False)
    group_id = serializers.IntegerField(min_value=1, max_value=2**63 - 1, required=False)


class StudentEditConflict(APIException):
    status_code = 409


class StudentDetailView(APIView):
    def get_permissions(self):
        if self.request.method == "PATCH":
            return [IsAuthenticated(), IsClubSuperAdmin()]
        return super().get_permissions()

    def get(self, request, student_id):
        student = (
            readable_students(request.user).select_related("current_group")
            .prefetch_related("enrollments")
            .filter(pk=student_id).first()
        )
        if student is None:
            raise PermissionDenied("No tienes permiso para acceder a este recurso.")
        data = {
            "id": student.pk,
            "display_name": student.display_name,
            "group_id": student.current_group_id,
            "group_name": student.current_group.name if student.current_group else None,
            "revision": student.revision,
            **category_data(student),
            "public_id": str(student.public_id),
            **enrollment_data(student),
        }
        if request.user.role == UserRole.SUPER_ADMIN:
            data.update(private_profile_data(student))
            data["categories"] = category_options()
            data["can_assign_initial_category"] = student.category is None and not data["is_withdrawn"]
            data["can_withdraw_enrollment"] = data["current_enrollment"] is not None
            data["can_reenroll"] = data["is_withdrawn"]
            data["groups"] = list(TrainingGroup.objects.order_by("name", "pk").values("id", "name"))
        return Response(data, headers={"Cache-Control": "no-store"})

    @transaction.atomic
    def patch(self, request, student_id):
        serializer = StudentEditSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        lock_identity_writes()
        actor = User.objects.select_for_update(no_key=True).filter(pk=request.user.pk, role=UserRole.SUPER_ADMIN, is_active=True).first()
        if actor is None:
            raise PermissionDenied("No tienes permiso para editar la ficha.")
        student = get_object_or_404(
            Student.objects.select_related("current_group").select_for_update(of=("self",)),
            pk=student_id,
        )
        require_current_enrollment(student)
        if data["revision"] != student.revision:
            raise StudentEditConflict("La ficha cambió desde que la abriste. Actualiza antes de guardar.")

        name = data.get("display_name", student.display_name)
        profile = profile_values(data, student)
        reviewed = check_identity(name, profile, exclude_id=student.pk, review_reason=data.get("duplicate_review_reason", ""))
        group = (
            get_object_or_404(TrainingGroup, pk=data["group_id"])
            if "group_id" in data else student.current_group
        )
        changes = {}
        record_profile_changes(changes, {field: getattr(student, field) for field in PROFILE_FIELDS}, profile,
                               reviewed=reviewed, reason=data.get("duplicate_review_reason", ""))
        if name != student.display_name:
            changes["display_name"] = {"before": student.display_name, "after": name}
        if group != student.current_group:
            reason = data.get("group_change_reason", "").strip()
            if not reason:
                raise serializers.ValidationError({"group_change_reason": "Explica el motivo del cambio de grupo."})
            enrollment = Enrollment.objects.select_for_update().get(student=student, ends_at__isnull=True)
            transfer_group(actor, student, enrollment, group, at=timezone.now(), reason=reason)
            changes["group"] = {
                "before": (
                    {"id": student.current_group_id, "name": student.current_group.name}
                    if student.current_group else None
                ),
                "after": {"id": group.pk, "name": group.name},
                "reason": reason,
            }
        if changes:
            student.display_name = name
            student.current_group = group
            student.revision += 1
            for field, value in profile.items():
                setattr(student, field, value)
            student.save(update_fields=["display_name", "current_group", "revision", *PROFILE_FIELDS])
            StudentChange.objects.create(
                actor=actor, student=student, changes=changes
            )
        return Response(
            {"id": student.pk, "revision": student.revision},
            headers={"Cache-Control": "no-store"},
        )
