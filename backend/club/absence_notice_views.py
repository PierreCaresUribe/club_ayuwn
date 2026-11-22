from rest_framework import serializers
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import BasePermission, IsAuthenticated
from rest_framework.response import Response
from rest_framework.exceptions import PermissionDenied
from django.utils import timezone
from accounts.models import UserRole
from accounts.pending_registration_views import StrictInputSerializer
from config.time_display import club_timezone, time_context
from .absence_notices import (notice_data, notice_students, notifying_students, register_notice, scoped_periods, validate_period, visible_notices)
from .notice_views import NoticeBaseView


class AbsenceInput(StrictInputSerializer):
    request_id=serializers.UUIDField()
    student_id=serializers.IntegerField(min_value=1,max_value=2**63-1)
    from_date=serializers.DateField()
    to_date=serializers.DateField()
    reason=serializers.CharField(max_length=300,allow_blank=True,required=False,default='')

    def validate(self,data):
        validate_period(data['from_date'],data['to_date']);return data


class AbsenceQuery(serializers.Serializer):
    student_id=serializers.IntegerField(min_value=1,max_value=2**63-1,required=False)
    page=serializers.IntegerField(min_value=1,required=False)


class AbsenceWritePermission(BasePermission):
    def has_permission(self,request,view):return request.method!='POST' or request.user.role==UserRole.GUARDIAN


class AbsenceNoticeListView(NoticeBaseView):
    permission_classes=[IsAuthenticated,AbsenceWritePermission]

    def get(self,request):
        query=AbsenceQuery(data=request.query_params);query.is_valid(raise_exception=True)
        students=notice_students(request.user).order_by('display_name','pk')
        rows=visible_notices(request.user).select_related('student','author').order_by('-created_at','-pk')
        student_id=query.validated_data.get('student_id')
        if student_id is not None:
            if not students.filter(pk=student_id).exists():raise PermissionDenied('No tienes permiso para consultar avisos de esta alumna.')
            rows=rows.filter(student_id=student_id)
        paginator=PageNumberPagination();paginator.page_size=20
        page=paginator.paginate_queryset(rows,request,view=self)
        periods=scoped_periods(request.user,page)
        response=paginator.get_paginated_response([notice_data(row,request.user,allowed_periods=periods.get(row.student_id)) for row in page])
        eligible=set(notifying_students(request.user).values_list('pk',flat=True))
        response.data.update({'students':[{'id':student.pk,'name':student.display_name,'can_notify':student.pk in eligible} for student in students],
            'can_create':bool(eligible),'today':timezone.localdate(timezone=club_timezone()).isoformat(),**time_context()})
        return response

    def post(self,request):
        serializer=AbsenceInput(data=request.data);serializer.is_valid(raise_exception=True)
        row,created=register_notice(request.user,serializer.validated_data)
        return Response(notice_data(row,request.user),status=201 if created else 200)
