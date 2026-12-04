from django.shortcuts import get_object_or_404
from django.db.models import Exists, OuterRef, Subquery
from rest_framework import serializers
from rest_framework.response import Response
from accounts.models import UserRole
from accounts.views import IsClubSuperAdmin
from rest_framework.permissions import IsAuthenticated
from accounts.pending_registration_views import StrictInputSerializer
from .extraordinary_charges import collection_dates, extraordinary_data, register_extraordinary, entry_suggestion
from .notice_views import NoticeBaseView
from .models import ExtraordinaryCharge, PaymentCredit
from .monthly_charge_views import ChargeQuery, MonthlyChargeListView
from .monthly_charges import financial_students
from .tariff_views import CLPField, MonthField, paginate


class ExtraordinaryInput(StrictInputSerializer):
    request_id=serializers.UUIDField()
    student_id=serializers.IntegerField(min_value=1,max_value=2**63-1)
    concept=serializers.CharField(max_length=120)
    purpose=serializers.ChoiceField(choices=['entry','other','demo'])
    period=MonthField()
    amount=CLPField(min_value=1,max_value=2147483647)
    reason=serializers.CharField(max_length=300)
    timing=serializers.ChoiceField(choices=['immediate','next_month'])
    due_day=serializers.IntegerField(min_value=1,max_value=31,default=5)
    expected_collection_month=MonthField()


class SuggestionQuery(StrictInputSerializer):
    period=MonthField()


class EntrySuggestionView(NoticeBaseView):
    permission_classes=[IsAuthenticated,IsClubSuperAdmin]
    http_method_names=['get','head','options']

    def get(self,request,student_id):
        query=SuggestionQuery(data=request.query_params);query.is_valid(raise_exception=True)
        return Response(entry_suggestion(request.user,student_id,query.validated_data['period']))


class ExtraordinaryChargeListView(MonthlyChargeListView):
    http_method_names=['get','post','head','options']

    def get(self,request):
        query=ChargeQuery(data=request.query_params);query.is_valid(raise_exception=True)
        data=query.validated_data;students=financial_students(request.user)
        if 'student_id' in data:students=students.filter(pk=get_object_or_404(students,pk=data['student_id']).pk)
        rows=ExtraordinaryCharge.objects.filter(student_id__in=students.values('pk'),student__display_name__icontains=data['search']).select_related('student','cancellation','replacement').order_by('-collection_month','student__display_name','-issued_at','pk')
        rows=rows.annotate(payment_recorded=Exists(PaymentCredit.objects.filter(extraordinary_charge_id=OuterRef('pk'))),
            recorded_transfer_id=Subquery(PaymentCredit.objects.filter(extraordinary_charge_id=OuterRef('pk')).values('transfer_id')[:1]))
        if 'month' in data:rows=rows.filter(collection_month=data['month'])
        response=paginate(request,self,rows,lambda row:extraordinary_data(row,request.user))
        immediate,_=collection_dates('immediate',5);following,following_due=collection_dates('next_month',5)
        from .flow_environment import automatic_demo_available
        response.data.update({'can_create':request.user.role==UserRole.SUPER_ADMIN,
            'real_demo_available':request.user.role==UserRole.SUPER_ADMIN and automatic_demo_available(),
            'current_month':immediate.strftime('%Y-%m'),'next_collection_month':following.strftime('%Y-%m'),
            'next_due_date':following_due.isoformat()})
        return response

    def post(self,request):
        from rest_framework.exceptions import PermissionDenied
        if request.user.role!=UserRole.SUPER_ADMIN:raise PermissionDenied('Solo Administración registra cobros extraordinarios.')
        serializer=ExtraordinaryInput(data=request.data);serializer.is_valid(raise_exception=True)
        row,replayed=register_extraordinary(request.user,serializer.validated_data)
        return Response({'charge':extraordinary_data(row,request.user),'replayed':replayed},status=200 if replayed else 201)
