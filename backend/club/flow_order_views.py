import hmac

from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from django.views.decorators.csrf import csrf_exempt
from rest_framework import serializers
from rest_framework.parsers import FormParser, JSONParser
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from accounts.pending_registration_views import StrictInputSerializer
from accounts.views import IsClubSuperAdmin
from accounts.models import User, UserRole
from config.time_display import format_club_datetime
from rest_framework.permissions import IsAuthenticated
from .flow_client import FlowError
from .flow_payments import (authorize,create_order,fingerprint,order_data,source,verify_order)
from .models import FlowOrder
from .notice_views import NoticeBaseView
from .tariff_views import paginate


class OrderInput(StrictInputSerializer):
    request_id = serializers.UUIDField()
    email = serializers.EmailField(max_length=254)


class FlowOrderCreateView(NoticeBaseView):
    http_method_names = ['post']

    def post(self,request,kind,charge_id):
        if kind not in ('monthly','extraordinary') or request.query_params:
            return Response({'detail':'Solicitud no válida.'},status=400)
        data=OrderInput(data=request.data);data.is_valid(raise_exception=True)
        try:
            order,replayed=create_order(request.user,kind,charge_id,data.validated_data)
        except FlowError as error:
            return Response({'detail':'Los pagos de prueba no están habilitados o requieren revisar la configuración.',
                             'code':error.code},status=503)
        return Response({'order':order_data(order,request.user),'replayed':replayed},
                        status=202 if order.state in ('creating','unknown','review') else 200 if replayed else 201)


class FlowOrderDetailView(NoticeBaseView):
    http_method_names = ['get']

    def get(self,request,order_id):
        order=get_object_or_404(FlowOrder,pk=order_id)
        result={'order':order_data(order,request.user)}
        if User.objects.filter(pk=request.user.pk,is_active=True,role=UserRole.SUPER_ADMIN).exists():
            result['history']=[{'action':row.action,'code':row.code,'at':format_club_datetime(row.created_at)}
                               for row in order.events.order_by('-id')[:20]]
            result['requested_by_id']=order.requested_by_id
        return Response(result)


class FlowOrderListView(NoticeBaseView):
    permission_classes=[IsAuthenticated,IsClubSuperAdmin]
    http_method_names=['get']

    def get(self,request):
        if set(request.query_params)-{'page'}:
            return Response({'detail':'Filtro no válido.'},status=400)
        if 'page' in request.query_params:
            field=serializers.IntegerField(min_value=1)
            field.run_validation(request.query_params['page'])
        rows=FlowOrder.objects.select_related('monthly_charge','extraordinary_charge').order_by('-created_at','pk')
        return paginate(request,self,rows,lambda row:order_data(row,request.user))


class FlowOrderVerifyView(NoticeBaseView):
    http_method_names = ['post']

    def post(self,request,order_id):
        if request.query_params or request.data!={}:
            return Response({'detail':'La consulta no acepta parámetros.'},status=400)
        order=get_object_or_404(FlowOrder,pk=order_id)
        authorize(request.user,source(order).student_id)
        order,confirmed=verify_order(order)
        return Response({'order':order_data(order,request.user),'verification_confirmed':confirmed},
                        status=200 if confirmed else 202)


class CallbackInput(StrictInputSerializer):
    token=serializers.RegexField(r'^[A-Za-z0-9_-]{16,512}$',max_length=512,trim_whitespace=False)


class FlowConfirmationView(NoticeBaseView):
    authentication_classes=[]
    permission_classes=[AllowAny]
    parser_classes=[FormParser,JSONParser]
    http_method_names=['post']

    def post(self,request,order_id):
        nonce=request.query_params.get('nonce','')
        order=get_object_or_404(FlowOrder,pk=order_id)
        if (set(request.query_params)!={'nonce'} or len(request.query_params.getlist('nonce'))!=1 or
            not 16<=len(nonce)<=64 or not hmac.compare_digest(fingerprint(nonce),order.callback_digest)):
            return Response({'detail':'Confirmación no disponible.'},status=404)
        data=CallbackInput(data=request.data);data.is_valid(raise_exception=True)
        order,confirmed=verify_order(order,token=data.validated_data['token'])
        return Response({'received':True,'verified':confirmed},status=200 if confirmed else 503)


@csrf_exempt
def flow_return(request):
    response=HttpResponse('<!doctype html><html lang="es"><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        '<title>Club Ayüwn · Pago de prueba</title><h1>Vuelve a Club Ayüwn</h1>'
        '<p>La aplicación comprobará el resultado con Flow Sandbox. Esta página no confirma que el pago se haya realizado.</p>'
        '</html>',content_type='text/html; charset=utf-8')
    response['Cache-Control']='no-store'
    response['Content-Security-Policy']="default-src 'none'; frame-ancestors 'none'; base-uri 'none'"
    return response
