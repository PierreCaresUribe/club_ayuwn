from decimal import Decimal
from django.utils import timezone
from rest_framework import serializers
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import BasePermission, IsAuthenticated
from rest_framework.response import Response
from accounts.models import UserRole
from accounts.pending_registration_views import StrictInputSerializer
from config.time_display import club_timezone, format_club_datetime
from .evaluations import (authorized_student, correct_evaluation, create_evaluation, evaluation_data,
                          readable_evaluation, student_context, visible_evaluations)
from .notice_views import NoticeBaseView
from .training_sessions import public_actor


class GradeField(serializers.DecimalField):
    def __init__(self, **kwargs):
        super().__init__(max_digits=3, decimal_places=1, min_value=Decimal('1.0'), max_value=Decimal('7.0'), **kwargs)


class EvaluationInput(StrictInputSerializer):
    request_id = serializers.UUIDField()
    student_revision = serializers.IntegerField(min_value=0)
    evaluation_date = serializers.DateField()
    criterion = serializers.CharField(max_length=150)
    grade = GradeField()

    def validate_evaluation_date(self, value):
        if value > timezone.localdate(timezone=club_timezone()):
            raise serializers.ValidationError('La fecha de evaluación no puede ser futura.')
        return value


class EvaluationCorrectionInput(StrictInputSerializer):
    request_id = serializers.UUIDField()
    revision = serializers.IntegerField(min_value=0)
    grade = GradeField()
    reason = serializers.CharField(max_length=300)


class EvaluationWritePermission(BasePermission):
    def has_permission(self, request, view):
        return request.method != 'POST' or request.user.role == UserRole.TEACHER


class EvaluationListView(NoticeBaseView):
    permission_classes = [IsAuthenticated, EvaluationWritePermission]

    def get(self, request, student_id):
        student = authorized_student(request.user, student_id)
        rows = visible_evaluations(request.user, student_id).order_by('-evaluation_date', '-created_at', '-pk')
        paginator = PageNumberPagination(); paginator.page_size = 20
        page = paginator.paginate_queryset(rows, request, view=self)
        response = paginator.get_paginated_response([evaluation_data(row, request.user) for row in page])
        response.data.update(student_context(student, request.user))
        return response

    def post(self, request, student_id):
        serializer = EvaluationInput(data=request.data); serializer.is_valid(raise_exception=True)
        row, created = create_evaluation(request.user, student_id, serializer.validated_data)
        return Response(evaluation_data(row, request.user), status=201 if created else 200)


class EvaluationDetailView(NoticeBaseView):
    def get(self, request, evaluation_id):
        return Response(evaluation_data(readable_evaluation(request.user, evaluation_id), request.user))


class EvaluationCorrectionView(NoticeBaseView):
    permission_classes = [IsAuthenticated, EvaluationWritePermission]

    def post(self, request, evaluation_id):
        serializer = EvaluationCorrectionInput(data=request.data); serializer.is_valid(raise_exception=True)
        return Response(evaluation_data(correct_evaluation(request.user, evaluation_id, serializer.validated_data), request.user))


class EvaluationHistoryView(NoticeBaseView):
    def get(self, request, evaluation_id):
        row = readable_evaluation(request.user, evaluation_id)
        paginator = PageNumberPagination(); paginator.page_size = 20
        page = paginator.paginate_queryset(row.changes.select_related('actor').order_by('-created_at', '-pk'), request, view=self)
        response = paginator.get_paginated_response([{
            'id': change.pk, 'action': change.action,
            'before_grade': format(change.before_grade, '.1f') if change.before_grade is not None else None,
            'after_grade': format(change.after_grade, '.1f'), 'actor_name': public_actor(change.actor),
            'reason': change.reason if request.user.role != UserRole.GUARDIAN else None,
            'effective_at_display': format_club_datetime(change.effective_at),
            'created_at_display': format_club_datetime(change.created_at),
        } for change in page])
        response.data['evaluation'] = evaluation_data(row, request.user)
        return response
