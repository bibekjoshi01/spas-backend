from datetime import UTC, datetime, timedelta

import jwt
from django.conf import settings
from rest_framework.authentication import BaseAuthentication, SessionAuthentication
from rest_framework.exceptions import AuthenticationFailed

from .models import PlatformUser

PLATFORM_JWT_COOKIE = "platform_access_token"


class PlatformJWTAuthentication(BaseAuthentication):
    def authenticate(self, request):
        auth = request.headers.get("Authorization")
        token = None

        if auth:
            try:
                prefix, bearer_token = auth.split(" ")
                if prefix.lower() == "bearer":
                    token = bearer_token
            except Exception:
                token = None

        cookie_auth = not token
        if cookie_auth:
            token = request.COOKIES.get(PLATFORM_JWT_COOKIE)

        if not token:
            return None

        try:
            payload = decode_token(token)
            if payload.get("token_type") != "platform_access":
                raise AuthenticationFailed("Invalid token")
            user = PlatformUser.objects.get(id=payload["user_id"])
        except Exception as err:
            raise AuthenticationFailed("Invalid token") from err

        if not user.is_active or not user.is_platform_admin:
            raise AuthenticationFailed("Invalid token")

        if cookie_auth:
            SessionAuthentication().enforce_csrf(request)

        return (user, None)


def generate_token(user_id):
    expires_at = datetime.now(UTC) + timedelta(minutes=60)
    payload = {
        "user_id": user_id,
        "token_type": "platform_access",
        "iat": datetime.now(UTC),
        "exp": expires_at,
    }
    return jwt.encode(payload, settings.SECRET_KEY, algorithm="HS256")


def decode_token(token):
    return jwt.decode(token, settings.SECRET_KEY, algorithms=["HS256"])


def login_user(username, password):
    try:
        user = PlatformUser.objects.get(username=username)
    except PlatformUser.DoesNotExist:
        return None, "Invalid credentials"

    if not user.check_password(password):
        return None, "Invalid credentials"

    if not user.is_active:
        return None, "User inactive"

    if not user.is_platform_admin:
        return None, "You do not have platform admin access"

    token = generate_token(user.id)

    return {
        "token": token,
        "user_id": user.id,
        "username": user.username,
    }, None
