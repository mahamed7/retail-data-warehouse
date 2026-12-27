from django.contrib.auth.decorators import login_not_required
from django.db import connection
from django.http import HttpResponse
from django.shortcuts import redirect, render


@login_not_required
def home(request):
    if request.user.is_authenticated:
        return redirect("shops:list")
    return render(request, "core/home.html")


@login_not_required
def healthz(request):
    """For the server and uptime checkers: the website runs and reaches its database."""
    with connection.cursor() as cursor:
        cursor.execute("select 1")
    return HttpResponse("ok", content_type="text/plain")
