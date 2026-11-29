"""Alta pendiente y reemisión privada para entrega presencial del código."""
from collections.abc import Mapping

from django.db import IntegrityError, transaction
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
from .activation_invitation import build_activation_invitation
from .activation_service import IN_PERSON_ACTIVATION_MODE, issue_activation_code
from .models import AccountActivation, AccountRegistration, RoleChange, User, UserRole
from .registration_views import AccountRegistrationConflict, create_named_account
from .contact_fields import GuardianPhoneField, AccountRunField, phone_digest, profile_digest, is_duplicate_run
from .views import IsClubSuperAdmin


ACTIVATION_MODE = IN_PERSON_ACTIVATION_MODE


class StrictInputSerializer(serializers.Serializer):
    @sensitive_variables()
    def to_internal_value(self, data):
        if isinstance(data, Mapping):
            unexpected = set(data) - set(self.fields)
            if unexpected:
                raise serializers.ValidationError({key: "Campo no permitido." for key in sorted(unexpected)})
        return super().to_internal_value(data)


class PendingAccountRegistrationSerializer(StrictInputSerializer):
    request_id = serializers.UUIDField()
    first_name = serializers.CharField(max_length=150)
    last_name = serializers.CharField(max_length=150)
    contact_phone = GuardianPhoneField(required=False)
    contact_address = serializers.CharField(required=False, max_length=250, allow_blank=True)
    run = AccountRunField(required=False)
    role = serializers.ChoiceField(choices=[
        (UserRole.GUARDIAN, "Apoderado"), (UserRole.TEACHER, "Docente"),
    ])

    def validate(self, data):
        if not data.get('contact_phone'):
            raise serializers.ValidationError({'contact_phone':'Registra el celular de contacto.'})
        return data


class ActivationReissueSerializer(StrictInputSerializer):
    request_id = serializers.UUIDField()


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
        phone = data.get('contact_phone', '')
        address = data.get('contact_address', '')
        run = data.get('run')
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
            if (original != public_data or registration.payload.get("activation_mode") != ACTIVATION_MODE
                    or registration.payload.get('contact_phone_digest', phone_digest('')) != phone_digest(phone)
                    or registration.payload.get('details_digest', profile_digest(phone)) != profile_digest(phone, address, run)):
                raise AccountRegistrationConflict(
                    "Este envío ya creó una cuenta con otros datos. Revisa la lista antes de crear otra."
                )
            # El hash no permite recuperar el código. Un reintento devuelve solo
            # la cuenta existente; no debe generar otro código automáticamente.
            return self.account_response(registration.target, status.HTTP_200_OK)

        try:
            user = create_named_account({**public_data, 'contact_phone':phone,
                'contact_address':address, 'run':run,
                'contact_revision':1}, password=None, is_active=False)
        except IntegrityError as error:
            if is_duplicate_run(error):
                raise serializers.ValidationError({'run':'Ya existe una cuenta de este rol con ese RUN.'}) from None
            raise
        RoleChange.objects.create(actor=actor, target=user, previous_role="", new_role=user.role)
        AccountRegistration.objects.create(
            actor=actor, target=user, request_id=data["request_id"],
            payload={**public_data, "username": user.username, "activation_mode": ACTIVATION_MODE,
                     'contact_phone_digest':phone_digest(phone), 'details_digest':profile_digest(phone, address, run)},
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
                "invitation": build_activation_invitation(user.username, activation.code),
            },
        }, status=response_status)


class ActivationCodeReissueView(PendingAccountRegistrationView):
    """Reemisión explícita, ligada al actor, cuenta e identificador de envío.

    La UUID del envío identifica la emisión, no autoriza nada. El único secreto
    sigue siendo el código. Un reintento devuelve metadatos sin recuperar ese
    secreto; hace falta otro envío explícito para emitir un código diferente.
    """

    @sensitive_variables()
    @transaction.atomic
    def post(self, request, user_id):
        serializer = ActivationReissueSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        actor = User.objects.select_for_update().filter(
            pk=request.user.pk, is_active=True, role=UserRole.SUPER_ADMIN,
        ).first()
        if actor is None:
            raise PermissionDenied("No tienes permiso para emitir códigos de activación.")
        user = User.objects.select_for_update().filter(
            pk=user_id, role__in=(UserRole.GUARDIAN, UserRole.TEACHER, UserRole.STUDENT),
        ).first()
        if user is None or not AccountRegistration.objects.filter(
            target=user, payload__activation_mode=ACTIVATION_MODE,
        ).exists():
            raise PermissionDenied("Esta cuenta requiere otra gestión de acceso.")
        identifier = serializer.validated_data["request_id"]
        previous = AccountActivation.objects.filter(pk=identifier).first()
        if previous is not None:
            if previous.user_id != user.pk or previous.issued_by_id != actor.pk:
                raise AccountRegistrationConflict("Este envío pertenece a otra emisión. Revisa la cuenta.")
            return self.account_response(user, status.HTTP_200_OK)
        try:
            activation = issue_activation_code(
                actor_id=actor.pk, user_id=user.pk, activation_id=identifier,
            )
        except IntegrityError:
            # El servicio usa un savepoint: si otra emisión ocupó esta UUID,
            # su rollback también preserva el código anterior de esta cuenta.
            if AccountActivation.objects.filter(pk=identifier).exists():
                raise AccountRegistrationConflict("Este envío pertenece a otra emisión. Revisa la cuenta.")
            raise
        return self.account_response(user, status.HTTP_201_CREATED, activation=activation)
