from django.contrib.auth import authenticate
from django.db import transaction
from django.db.models import Exists, OuterRef, Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers, status
from rest_framework.pagination import PageNumberPagination
from rest_framework.parsers import JSONParser
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import AllowAny, BasePermission, IsAuthenticated
from rest_framework.renderers import JSONRenderer
from rest_framework.response import Response
from rest_framework.views import APIView

from club.models import GuardianshipKind

from .models import AccountAccessChange, AccountActivation, AuthSession, RoleChange, User, UserRole
from .tokens import ACCESS_TOKEN_LIFETIME, issue_access_token
from .activation_service import IN_PERSON_ACTIVATION_MODE
from .authentication import JWTLogoutAuthentication


class LoginSerializer(serializers.Serializer):
    username = serializers.CharField(max_length=150)
    password = serializers.CharField(max_length=4096, trim_whitespace=False)


class LoginView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]
    parser_classes = [JSONParser]
    renderer_classes = [JSONRenderer]

    @transaction.atomic
    def post(self, request):
        serializer = LoginSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        # Serialize credential verification/session creation with password recovery.
        list(User.objects.select_for_update().filter(username=serializer.validated_data['username']))
        user = authenticate(request._request, **serializer.validated_data)
        if user is not None and user.role == UserRole.STUDENT:
            from .student_scope import student_is_enrolled
            if not student_is_enrolled(user.pk):
                user = None
        if user is None:
            return Response(
                {"detail": "Usuario o contraseña incorrectos."},
                status=status.HTTP_401_UNAUTHORIZED,
                headers={"WWW-Authenticate": "Bearer"},
            )

        session = AuthSession.objects.create(
            user=user,
            expires_at=timezone.now() + ACCESS_TOKEN_LIFETIME,
        )

        return Response(
            {"access": issue_access_token(session), "role": user.role},
            headers={"Cache-Control": "no-store"},
        )


class LogoutView(APIView):
    authentication_classes = [JWTLogoutAuthentication]

    @transaction.atomic
    def post(self, request):
        # Serialize with device confirmation and password recovery. An expired
        # signed token can revoke only this session, never read data or register.
        User.objects.select_for_update().get(pk=request.user.pk)
        AuthSession.objects.filter(
            pk=request.auth.pk,
            revoked_at__isnull=True,
        ).update(revoked_at=timezone.now())

        return Response(status=status.HTTP_204_NO_CONTENT)


class IsClubSuperAdmin(BasePermission):
    def has_permission(self, request, view):
        return request.user.role == UserRole.SUPER_ADMIN




class AccountListQuerySerializer(serializers.Serializer):
    role = serializers.ChoiceField(choices=UserRole.choices, required=False)
    search = serializers.CharField(required=False, default="", allow_blank=True, max_length=150)
    page = serializers.IntegerField(required=False, min_value=1)


class AccountListPagination(PageNumberPagination):
    page_size = 20


class UserListView(APIView):
    permission_classes = [IsAuthenticated, IsClubSuperAdmin]
    renderer_classes = [JSONRenderer]

    def get(self, request):
        query = AccountListQuerySerializer(data=request.query_params)
        query.is_valid(raise_exception=True)
        filters = query.validated_data
        users = User.objects.select_related("account_registration").annotate(
            activation_completed=Exists(AccountActivation.objects.filter(
                user_id=OuterRef("pk"), consumed_at__isnull=False,
            )),
        ).order_by("first_name", "last_name", "pk")
        if "role" in filters:
            users = users.filter(role=filters["role"])
        for term in filters["search"].split():
            users = users.filter(
                Q(first_name__icontains=term)
                | Q(last_name__icontains=term)
                | Q(username__icontains=term)
            )

        paginator = AccountListPagination()
        paginated = "page" in filters
        page = paginator.paginate_queryset(users, request, view=self) if paginated else users
        data = [
            {
                "id": user.pk,
                "username": user.username,
                "name": user.get_full_name() or user.username,
                "role": user.role,
                "is_active": user.is_active,
                "requires_activation": (
                    user.role in (UserRole.TEACHER, UserRole.GUARDIAN, UserRole.STUDENT)
                    and not user.has_usable_password()
                ),
                "can_manage_access": (
                    user.pk != request.user.pk
                    and user.role in (UserRole.TEACHER, UserRole.GUARDIAN, UserRole.STUDENT)
                    and user.has_usable_password()
                ),
                "can_issue_activation": (
                    user.role in (UserRole.TEACHER, UserRole.GUARDIAN, UserRole.STUDENT)
                    and not user.is_active and not user.is_staff and not user.is_superuser
                    and not user.has_usable_password() and not user.activation_completed
                    and getattr(user, "account_registration", None) is not None
                    and user.account_registration.payload.get("activation_mode") == IN_PERSON_ACTIVATION_MODE
                ),
                "can_issue_recovery": user.is_active and user.role in UserRole.values and user.has_usable_password(),
            }
            for user in page
        ]
        response = paginator.get_paginated_response(data) if paginated else Response(data)
        response["Cache-Control"] = "no-store"
        return response

