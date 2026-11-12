from uuid import UUID

import jwt
from django.utils import timezone
from rest_framework.authentication import BaseAuthentication, get_authorization_header
from rest_framework.exceptions import AuthenticationFailed

from .models import AuthSession
from .tokens import decode_access_token


class JWTSessionAuthentication(BaseAuthentication):
    def authenticate(self, request):
        header = get_authorization_header(request).split()
        if not header or header[0].lower() != b"bearer":
            return None

        if len(header) != 2:
            raise AuthenticationFailed("Token de acceso inválido.")

        try:
            claims = decode_access_token(header[1])
            session_id = UUID(str(claims["sid"]))
        except (jwt.InvalidTokenError, ValueError) as exc:
            raise AuthenticationFailed("Token de acceso inválido.") from exc

        session = (
            AuthSession.objects.select_related("user")
            .filter(
                pk=session_id,
                revoked_at__isnull=True,
                expires_at__gt=timezone.now(),
                user__is_active=True,
            )
            .first()
        )

        if session is None or str(session.user_id) != claims["sub"]:
            raise AuthenticationFailed("Sesión inválida o vencida.")

        return session.user, session

    def authenticate_header(self, request):
        return "Bearer"