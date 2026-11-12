from datetime import timedelta

import jwt
from django.conf import settings
from django.utils import timezone

ACCESS_TOKEN_LIFETIME = timedelta(minutes=5)
JWT_ALGORITHM = "HS256"
JWT_ISSUER = "club-ayuwn"
JWT_AUDIENCE = "club-ayuwn-api"


def issue_access_token(session):
    now = timezone.now()
    return jwt.encode(
        {
            "sub": str(session.user_id),
            "sid": str(session.pk),
            "iat": now,
            "exp": min(now + ACCESS_TOKEN_LIFETIME, session.expires_at),
            "iss": JWT_ISSUER,
            "aud": JWT_AUDIENCE,
        },
        settings.JWT_SIGNING_KEY,
        algorithm=JWT_ALGORITHM,
    )


def decode_access_token(token):
    return jwt.decode(
        token,
        settings.JWT_SIGNING_KEY,
        algorithms=[JWT_ALGORITHM],
        issuer=JWT_ISSUER,
        audience=JWT_AUDIENCE,
        options={"require": ["sub", "sid", "iat", "exp", "iss", "aud"]},
    )