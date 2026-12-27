from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth import views as auth_views
from django.contrib.auth.decorators import login_not_required
from django.contrib.auth.forms import SetPasswordForm
from django.contrib.messages.views import SuccessMessageMixin
from django.core import signing
from django.db import IntegrityError, transaction
from django.shortcuts import redirect, render
from django.urls import reverse_lazy
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters

from . import throttle
from .devices import remember
from .forms import SIGN_UP_SALT, ResetForm, SignInForm, SignUpForm
from .models import User


@login_not_required
def sign_up(request):
    form = SignUpForm(request.POST or None)
    if form.is_valid():
        form.send(request)
        return redirect("accounts:sign_up_sent")
    return render(request, "accounts/sign_up.html", {"form": form})


@login_not_required
def sign_up_sent(request):
    return render(request, "accounts/sign_up_sent.html")


@login_not_required
@never_cache
@sensitive_post_parameters()
def sign_up_confirm(request, token):
    try:
        email = signing.loads(token, salt=SIGN_UP_SALT, max_age=settings.PASSWORD_RESET_TIMEOUT)
    except signing.BadSignature:
        return render(request, "accounts/link_expired.html", {"again": "accounts:sign_up"}, status=404)
    if User.objects.filter(email=email).exists():
        return _already_registered(request)
    form = SetPasswordForm(User(email=email), request.POST or None)
    if form.is_valid():
        try:
            with transaction.atomic():
                user = form.save()
        except IntegrityError:  # the link was used twice at the same moment
            return _already_registered(request)
        login(request, user)
        messages.success(request, _("Your account is ready."))
        response = redirect("shops:list")
        remember(request, response, user)
        return response
    return render(request, "accounts/sign_up_confirm.html", {"form": form, "email": email})


def _already_registered(request):
    messages.info(request, _("This account is already made. Sign in to continue."))
    return redirect("accounts:login")


class SignInView(auth_views.LoginView):
    template_name = "accounts/login.html"
    authentication_form = SignInForm

    def form_valid(self, form):
        response = super().form_valid(form)
        remember(self.request, response, form.get_user())
        return response


class PasswordResetView(auth_views.PasswordResetView):
    form_class = ResetForm
    template_name = "accounts/password_reset.html"
    success_url = reverse_lazy("accounts:password_reset_sent")


class PasswordResetConfirmView(SuccessMessageMixin, auth_views.PasswordResetConfirmView):
    template_name = "accounts/password_reset_confirm.html"
    success_url = reverse_lazy("accounts:login")
    success_message = gettext_lazy("Your new password is saved. Sign in with it now.")

    def form_valid(self, form):
        throttle.clear_sign_ins(self.user.email)
        return super().form_valid(form)


class PasswordChangeView(SuccessMessageMixin, auth_views.PasswordChangeView):
    template_name = "accounts/password_change.html"
    success_url = reverse_lazy("shops:list")
    success_message = gettext_lazy("Your new password is saved. Other devices have been signed out.")

    def form_valid(self, form):
        response = super().form_valid(form)
        remember(self.request, response, form.user)  # the cookie from before ended with the old password
        return response
