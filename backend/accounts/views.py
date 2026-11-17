from django.contrib.auth import authenticate
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers, status
from rest_framework.parsers import JSONParser
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import AllowAny, BasePermission, IsAuthenticated
from rest_framework.renderers import JSONRenderer
from rest_framework.response import Response
from rest_framework.views import APIView

from club.models import GuardianshipKind

from .models import AuthSession, RoleChange, User, UserRole
from .tokens import ACCESS_TOKEN_LIFETIME, issue_access_token


class LoginSerializer(serializers.Serializer):
    username = serializers.CharField(max_length=150)
    password = serializers.CharField(max_length=4096, trim_whitespace=False)


class LoginView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]
    parser_classes = [JSONParser]
    renderer_classes = [JSONRenderer]

    def post(self, request):
        serializer = LoginSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        user = authenticate(request._request, **serializer.validated_data)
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
    def post(self, request):
        AuthSession.objects.filter(
            pk=request.auth.pk,
            revoked_at__isnull=True,
        ).update(revoked_at=timezone.now())

        return Response(status=status.HTTP_204_NO_CONTENT)


class IsClubSuperAdmin(BasePermission):
    def has_permission(self, request, view):
        return request.user.role == UserRole.SUPER_ADMIN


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

        if user_id == request.user.pk or new_role == UserRole.SUPER_ADMIN:
            raise PermissionDenied("No tienes permiso para cambiar este rol.")

        target = get_object_or_404(User.objects.select_for_update(), pk=user_id)
        if target.role == UserRole.SUPER_ADMIN:
            raise PermissionDenied("No tienes permiso para cambiar este rol.")

        if (
            target.role == UserRole.GUARDIAN
            and new_role != UserRole.GUARDIAN
            and target.guardianships.filter(
                Q(ends_at__isnull=True) | Q(ends_at__gt=timezone.now()),
                kind=GuardianshipKind.PRIMARY,
                revoked_at__isnull=True,
            ).exists()
        ):
            raise ValidationError(
                {"role": "Reemplaza primero las tutelas principales de esta cuenta."}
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
