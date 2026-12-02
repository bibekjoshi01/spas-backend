from django.db import connection
from rest_framework.response import Response
from rest_framework.throttling import UserRateThrottle


class TenantAccountThrottle(UserRateThrottle):
    def get_cache_key(self, request, view):
        key = super().get_cache_key(request, view)
        return f"{connection.schema_name}:{key}" if key is not None else None


class LoginThrottle(TenantAccountThrottle):
    scope = "account_login"
    rate = "20/minute"

    def throttle_response(self, request, exception):
        message = "You have exceeded the maximum attempts."
        response = Response(message, status=429)
        response["Retry-After"] = 60
        return response


class ForgetPasswordThrottle(TenantAccountThrottle):
    scope = "password_reset_request"
    rate = "5/hour"

    def throttle_response(self, request, exception):
        message = "You have exceeded the maximum attempts."
        response = Response(message, status=429)
        response["Retry-After"] = 60
        return response


class PasswordResetAttemptThrottle(TenantAccountThrottle):
    scope = "password_reset_attempt"
    rate = "10/minute"