class RoleAssignmentSerializer(serializers.Serializer):
    role = serializers.ChoiceField(choices=UserRole.choices)


class RoleAssignmentView(APIView):
    permission_classes = [IsAuthenticated, IsClubSuperAdmin]
    parser_classes = [JSONParser]
    renderer_classes = [JSONRenderer]

    @transaction.atomic
    def patch(self, request, user_id):
        serializer = RoleAssignmentSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        new_role = serializer.validated_data["role"]

        if user_id == request.user.pk or new_role in (UserRole.SUPER_ADMIN, UserRole.STUDENT):
            raise PermissionDenied("No tienes permiso para cambiar este rol.")

        target = get_object_or_404(User.objects.select_for_update(), pk=user_id)
        if target.role == UserRole.SUPER_ADMIN:
            raise PermissionDenied("No tienes permiso para cambiar este rol.")

        if target.role and target.role != new_role:
            raise ValidationError(
                {"role": "Cada cuenta conserva su función. Utiliza una cuenta separada para el otro rol."}
            )
        if target.role != new_role:
            previous_role = target.role
            target.role = new_role
            target.save(update_fields=["role"])
            RoleChange.objects.create(
                actor=request.user,
                target=target,
                previous_role=previous_role,
                new_role=new_role,
            )

        return Response(status=status.HTTP_204_NO_CONTENT)


class AccountAccessSerializer(serializers.Serializer):
    is_active = serializers.BooleanField()


class AccountAccessView(APIView):
    permission_classes = [IsAuthenticated, IsClubSuperAdmin]
    parser_classes = [JSONParser]
    renderer_classes = [JSONRenderer]

    @transaction.atomic
    def patch(self, request, user_id):
        serializer = AccountAccessSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        enabled = serializer.validated_data["is_active"]
        if user_id == request.user.pk:
            raise PermissionDenied("No puedes modificar tu propio acceso.")

        target = get_object_or_404(User.objects.select_for_update(), pk=user_id)
        if target.role not in (UserRole.TEACHER, UserRole.GUARDIAN, UserRole.STUDENT):
            raise PermissionDenied("Esta cuenta requiere otra gestión administrativa.")
        if enabled and not target.has_usable_password():
            raise ValidationError({
                "is_active": "La persona debe activar su cuenta con el código y elegir su contraseña.",
            })
        if (
            target.is_active
            and not enabled
            and target.guardianships.filter(
                Q(ends_at__isnull=True) | Q(ends_at__gt=timezone.now()),
                kind=GuardianshipKind.PRIMARY,
                revoked_at__isnull=True,
            ).exists()
        ):
            raise ValidationError(
                {"is_active": "Reemplaza primero las tutelas principales de esta cuenta."}
            )

        if target.is_active != enabled:
            previous = target.is_active
            target.is_active = enabled
            target.save(update_fields=["is_active"])
            AccountAccessChange.objects.create(
                actor=request.user,
                target=target,
                previous_active=previous,
                new_active=enabled,
            )
        if not enabled:
            from .recovery_service import revoke_open
            revoke_open(target, actor=request.user)
            now = timezone.now()
            AuthSession.objects.filter(user=target, revoked_at__isnull=True).update(
                revoked_at=now,
            )
            AccountActivation.objects.filter(
                user=target, consumed_at__isnull=True, revoked_at__isnull=True,
            ).update(
                revoked_at=now,
            )
        return Response(status=status.HTTP_204_NO_CONTENT)
