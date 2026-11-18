from django.conf import settings
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, transaction
from django.utils import translation
from django.utils.decorators import method_decorator
from django.utils.text import slugify
from django.views.decorators.debug import sensitive_post_parameters, sensitive_variables
from rest_framework import serializers, status
from rest_framework.exceptions import APIException, PermissionDenied
from rest_framework.parsers import JSONParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.renderers import JSONRenderer
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import AccountRegistration, RoleChange, User, UserRole
from .views import IsClubSuperAdmin


class AccountRegistrationConflict(APIException):
    status_code = status.HTTP_409_CONFLICT


def username_base(first_name, last_name):
    def part(name):
        word = name.split()[0]
        return slugify(word) or slugify(word, allow_unicode=True)

    return (part(first_name) + "." + part(last_name)).strip(".")[:150] or "cuenta"


@sensitive_variables()
def create_named_account(data, password, *, is_active=True):
    base = username_base(data["first_name"], data["last_name"])
    sequence = 1
    while True:
        suffix = "" if sequence == 1 else str(sequence)
        username = base[:150 - len(suffix)] + suffix
        if not User.objects.filter(username__iexact=username).exists():
            try:
                with transaction.atomic():
                    return User.objects.create_user(
                        **data, username=username, password=password,
                        is_staff=False, is_superuser=False, is_active=is_active,
                    )
            except IntegrityError:
                # Otra alta pudo ocupar el mismo nombre entre la consulta y el INSERT.
                if not User.objects.filter(username__iexact=username).exists():
                    raise
        sequence += 1


class AccountRegistrationSerializer(serializers.Serializer):
    request_id = serializers.UUIDField()
    first_name = serializers.CharField(max_length=150)
    last_name = serializers.CharField(max_length=150)
    role = serializers.ChoiceField(choices=[
        (UserRole.GUARDIAN, "Apoderado"), (UserRole.TEACHER, "Docente"),
    ])
    password = serializers.CharField(write_only=True, trim_whitespace=False, max_length=settings.PASSWORD_MAX_LENGTH)
    password_confirm = serializers.CharField(write_only=True, trim_whitespace=False, max_length=settings.PASSWORD_MAX_LENGTH)

    @sensitive_variables()
    def validate(self, attrs):
        if attrs["password"] != attrs["password_confirm"]:
            raise serializers.ValidationError({"password_confirm": "Las contraseñas no coinciden."})
        candidate = User(**{
            key: attrs[key] for key in ("first_name", "last_name", "role")
        }, username=username_base(attrs["first_name"], attrs["last_name"]))
        try:
            validate_password(attrs["password"], user=candidate)
        except DjangoValidationError as exc:
            raise serializers.ValidationError({"password": exc.messages}) from exc
        return attrs


@method_decorator(sensitive_post_parameters("password", "password_confirm"), name="dispatch")
class AccountRegistrationView(APIView):
    permission_classes = [IsAuthenticated, IsClubSuperAdmin]
    parser_classes = [JSONParser]
    renderer_classes = [JSONRenderer]

    @sensitive_variables()
    @transaction.atomic
    def post(self, request):
        with translation.override("es"):
            serializer = AccountRegistrationSerializer(data=request.data)
            serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        public_data = {
            key: data[key] for key in ("first_name", "last_name", "role")
        }
        actor = User.objects.select_for_update().get(pk=request.user.pk)
        if not actor.is_active or actor.role != UserRole.SUPER_ADMIN:
            raise PermissionDenied("No tienes permiso para crear cuentas.")
        existing = AccountRegistration.objects.select_related("target").filter(
            actor=actor, request_id=data["request_id"]
        ).first()
        if existing is not None:
            original_data = {key: existing.payload.get(key) for key in public_data}
            if original_data != public_data or not existing.target.check_password(data["password"]):
                raise AccountRegistrationConflict(
                    "Este envío ya creó una cuenta con otros datos. Revisa la lista antes de crear otra."
                )
            return self.account_response(existing.target, status.HTTP_200_OK)

        user = create_named_account(public_data, data["password"])
        RoleChange.objects.create(
            actor=actor, target=user, previous_role="", new_role=user.role,
        )
        AccountRegistration.objects.create(
            actor=actor, target=user, request_id=data["request_id"],
            payload={**public_data, "username": user.username},
        )
        return self.account_response(user, status.HTTP_201_CREATED)

    @staticmethod
    def account_response(user, response_status):
        return Response(
            {"id": user.pk, "username": user.username, "role": user.role},
            status=response_status, headers={"Cache-Control": "no-store"},
        )
