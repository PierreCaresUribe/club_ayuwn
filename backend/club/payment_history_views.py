from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.exceptions import NotFound
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from config.time_display import club_timezone, time_context
from .monthly_charge_views import FinancialPermission, ChargeQuery
from .notice_views import NoticeBaseView
from .payment_history import filtered_payments, payment_data, payment_rows
from .tariff_views import paginate


class PaymentHistoryListView(NoticeBaseView):
    permission_classes=[IsAuthenticated,FinancialPermission]
    http_method_names=['get','head','options']

    def get(self,request):
        query=ChargeQuery(data=request.query_params);query.is_valid(raise_exception=True)
        rows=filtered_payments(request.user,query.validated_data)
        response=paginate(request,self,rows,lambda row:payment_data(row,request.user))
        response.data.update(current_month=timezone.localdate(timezone=club_timezone()).strftime('%Y-%m'),
                             **time_context())
        return response


class PaymentHistoryDetailView(NoticeBaseView):
    permission_classes=[IsAuthenticated,FinancialPermission]
    http_method_names=['get','head','options']

    def get(self,request,source,payment_id):
        if request.query_params:
            return Response({'detail':'Solicitud no válida.'},status=400)
        field={'flow':'order_id','transfer':'transfer_id'}.get(source)
        if field is None:raise NotFound('Pago no disponible.')
        row=get_object_or_404(payment_rows(request.user,private=True),**{field:payment_id})
        return Response({'payment':payment_data(row,request.user,detail=True)})
