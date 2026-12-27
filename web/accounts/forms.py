from django import forms
from django.contrib.auth import forms as auth_forms
from django.core import signing
from django.urls import reverse
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode
from django.utils.translation import gettext_lazy as _

from . import throttle
from .devices import known_device
from .emails import send
from .models import Attempt, User

SIGN_UP_SALT = "accounts.sign_up"


class SignInForm(auth_forms.AuthenticationForm):
    username = forms.EmailField(label=_("Email address"), max_length=254,
                                widget=forms.EmailInput(attrs={"autocomplete": "username", "autofocus": True}))
    error_messages = {
        "invalid_login": _("The email or password is not right. Check both and try again."),
        "inactive": _("The email or password is not right. Check both and try again."),
        "too_many": _("Too many tries. Wait 15 minutes and try again, or choose a new password."),
    }

    def clean(self):
        email = self.cleaned_data.get("username")
        if not email or not self.cleaned_data.get("password"):
            return self.cleaned_data
        device = known_device(self.request, email)
        allowed = throttle.attempt_on_device(device) if device else throttle.attempt(
            self.request, Attempt.Kind.SIGN_IN, email)
        if allowed is None:
            raise forms.ValidationError(self.error_messages["too_many"], code="too_many")
        cleaned = super().clean()  # raises when the password is wrong
        if device:
            throttle.clear_device(device)  # failures from elsewhere still count
        else:
            throttle.clear_sign_ins(email)
        return cleaned


class EmailForm(forms.Form):
    email = forms.EmailField(label=_("Email address"), max_length=254,
                             widget=forms.EmailInput(attrs={"autocomplete": "email", "autofocus": True}))

    def clean_email(self):
        return self.cleaned_data["email"].lower()


class SignUpForm(EmailForm):
    """Asks for the email only. The password is chosen from the link we send, by whoever owns the address."""

    def send(self, request) -> None:
        email = self.cleaned_data["email"]
        if throttle.attempt(request, Attempt.Kind.SIGN_UP, email) is None:
            return
        if User.objects.filter(email=email).exists():
            send("already_registered", email, {"link": request.build_absolute_uri(reverse("accounts:login"))})
        else:
            token = signing.dumps(email, salt=SIGN_UP_SALT)
            send("sign_up", email, {"link": request.build_absolute_uri(reverse("accounts:sign_up_confirm", args=[token]))})


class ResetForm(EmailForm, auth_forms.PasswordResetForm):
    """Writes to the address either way, so neither the page nor its speed tells who has an account."""

    def save(self, *, request, token_generator, **kwargs) -> None:
        email = self.cleaned_data["email"]
        if throttle.attempt(request, Attempt.Kind.RESET, email) is None:
            return
        user = next(iter(self.get_users(email)), None)
        if user is None:
            send("no_account", email, {"link": request.build_absolute_uri(reverse("accounts:sign_up"))})
            return
        path = reverse("accounts:password_reset_confirm",
                       args=[urlsafe_base64_encode(force_bytes(user.pk)), token_generator.make_token(user)])
        send("password_reset", user.email, {"link": request.build_absolute_uri(path)})
