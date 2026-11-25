from django.db import transaction, IntegrityError
from django.utils.decorators import method_decorator
from django.views.decorators.debug import sensitive_post_parameters, sensitive_variables
from rest_framework import serializers
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import IsAuthenticated, AllowAny
from rest_framework.response import Response

from club.notice_views import NoticeBaseView
from club.training_sessions import SessionConflict
from config.time_display import format_club_datetime
from .activation_limit import consume_activation_request
from .client_address import get_client_address
from .pending_registration_views import StrictInputSerializer
from .activation_views import ActivationSerializer
from .recovery_service import issue_recovery, recover_password, RecoveryStatus
from .views import IsClubSuperAdmin
from .models import User


class RecoveryIssueInput(StrictInputSerializer):
    request_id=serializers.UUIDField()
    identity_verified=serializers.BooleanField()


@method_decorator(sensitive_post_parameters(),name='dispatch')
class RecoveryIssueView(NoticeBaseView):
    permission_classes=[IsAuthenticated,IsClubSuperAdmin]
    http_method_names=['post']

    @sensitive_variables()
    def post(self,request,user_id):
        if request.query_params: raise ValidationError('Solicitud no válida.')
        data=RecoveryIssueInput(data=request.data); data.is_valid(raise_exception=True)
        try:
            row=issue_recovery(actor_id=request.user.pk,user_id=user_id,**data.validated_data)
        except IntegrityError:
            raise SessionConflict('La emisión no se confirmó. Revisa la cuenta antes de generar otro código.') from None
        return Response({'recovery':{'id':str(row.id),'username':request.user.username if user_id==request.user.pk else
            User.objects.get(pk=user_id).username,
            'code':row.code,'expires_at_display':format_club_datetime(row.expires_at),
            'ttl_minutes':30,'max_attempts':5}}, status=201 if row.code is not None else 200)


@method_decorator(transaction.non_atomic_requests,name='dispatch')
@method_decorator(sensitive_post_parameters('code','new_password'),name='dispatch')
class PasswordRecoveryView(NoticeBaseView):
    authentication_classes=[]
    permission_classes=[AllowAny]
    http_method_names=['post']

    def initial(self,request,*args,**kwargs):
        self.retry_after=consume_activation_request(get_client_address(request),purpose='recovery')
        super().initial(request,*args,**kwargs)

    @sensitive_variables()
    def post(self,request):
        if self.retry_after:
            return Response({'detail':'Demasiadas solicitudes. Espera antes de volver a intentar.'},status=429,
                headers={'Retry-After':str(self.retry_after)})
        if request.query_params: raise ValidationError('Solicitud no válida.')
        data=ActivationSerializer(data=request.data); data.is_valid(raise_exception=True)
        result=recover_password(**data.validated_data)
        if result.status==RecoveryStatus.COMPLETED:
            return Response({'status':'completed','detail':'Contraseña actualizada. Inicia sesión con tu nueva contraseña.'})
        if result.status==RecoveryStatus.PASSWORD_REJECTED:
            return Response({'new_password':list(result.password_errors)},status=400)
        return Response({'detail':'No se pudo recuperar el acceso. Revisa el usuario y el código o solicita uno nuevo al club.'},status=400)
