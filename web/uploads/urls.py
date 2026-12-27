from django.urls import path

from . import views

app_name = "uploads"
urlpatterns = [
    path("", views.upload_list, name="list"),
    path("new/", views.upload_create, name="create"),
    path("<uuid:upload_id>/", views.upload_detail, name="detail"),
    path("<uuid:upload_id>/rows/", views.upload_rejected, name="rejected"),
    path("<uuid:upload_id>/continue/", views.upload_continue, name="continue"),
]
