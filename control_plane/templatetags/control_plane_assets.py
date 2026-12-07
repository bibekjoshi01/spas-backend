"""Version shipped control-panel assets so an upgrade cannot reuse stale JS."""

from functools import lru_cache
from hashlib import sha256
from pathlib import Path

from django import template
from django.conf import settings
from django.templatetags.static import static

register = template.Library()


@register.simple_tag
@lru_cache(maxsize=8)
def control_plane_asset(name):
    source = Path(settings.BASE_DIR) / "static" / name
    version = sha256(source.read_bytes()).hexdigest()[:12]
    return f"{static(name)}?v={version}"
