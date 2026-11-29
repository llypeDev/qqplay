"""Root URL configuration."""
import re

from django.conf import settings
from django.contrib import admin
from django.http import HttpResponse
from django.shortcuts import redirect
from django.templatetags.static import static
from django.urls import include, path, re_path
from django.utils.text import format_lazy
from django.utils.translation import gettext_lazy as _
from django.views.decorators.cache import cache_control
from apps.core.embedding import FrameJavaScriptCatalog

from apps.media.serving import serve_media, serve_signed_media

admin.site.site_header = format_lazy(_("{portal} administration"), portal=settings.PORTAL_NAME)
admin.site.site_title = settings.PORTAL_NAME
admin.site.index_title = _("Operations")


@cache_control(max_age=86400, public=True)
def favicon(request):
    """Browsers ask for /favicon.ico regardless of the <link> tags."""
    return redirect(static("brand/favicon.ico"), permanent=True)


@cache_control(max_age=3600, public=True)
def robots(request):
    lines = [
        "User-agent: *",
        "Disallow: /admin/",
        "Disallow: /api/",
        "Disallow: /manage/",
        "Disallow: /studio/",
        "Disallow: /account/",
        "Disallow: /accounts/",
        "Disallow: /embed/",
        "Allow: /",
    ]
    return HttpResponse("\n".join(lines) + "\n", content_type="text/plain; charset=utf-8")


urlpatterns = [
    path("admin/", admin.site.urls),
    path("accounts/", include("allauth.urls")),
    path("api/v1/", include("apps.users.urls")),
    path("api/v1/", include("apps.media.urls")),
    path("api/v1/", include("apps.uploader.urls")),
    path("favicon.ico", favicon),
    path("robots.txt", robots),
    # Language switcher (set_language) and the catalog the scripts translate with.
    path("i18n/", include("django.conf.urls.i18n")),
    path("jsi18n/", FrameJavaScriptCatalog.as_view(packages=["apps.core"]), name="javascript-catalog"),
    path("", include("apps.integrations.urls")),
    path("", include("apps.live.urls")),
    path("", include("apps.core.urls")),
]

# Uploaded media. In production every /media/ request reaches the application:
# deploy/Caddyfile proxies the whole site to it, and the application only tells
# Caddy which file to send (X-Accel-Redirect). So this is the gate, for every
# file, Range requests included. A private item's files answer 404 here, and
# are served only at /media/s/<token>/... (apps/media/signing.py). The routes
# are kept in this order: the signed one must match first.
_media = re.escape(settings.MEDIA_URL.lstrip("/"))
urlpatterns += [
    re_path(
        rf"^{_media}s/(?P<token>[^/]+)/(?P<path>.*)$",
        serve_signed_media,
        name="media-signed-file",
    ),
    re_path(
        rf"^{_media}(?P<path>.*)$",
        serve_media,
        name="media-file",
    ),
]
