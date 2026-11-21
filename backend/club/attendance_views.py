from rest_framework import serializers
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import BasePermission, IsAuthenticated
from rest_framework.response import Response
from accounts.models import UserRole
from accounts.pending_registration_views import StrictInputSerializer
from config.time_display import format_club_datetime
from .attendance import confirm_attendance, correct_attendance, readable_record, readable_session, record_data, roster_data
from .models import AttendanceStatus
from .notice_views import NoticeBaseView
from .training_sessions import public_actor


class AttendanceItem(StrictInputSerializer):
    student_id = serializers.IntegerField(min_value=1,max_value=2**63-1)
    status = serializers.ChoiceField(choices=AttendanceStatus.choices)


class AttendanceInput(StrictInputSerializer):
    request_id = serializers.UUIDField()
    revision = serializers.IntegerField(min_value=0)
    roster_token = serializers.RegexField(r'^[a-f0-9]{64}$')
    records = AttendanceItem(many=True,allow_empty=False,max_length=1000)

    def validate_records(self, value):
        if len({item['student_id'] for item in value}) != len(value):
            raise serializers.ValidationError('No repitas una alumna en la misma lista.')
        return sorted(value,key=lambda item:item['student_id'])


class AttendanceCorrectionInput(StrictInputSerializer):
    request_id = serializers.UUIDField()
    revision = serializers.IntegerField(min_value=0)
    status = serializers.ChoiceField(choices=AttendanceStatus.choices)
    reason = serializers.CharField(max_length=300)


class AttendanceWritePermission(BasePermission):
    def has_permission(self,request,view):
        return request.method != 'POST' or request.user.role == UserRole.TEACHER


class AttendanceView(NoticeBaseView):
    permission_classes = [IsAuthenticated, AttendanceWritePermission]
    def get(self,request,session_id):
        return Response(roster_data(readable_session(request.user,session_id),request.user))

    def post(self,request,session_id):
        serializer = AttendanceInput(data=request.data);serializer.is_valid(raise_exception=True)
        return Response(roster_data(confirm_attendance(request.user,session_id,serializer.validated_data),request.user))


class AttendanceCorrectionView(NoticeBaseView):
    permission_classes = [IsAuthenticated, AttendanceWritePermission]
    def post(self,request,record_id):
        serializer = AttendanceCorrectionInput(data=request.data);serializer.is_valid(raise_exception=True)
        record,session = correct_attendance(request.user,record_id,serializer.validated_data)
        return Response(record_data(record,request.user,session))


class AttendanceHistoryView(NoticeBaseView):
    def get(self,request,record_id):
        record,session = readable_record(request.user,record_id)
        rows = record.changes.select_related('actor').order_by('-created_at','-pk')
        paginator = PageNumberPagination();paginator.page_size = 20
        page = paginator.paginate_queryset(rows,request,view=self)
        response = paginator.get_paginated_response([{
            'id':row.pk,'before_status':row.before_status,'after_status':row.after_status,
            'actor_name':public_actor(row.actor),
            'reason':row.reason if request.user.role != UserRole.GUARDIAN else None,
            'effective_at_display':format_club_datetime(row.effective_at),'created_at_display':format_club_datetime(row.created_at),
            'justification_applicable_before':row.before_status == AttendanceStatus.ABSENT,
            'justification_applicable_after':row.after_status == AttendanceStatus.ABSENT,
        } for row in page])
        response.data['record'] = record_data(record,request.user,session)
        return response
