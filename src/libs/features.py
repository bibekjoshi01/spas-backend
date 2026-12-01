"""Safe, deployment-wide feature availability shared by the API and UI."""

from django.conf import settings


def assignment_ai_enabled() -> bool:
    return bool(
        settings.ASSIGNMENT_AI_ENABLED
        and settings.AI_GATEWAY_API_KEY
        and settings.ASSIGNMENT_AI_MODEL
    )
