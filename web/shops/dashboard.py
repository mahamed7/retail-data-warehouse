"""Serves a shop's private dashboard. The address only picks a name from FILES; it never becomes a path."""

import base64
import hashlib
import re

from django.conf import settings
from django.http import Http404, HttpResponse
from django.urls import reverse
from django.views.decorators.http import require_safe

from .access import get_shop

PAGE = "index.html"
FILES = {
    PAGE: "text/html; charset=utf-8",
    "app.js": "text/javascript; charset=utf-8",
    "styles.css": "text/css; charset=utf-8",
    **{f"data/{name}.json": "application/json" for name in (
        "meta", "summary", "monthly", "stores", "categories", "channels", "quality")},
}
CHART_JS = "https://cdnjs.cloudflare.com/ajax/libs/Chart.js/4.4.1/chart.umd.min.js"


def has_dashboard(shop) -> bool:
    return (shop.site / PAGE).is_file()


def inline_script_hashes() -> list[str]:
    """Allows the page's own small script (saved light or dark theme), as written in our code, and no other."""
    page = (settings.REPO / "dashboard" / PAGE).read_text(encoding="utf-8")  # \n endings, as browsers hash it
    return [f"'sha256-{base64.b64encode(hashlib.sha256(script.encode()).digest()).decode()}'"
            for script in re.findall(r"<script>(.*?)</script>", page, re.DOTALL)]


def content_security_policy(request, shop) -> str:
    here = request.build_absolute_uri(reverse("shops:dashboard", args=[shop.id]))
    return "; ".join([
        "default-src 'none'",
        f"script-src {here}app.js {CHART_JS} {' '.join(inline_script_hashes())}",
        f"style-src {here}styles.css https://fonts.googleapis.com/css2",
        "font-src https://fonts.gstatic.com",
        "img-src data:",
        f"connect-src {here}data/",  # so even a changed Chart.js could not call the rest of the app
        "base-uri 'none'",
        "form-action 'none'",
        "frame-ancestors 'none'",
    ])


@require_safe
def dashboard(request, shop_id, name=PAGE):
    shop = get_shop(request.user, shop_id)
    if name not in FILES or not has_dashboard(shop):
        raise Http404
    try:
        content = (shop.site / name).read_bytes()
    except FileNotFoundError:
        raise Http404 from None
    response = HttpResponse(content, content_type=FILES[name])
    response["Cache-Control"] = "private, no-store"
    response["X-Content-Type-Options"] = "nosniff"
    if name == PAGE:
        response["Content-Security-Policy"] = content_security_policy(request, shop)
    return response
