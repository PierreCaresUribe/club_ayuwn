from django.db.models import Exists, OuterRef, Q
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.models import UserRole

from .models import Guardianship, Student, TeachingAssignment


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


class StudentListView(APIView):
    def get(self, request):
        students = readable_students(request.user).order_by("pk")
        return Response(list(students.values("id", "display_name")))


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
