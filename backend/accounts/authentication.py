from uuid import UUID

import jwt
from django.utils import timezone
from rest_framework.authentication import BaseAuthentication, get_authorization_header
from rest_framework.exceptions import AuthenticationFailed

from .models import AuthSession
from .tokens import decode_access_token, decode_logout_token


class JWTSessionAuthentication(BaseAuthentication):
    def decode_token(self, token):
        return decode_access_token(token)

    def sessions(self):
        return AuthSession.objects.filter(expires_at__gt=timezone.now())

    def authenticate(self, request):
        header = get_authorization_header(request).split()
        if not header or header[0].lower() != b"bearer":
            return None

        if len(header) != 2:
            raise AuthenticationFailed("Token de acceso inválido.")

        try:
            claims = self.decode_token(header[1])
            session_id = UUID(str(claims["sid"]))
        except (jwt.InvalidTokenError, ValueError) as exc:
            raise AuthenticationFailed("Token de acceso inválido.") from exc

        session = (
            self.sessions().select_related("user")
            .filter(
                pk=session_id,
                revoked_at__isnull=True,
                user__is_active=True,
            )
            .first()
        )

        if session is None or str(session.user_id) != claims["sub"]:
            raise AuthenticationFailed("Sesión inválida o vencida.")

        # Preserve verified attribution even when the pupil scope rejects the call
        # before DRF finishes assigning request.user.
        request._request._verified_security_actor_id = session.user_id
        from .student_scope import enforce_student_scope
        enforce_student_scope(request, session.user)
        return session.user, session

    def authenticate_header(self, request):
        return "Bearer"


class JWTLogoutAuthentication(JWTSessionAuthentication):
    """Used exclusively by LogoutView; never grants access to any club resource."""

    def decode_token(self, token):
        return decode_logout_token(token)

    def sessions(self):
        return AuthSession.objects.all()
