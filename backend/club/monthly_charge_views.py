from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.db.models import Exists, OuterRef, Subquery
from rest_framework import serializers
from rest_framework.permissions import BasePermission, IsAuthenticated
from rest_framework.response import Response

from accounts.models import UserRole
from accounts.pending_registration_views import StrictInputSerializer
from accounts.views import IsClubSuperAdmin
from config.time_display import club_timezone, time_context
from .models import MonthlyCharge, PaymentCredit
from .monthly_charges import charge_data, financial_students, issue_charge, preview_charge
from .notice_views import NoticeBaseView
from .tariff_views import MonthField, paginate


class ChargeQuery(StrictInputSerializer):
    month = MonthField(required=False)
    search = serializers.CharField(max_length=150, required=False, allow_blank=True, default='')
    student_id = serializers.IntegerField(min_value=1, max_value=2**63-1, required=False)
    page = serializers.IntegerField(min_value=1, required=False)


class PreviewQuery(StrictInputSerializer):
    month = MonthField()
    due_day = serializers.IntegerField(min_value=1, max_value=31, default=5)


class IssueInput(StrictInputSerializer):
    request_id = serializers.UUIDField()
    preview_token = serializers.CharField(max_length=8000, trim_whitespace=False)


class FinancialPermission(BasePermission):
    def has_permission(self, request, view):
        return request.user.role in (UserRole.SUPER_ADMIN, UserRole.GUARDIAN)


class MonthlyChargeListView(NoticeBaseView):
    permission_classes = [IsAuthenticated, FinancialPermission]
    http_method_names = ['get','head','options']

    def get(self, request):
        query = ChargeQuery(data=request.query_params); query.is_valid(raise_exception=True)
        filters = query.validated_data
        if request.user.role==UserRole.GUARDIAN:
            from .guardian_statement import guardian_statement
            return guardian_statement(request,filters)
        students = financial_students(request.user)
        if 'student_id' in filters:
            student = get_object_or_404(students, pk=filters['student_id'])
            students = students.filter(pk=student.pk)
        rows = MonthlyCharge.objects.filter(student_id__in=students.values('pk')).select_related('student','cancellation','replacement')
        rows = rows.annotate(payment_recorded=Exists(PaymentCredit.objects.filter(monthly_charge_id=OuterRef('pk'))),
            recorded_transfer_id=Subquery(PaymentCredit.objects.filter(monthly_charge_id=OuterRef('pk')).values('transfer_id')[:1]))
        if 'month' in filters: rows = rows.filter(month=filters['month'])
        rows = rows.filter(student__display_name__icontains=filters['search']).order_by('-month','student__display_name','pk')
        today = timezone.localdate(timezone=club_timezone())
        response = paginate(request,self,rows,lambda row:charge_data(row,today=today))
        response.data.update({'can_issue':request.user.role==UserRole.SUPER_ADMIN,
            'current_month':today.strftime('%Y-%m'), 'default_due_day':5, **time_context()})
        return response


class MonthlyChargeOptionsView(NoticeBaseView):
    permission_classes = [IsAuthenticated, IsClubSuperAdmin]
    http_method_names = ['get','head','options']

    def get(self, request):
        query = ChargeQuery(data=request.query_params); query.is_valid(raise_exception=True)
        rows = financial_students(request.user).filter(display_name__icontains=query.validated_data['search']).order_by('display_name','pk')
        return paginate(request,self,rows,lambda row:{'id':row.pk,'name':row.display_name})


class MonthlyChargePreviewView(NoticeBaseView):
    permission_classes = [IsAuthenticated, IsClubSuperAdmin]
    http_method_names = ['get','head','options']

    def get(self,request,student_id):
        query = PreviewQuery(data=request.query_params); query.is_valid(raise_exception=True)
        return Response(preview_charge(request.user,student_id,query.validated_data['month'],query.validated_data['due_day']))


class MonthlyChargeIssueView(NoticeBaseView):
    permission_classes = [IsAuthenticated, IsClubSuperAdmin]
    http_method_names = ['post','options']

    def post(self,request,student_id):
        serializer = IssueInput(data=request.data); serializer.is_valid(raise_exception=True)
        row,replayed = issue_charge(request.user,student_id,serializer.validated_data)
        return Response({'charge':charge_data(row),'replayed':replayed},status=200 if replayed else 201)
