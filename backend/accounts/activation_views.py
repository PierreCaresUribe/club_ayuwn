"""Primera activación pública; nunca registra usuarios ni emite sesiones."""
from django.conf import settings
from django.db import transaction
from django.utils.decorators import method_decorator
from django.views.decorators.debug import sensitive_post_parameters, sensitive_variables
from rest_framework import serializers, status
from rest_framework.parsers import JSONParser
from rest_framework.permissions import AllowAny
from rest_framework.renderers import JSONRenderer
from rest_framework.response import Response
from rest_framework.views import APIView

from .activation_limit import consume_activation_request
from .client_address import get_client_address
from .activation_service import ActivationStatus, activate_account
from .pending_registration_views import StrictInputSerializer


class ActivationSerializer(StrictInputSerializer):
    username = serializers.CharField(max_length=150)
    code = serializers.CharField(max_length=64, trim_whitespace=False, write_only=True)
    new_password = serializers.CharField(
        max_length=settings.PASSWORD_MAX_LENGTH, trim_whitespace=False, write_only=True,
    )


@method_decorator(transaction.non_atomic_requests, name="dispatch")
@method_decorator(sensitive_post_parameters("code", "new_password"), name="dispatch")
class AccountActivationView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]
    parser_classes = [JSONParser]
    renderer_classes = [JSONRenderer]

    def initial(self, request, *args, **kwargs):
        # Before parsing input, including malformed JSON and unknown usernames.
        self.retry_after = consume_activation_request(get_client_address(request))
        super().initial(request, *args, **kwargs)

    def finalize_response(self, request, response, *args, **kwargs):
        response = super().finalize_response(request, response, *args, **kwargs)
        response["Cache-Control"] = "no-store"
        response["Pragma"] = "no-cache"
        return response

    @sensitive_variables()
    def post(self, request):
        if self.retry_after:
            return Response(
                {"detail": "Demasiadas solicitudes. Espera antes de volver a intentar."},
                status=429, headers={"Retry-After": str(self.retry_after)},
            )
        serializer = ActivationSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        result = activate_account(**serializer.validated_data)
        if result.status == ActivationStatus.ACTIVATED:
            return Response({"detail": "Cuenta activada. Ya puedes iniciar sesión."})
        if result.status == ActivationStatus.PASSWORD_REJECTED:
            return Response({"new_password": list(result.password_errors)}, status=400)
        return Response(
            {"detail": "No se pudo activar la cuenta. Revisa el usuario y el código o solicita uno nuevo."},
            status=status.HTTP_400_BAD_REQUEST,
        )
