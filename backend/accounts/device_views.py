from django.db import IntegrityError, transaction
from django.utils.decorators import method_decorator
from django.views.decorators.debug import sensitive_post_parameters, sensitive_variables
from rest_framework import serializers
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response

from club.firebase_client import FirebaseError
from club.notice_views import NoticeBaseView
from club.training_sessions import SessionConflict
from .device_service import create_challenge, dispatch_challenge, confirm_challenge, disable_device
from .pending_registration_views import StrictInputSerializer


class DeviceInput(StrictInputSerializer):
    fid = serializers.RegexField(r'^[A-Za-z0-9_-]{22}$', min_length=22, max_length=22, trim_whitespace=False)


class ChallengeInput(DeviceInput):
    request_id = serializers.UUIDField()


class ConfirmationInput(StrictInputSerializer):
    request_id = serializers.UUIDField()
    nonce = serializers.CharField(max_length=43, trim_whitespace=False)


@method_decorator(transaction.non_atomic_requests, name='dispatch')
@method_decorator(sensitive_post_parameters(), name='dispatch')
class DeviceBaseView(NoticeBaseView):
    http_method_names = ['post']

    def read_input(self, request, serializer_class):
        if request.query_params:
            raise ValidationError('Solicitud no válida.')
        serializer = serializer_class(data=request.data)
        serializer.is_valid(raise_exception=True)
        return serializer.validated_data


class DeviceChallengeView(DeviceBaseView):
    @sensitive_variables()
    def post(self, request):
        data = self.read_input(request, ChallengeInput)
        try:
            row, nonce = create_challenge(session_id=request.auth.pk, **data)
        except IntegrityError:
            raise SessionConflict('La preparación cambió. Vuelve a preparar este dispositivo.') from None
        try:
            dispatch_challenge(row, nonce)
        except FirebaseError as error:
            # A timeout does not prove that Google failed to accept the challenge.
            if error.code not in ('send_unconfirmed', 'invalid_response', 'provider_unavailable'):
                return Response({'detail': 'No se pudo preparar este dispositivo. Inténtalo más tarde.'}, status=503)
        return Response({'request_id': str(row.pk), 'status': 'pending'}, status=202)


class DeviceConfirmView(DeviceBaseView):
    @sensitive_variables()
    def post(self, request):
        data = self.read_input(request, ConfirmationInput)
        valid = confirm_challenge(session_id=request.auth.pk, **data)
        if not valid:
            raise ValidationError('No se pudo verificar este dispositivo. Vuelve a prepararlo.')
        return Response({'registered': True})


class DeviceDisableView(DeviceBaseView):
    @sensitive_variables()
    def post(self, request):
        data = self.read_input(request, DeviceInput)
        disable_device(session_id=request.auth.pk, **data)
        return Response(status=204)
