from django.db.models import Exists, OuterRef, Q
from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied
from rest_framework.pagination import PageNumberPagination
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.models import UserRole

from .models import Guardianship, Student, TeachingAssignment, TrainingGroup


def readable_students(user):
    students = Student.objects.all()
    if user.role == UserRole.SUPER_ADMIN:
        return students

    now = timezone.now()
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
            students.select_related("current_group"), request, view=self
        )
        response = paginator.get_paginated_response([
            {
                "id": student.pk,
                "display_name": student.display_name,
                "group_name": student.current_group.name if student.current_group else None,
            }
            for student in page
        ])
        response.data["groups"] = list(groups.values("id", "name"))
        response["Cache-Control"] = "no-store"
        return response

class StudentDetailView(APIView):
    def get(self, request, student_id):
        student = (
            readable_students(request.user)
            .filter(pk=student_id)
            .values("id", "display_name")
            .first()
        )
        if student is None:
            raise PermissionDenied("No tienes permiso para acceder a este recurso.")
        return Response(student)
