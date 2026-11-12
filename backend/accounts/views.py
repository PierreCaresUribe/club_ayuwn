from django.contrib.auth import authenticate
from django.utils import timezone
from rest_framework import request, serializers, status
from rest_framework.parsers import JSONParser
from rest_framework.permissions import AllowAny
from rest_framework.renderers import JSONRenderer
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import AuthSession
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

        user = authenticate(request, **serializer.validated_data)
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
            {"access": issue_access_token(session)},
            headers={"Cache-Control": "no-store"},
        )


class LogoutView(APIView):
    def post(self, request):
        AuthSession.objects.filter(
            pk=request.auth.pk,
            revoked_at__isnull=True,
        ).update(revoked_at=timezone.now())

        return Response(status=status.HTTP_204_NO_CONTENT)