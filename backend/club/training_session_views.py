from datetime import date, datetime, time, timedelta
from django.db.models import Q
from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied
from rest_framework.pagination import PageNumberPagination
from rest_framework.response import Response
from accounts.models import UserRole
from accounts.pending_registration_views import StrictInputSerializer
from config.time_display import club_timezone, time_context
from .models import TrainingGroup
from .notice_views import NoticeBaseView, publication_groups
from .teaching_assignment_views import ClubDateTimeField
from .training_sessions import cancel_session, create_session, readable_sessions, session_data


class TrainingSessionInput(StrictInputSerializer):
    request_id = serializers.UUIDField()
    group_id = serializers.IntegerField(min_value=1, max_value=2**63-1)
    starts_at = ClubDateTimeField()
    ends_at = ClubDateTimeField()

    def validate(self, data):
        if data['ends_at'] <= data['starts_at']:
            raise serializers.ValidationError({'ends_at':'El término debe ser posterior al inicio.'})
        return data


class CancellationInput(StrictInputSerializer):
    request_id = serializers.UUIDField()
    revision = serializers.IntegerField(min_value=0)
    reason = serializers.CharField(max_length=300)


class SessionQuery(serializers.Serializer):
    day = serializers.DateField(required=False)
    group_id = serializers.IntegerField(required=False, min_value=1, max_value=2**63-1)
    page = serializers.IntegerField(required=False, min_value=1)

    def validate_day(self, value):
        if value == date.max:
            raise serializers.ValidationError('Selecciona una fecha anterior al último día del calendario admitido.')
        return value


def available_groups(user):
    if user.role in (UserRole.SUPER_ADMIN, UserRole.TEACHER):
        return publication_groups(user).order_by('name','pk')
    return TrainingGroup.objects.filter(pk__in=readable_sessions(user).values('group_id')).order_by('name','pk')


class TrainingSessionListView(NoticeBaseView):
    def get(self, request):
        query = SessionQuery(data=request.query_params); query.is_valid(raise_exception=True)
        data = query.validated_data
        now = timezone.now()
        day = data.get('day', timezone.localdate(now, club_timezone()))
        start = datetime.combine(day, time.min, tzinfo=club_timezone())
        end = datetime.combine(day + timedelta(days=1), time.min, tzinfo=club_timezone())
        groups = available_groups(request.user)
        rows = readable_sessions(request.user).filter(starts_at__gte=start, starts_at__lt=end)
        if 'group_id' in data:
            if not groups.filter(pk=data['group_id']).exists():
                raise PermissionDenied('No tienes permiso para consultar ese grupo.')
            rows = rows.filter(group_id=data['group_id'])
        rows = rows.select_related('group','created_by','cancelled_by').order_by('starts_at','pk')
        paginator = PageNumberPagination(); paginator.page_size = 20
        page = paginator.paginate_queryset(rows, request, view=self)
        response = paginator.get_paginated_response([session_data(row, request.user) for row in page])
        response.data.update({'groups':list(groups.values('id','name')), 'day':day.isoformat(),
            'can_create':request.user.role in (UserRole.SUPER_ADMIN, UserRole.TEACHER) and groups.exists(), **time_context(now)})
        return response

    def post(self, request):
        serializer = TrainingSessionInput(data=request.data); serializer.is_valid(raise_exception=True)
        if not publication_groups(request.user).filter(pk=serializer.validated_data['group_id']).exists():
            raise PermissionDenied('No tienes permiso para crear entrenamientos en ese grupo.')
        row, created = create_session(request.user, serializer.validated_data)
        return Response(session_data(row, request.user), status=201 if created else 200)


class TrainingSessionDetailView(NoticeBaseView):
    def get(self, request, session_id):
        row = readable_sessions(request.user).select_related('group','created_by','cancelled_by').filter(pk=session_id).first()
        if row is None:
            raise PermissionDenied('No tienes permiso para consultar este entrenamiento.')
        return Response(session_data(row, request.user))


class TrainingSessionCancelView(NoticeBaseView):
    def post(self, request, session_id):
        serializer = CancellationInput(data=request.data); serializer.is_valid(raise_exception=True)
        return Response(session_data(cancel_session(request.user, session_id, serializer.validated_data), request.user))
