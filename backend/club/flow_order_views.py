import hmac

from django.http import HttpResponse
from django.db.models import Q, Value, Sum, F
from django.db.models.functions import Concat, Coalesce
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
from .models import FlowOrder, FlowOrderEvent
from .notice_views import NoticeBaseView
from .tariff_views import paginate


class FlowReviewQuery(StrictInputSerializer):
    page=serializers.IntegerField(min_value=1,required=False)
    state=serializers.ChoiceField(choices=['all','attention','creating','unknown','pending','review',
        'paid','excess','rejected','cancelled'],required=False,default='all')
    search=serializers.CharField(max_length=150,required=False,allow_blank=True,default='')


def review_rows():
    return FlowOrder.objects.select_related('monthly_charge__student','extraordinary_charge__student').annotate(
        responsible_name=Concat('requested_by__first_name',Value(' '),'requested_by__last_name'),
        excess_refunded_total=Coalesce(Sum('excess_refunds__amount'), Value(0)))


def admin_review_data(order,user):
    data=order_data(order,user)
    charge=source(order)
    data.update(student_name=charge.student.display_name,
        concept='Mensualidad ordinaria' if order.monthly_charge_id else charge.concept,
        requested_by_name=order.responsible_name.strip() or 'Apoderado')
    if order.state=='rejected' and data['state_name'].startswith('Correo no aceptado'):
        data['state_name']='Creación rechazada: correo no aceptado'
    return data


class OrderInput(StrictInputSerializer):
    request_id = serializers.UUIDField()
    email = serializers.EmailField(max_length=254)
    confirm_real_payment = serializers.BooleanField(required=False)


class FlowOrderCreateView(NoticeBaseView):
    http_method_names = ['post']

    def post(self,request,kind,charge_id):
        if kind not in ('monthly','extraordinary') or request.query_params:
            return Response({'detail':'Solicitud no válida.'},status=400)
        data=OrderInput(data=request.data);data.is_valid(raise_exception=True)
        try:
            order,replayed=create_order(request.user,kind,charge_id,data.validated_data)
        except FlowError as error:
            return Response({'detail':'Los pagos no están habilitados o requieren revisar la configuración.',
                             'code':error.code},status=503)
        return Response({'order':order_data(order,request.user),'replayed':replayed},
                        status=202 if order.state in ('creating','unknown','review') else 200 if replayed else 201)


class FlowOrderDetailView(NoticeBaseView):
    http_method_names = ['get']

    def get(self,request,order_id):
        order=get_object_or_404(review_rows(),pk=order_id)
        result={'order':order_data(order,request.user)}
        if User.objects.filter(pk=request.user.pk,is_active=True,role=UserRole.SUPER_ADMIN).exists():
            result['order']=admin_review_data(order,request.user)
            result['history']=[{'action':row.action,'code':row.code,'at':format_club_datetime(row.created_at)}
                               for row in order.events.order_by('-id')[:20]]
            result['requested_by_id']=order.requested_by_id
        return Response(result)


class FlowOrderListView(NoticeBaseView):
    permission_classes=[IsAuthenticated,IsClubSuperAdmin]
    http_method_names=['get']

    def get(self,request):
        query=FlowReviewQuery(data=request.query_params);query.is_valid(raise_exception=True)
        filters=query.validated_data
        rows=review_rows().order_by('-created_at','pk')
        if filters['state']=='attention':
            rows=rows.filter(Q(state__in=['creating','unknown','pending','review']) |
                             Q(state='excess', excess_refunded_total__lt=F('amount')))
        elif filters['state']!='all':rows=rows.filter(state=filters['state'])
        if filters['search']:
            rows=rows.filter(Q(monthly_charge__student__display_name__icontains=filters['search']) |
                             Q(extraordinary_charge__student__display_name__icontains=filters['search']))
        return paginate(request,self,rows,lambda row:admin_review_data(row,request.user))


class FlowOrderVerifyView(NoticeBaseView):
    http_method_names = ['post']

    def post(self,request,order_id):
        if request.query_params or request.data!={}:
            return Response({'detail':'La consulta no acepta parámetros.'},status=400)
        order=get_object_or_404(FlowOrder,pk=order_id)
        actor=authorize(request.user,source(order).student_id)
        if actor.role==UserRole.SUPER_ADMIN:
            FlowOrderEvent.objects.create(order=order,action='admin_recheck',code=f'actor:{actor.pk}')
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
        '<title>Club Ayüwn · Resultado del pago</title><h1>Vuelve a Club Ayüwn</h1>'
        '<p>La aplicación comprobará el resultado directamente con Flow. Esta página no confirma que el pago se haya realizado.</p>'
        '</html>',content_type='text/html; charset=utf-8')
    response['Cache-Control']='no-store'
    response['Content-Security-Policy']="default-src 'none'; frame-ancestors 'none'; base-uri 'none'"
    return response
