from datetime import timedelta

import jwt
from django.conf import settings
from django.utils import timezone

# Absolute lifetime from login; activity does not silently extend the session.
ACCESS_TOKEN_LIFETIME = timedelta(minutes=30)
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


def decode_logout_token(token):
    """Expired signed access tokens may only revoke their own session/device.

    This decoder must never authenticate a data API or register a device.
    Signature, algorithm, issuer, audience, issued-at and required claims still apply.
    """
    claims = jwt.decode(
        token, settings.JWT_SIGNING_KEY, algorithms=[JWT_ALGORITHM],
        issuer=JWT_ISSUER, audience=JWT_AUDIENCE,
        options={'verify_exp': False, 'require': ['sub', 'sid', 'iat', 'exp', 'iss', 'aud']},
    )
    if type(claims['iat']) is not int or type(claims['exp']) is not int or claims['exp'] <= claims['iat']:
        raise jwt.InvalidTokenError('Invalid revocation token timestamps')
    return claims
