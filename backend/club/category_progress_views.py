from rest_framework import serializers
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import BasePermission, IsAuthenticated
from rest_framework.response import Response
from accounts.models import UserRole
from accounts.pending_registration_views import StrictInputSerializer
from .category_progress import category_context, change_category, history_data
from .evaluations import authorized_student
from .models import StudentCategory, StudentChange
from .notice_views import NoticeBaseView


class CategoryDecisionInput(StrictInputSerializer):
    request_id = serializers.UUIDField()
    revision = serializers.IntegerField(min_value=0)
    category = serializers.ChoiceField(choices=StudentCategory.choices)
    reason = serializers.CharField(max_length=300)


class CategoryDecisionPermission(BasePermission):
    def has_permission(self, request, view):
        return request.method != 'POST' or request.user.role == UserRole.TEACHER


class CategoryProgressView(NoticeBaseView):
    permission_classes = [IsAuthenticated, CategoryDecisionPermission]

    def get(self, request, student_id):
        student = authorized_student(request.user, student_id)
        rows = StudentChange.objects.filter(student=student, changes__has_key='category').select_related('actor').order_by('-created_at', '-pk')
        paginator = PageNumberPagination(); paginator.page_size = 20
        page = paginator.paginate_queryset(rows, request, view=self)
        response = paginator.get_paginated_response([history_data(event, request.user) for event in page])
        response.data.update(category_context(student, request.user))
        return response

    def post(self, request, student_id):
        serializer = CategoryDecisionInput(data=request.data); serializer.is_valid(raise_exception=True)
        return Response(category_context(change_category(request.user, student_id, serializer.validated_data), request.user))
