from django.contrib.auth import views as auth_views
from django.urls import path

from . import views
from .forms import SignInForm

# Django marks its own sign-in and reset views as open to visitors who are not signed in.
app_name = "accounts"
urlpatterns = [
    path("signup/", views.sign_up, name="sign_up"),
    path("signup/sent/", views.sign_up_sent, name="sign_up_sent"),
    path("signup/<str:token>/", views.sign_up_confirm, name="sign_up_confirm"),
    path("login/", auth_views.LoginView.as_view(template_name="accounts/login.html", authentication_form=SignInForm),
         name="login"),
    path("logout/", auth_views.LogoutView.as_view(), name="logout"),
    path("password/", views.PasswordChangeView.as_view(), name="password_change"),
    path("password/reset/", views.PasswordResetView.as_view(), name="password_reset"),
    path("password/reset/sent/", auth_views.PasswordResetDoneView.as_view(
        template_name="accounts/password_reset_sent.html"), name="password_reset_sent"),
    path("password/reset/<uidb64>/<token>/", views.PasswordResetConfirmView.as_view(), name="password_reset_confirm"),
]
