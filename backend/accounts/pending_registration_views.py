"""Alta pendiente de primera activación; transición del formulario aún en curso."""
from collections.abc import Mapping

from django.db import transaction
from django.utils.decorators import method_decorator
from django.views.decorators.debug import sensitive_post_parameters, sensitive_variables
from rest_framework import serializers, status
from rest_framework.exceptions import PermissionDenied
from rest_framework.parsers import JSONParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.renderers import JSONRenderer
from rest_framework.response import Response
from rest_framework.views import APIView

from config.time_display import format_club_datetime
from .activation_service import issue_activation_code
from .models import AccountRegistration, RoleChange, User, UserRole
from .registration_views import AccountRegistrationConflict, create_named_account
from .views import IsClubSuperAdmin


ACTIVATION_MODE = "in_person_code_v1"


class PendingAccountRegistrationSerializer(serializers.Serializer):
    request_id = serializers.UUIDField()
    first_name = serializers.CharField(max_length=150)
    last_name = serializers.CharField(max_length=150)
    role = serializers.ChoiceField(choices=[
        (UserRole.GUARDIAN, "Apoderado"), (UserRole.TEACHER, "Docente"),
    ])

    @sensitive_variables()
    def to_internal_value(self, data):
        if isinstance(data, Mapping):
            unexpected = set(data) - set(self.fields)
            if unexpected:
                raise serializers.ValidationError({key: "Campo no permitido." for key in sorted(unexpected)})
        return super().to_internal_value(data)


@method_decorator(sensitive_post_parameters(), name="dispatch")
class PendingAccountRegistrationView(APIView):
    permission_classes = [IsAuthenticated, IsClubSuperAdmin]
    parser_classes = [JSONParser]
    renderer_classes = [JSONRenderer]

    def finalize_response(self, request, response, *args, **kwargs):
        response = super().finalize_response(request, response, *args, **kwargs)
        response["Cache-Control"] = "no-store"
        response["Pragma"] = "no-cache"
        return response

    @sensitive_variables()
    @transaction.atomic
    def post(self, request):
        serializer = PendingAccountRegistrationSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        public_data = {key: data[key] for key in ("first_name", "last_name", "role")}
        actor = User.objects.select_for_update().filter(
            pk=request.user.pk, is_active=True, role=UserRole.SUPER_ADMIN,
        ).first()
        if actor is None:
            raise PermissionDenied("No tienes permiso para crear cuentas.")
        registration = AccountRegistration.objects.select_related("target").filter(
            actor=actor, request_id=data["request_id"],
        ).first()
        if registration is not None:
            original = {key: registration.payload.get(key) for key in public_data}
            if original != public_data or registration.payload.get("activation_mode") != ACTIVATION_MODE:
                raise AccountRegistrationConflict(
                    "Este envío ya creó una cuenta con otros datos. Revisa la lista antes de crear otra."
                )
            # El hash no permite recuperar el código. Un reintento devuelve solo
            # la cuenta existente; no debe generar otro código automáticamente.
            return self.account_response(registration.target, status.HTTP_200_OK)

        user = create_named_account(public_data, password=None, is_active=False)
        RoleChange.objects.create(actor=actor, target=user, previous_role="", new_role=user.role)
        AccountRegistration.objects.create(
            actor=actor, target=user, request_id=data["request_id"],
            payload={**public_data, "username": user.username, "activation_mode": ACTIVATION_MODE},
        )
        activation = issue_activation_code(actor_id=actor.pk, user_id=user.pk)
        return self.account_response(user, status.HTTP_201_CREATED, activation=activation)

    @staticmethod
    @sensitive_variables()
    def account_response(user, response_status, *, activation=None):
        if not user.has_usable_password():
            state = "pending_activation"
        else:
            state = "active" if user.is_active else "inactive"
        return Response({
            "id": user.pk, "username": user.username, "role": user.role,
            "is_active": user.is_active, "account_state": state,
            "activation": None if activation is None else {
                "id": str(activation.id), "code": activation.code,
                "expires_at": activation.expires_at.isoformat(),
                "expires_at_display": format_club_datetime(activation.expires_at),
            },
        }, status=response_status)
