import ipaddress

from django.conf import settings
from django.http import HttpResponse
from django.urls import Resolver404, resolve
from django.utils.cache import patch_cache_control
from django.utils.translation import gettext as _

# What our own pages need: app.css, the icon and forms to ourselves. There are no scripts.
CONTENT_SECURITY_POLICY = "; ".join([
    "default-src 'none'", "style-src 'self'", "img-src 'self'", "form-action 'self'", "frame-ancestors 'none'",
    "base-uri 'none'",
])
# Refuses a large file by itself, with a page that explains it, before it reads anything.
CHECKS_ITS_OWN_SIZE = "uploads:create"


def visitor_address(get_response):
    """The visitor's address as our own proxy tells it. Used only with DUKAAN_TRUST_X_REAL_IP=1: anyone can write the
    header, so the proxy must always overwrite it and be the only way in."""
    def middleware(request):
        try:
            request.META["REMOTE_ADDR"] = str(ipaddress.ip_address(request.META.get("HTTP_X_REAL_IP", "")))
        except ValueError:
            pass
        return get_response(request)
    return middleware


def limit_body(get_response):
    """Refuse a large request by its stated size, before anything stores it on disk.

    Without a Content-Length, Django reads nothing at all.
    """
    def middleware(request):
        length = request.META.get("CONTENT_LENGTH") or "0"
        if not (length.isascii() and length.isdigit() and len(length) < 16):
            return HttpResponse(status=400)
        if int(length) > settings.MAX_FORM_BYTES and view_name(request) != CHECKS_ITS_OWN_SIZE:
            return HttpResponse(_("That is too much to send to this page. Go back and try again."), status=413,
                                content_type="text/plain; charset=utf-8")
        return get_response(request)
    return middleware


def view_name(request) -> str:
    try:
        return resolve(request.path_info).view_name
    except Resolver404:
        return ""


def private_pages(get_response):
    """Nothing a signed-in person sees stays in the browser, because shops share computers."""
    def middleware(request):
        response = get_response(request)
        user = getattr(request, "user", None)
        if user is not None and user.is_authenticated and "no-store" not in response.get("Cache-Control", ""):
            patch_cache_control(response, private=True, no_store=True)
        if not (settings.DEBUG and response.status_code in (404, 500)):  # Django's own error pages, with inline styles
            response.headers.setdefault("Content-Security-Policy", CONTENT_SECURITY_POLICY)
        return response
    return middleware
