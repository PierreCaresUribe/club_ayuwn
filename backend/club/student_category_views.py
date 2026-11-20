from django.db import transaction
from django.shortcuts import get_object_or_404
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
from .models import Student, StudentCategory
from .student_categories import category_data, record_initial_category
from .views import StudentEditConflict
from .enrollments import require_current_enrollment


class InitialCategoryInput(StrictInputSerializer):
    revision = serializers.IntegerField(min_value=0)
    category = serializers.ChoiceField(choices=StudentCategory.choices)


class StudentInitialCategoryView(APIView):
    permission_classes = [IsAuthenticated, IsClubSuperAdmin]
    parser_classes = [JSONParser]
    renderer_classes = [JSONRenderer]
    http_method_names = ["post", "options"]

    @transaction.atomic
    def post(self, request, student_id):
        serializer = InitialCategoryInput(data=request.data)
        serializer.is_valid(raise_exception=True)
        actor = User.objects.select_for_update().filter(
            pk=request.user.pk, role=UserRole.SUPER_ADMIN, is_active=True,
        ).first()
        if actor is None:
            raise PermissionDenied("No tienes permiso para registrar la categoría inicial.")
        student = get_object_or_404(Student.objects.select_for_update(), pk=student_id)
        require_current_enrollment(student)
        if student.category is not None:
            raise StudentEditConflict("La alumna ya tiene categoría. Este registro no permite cambiarla.")
        if student.revision != serializer.validated_data["revision"]:
            raise StudentEditConflict("La ficha cambió desde que la abriste. Recárgala antes de continuar.")
        student.category = serializer.validated_data["category"]
        student.revision += 1
        student.save(update_fields=["category", "revision"])
        record_initial_category(actor, student)
        return Response({"id": student.pk, "revision": student.revision, **category_data(student)},
                        headers={"Cache-Control": "no-store"})
