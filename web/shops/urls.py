from django.urls import path

from . import views

app_name = "shops"
urlpatterns = [
    path("", views.shop_list, name="list"),
    path("<uuid:shop_id>/", views.shop_detail, name="detail"),
]
