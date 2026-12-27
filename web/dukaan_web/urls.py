from django.urls import include, path

urlpatterns = [
    path("", include("core.urls")),
    path("account/", include("accounts.urls")),
    path("shops/", include("shops.urls")),
    path("shops/<uuid:shop_id>/uploads/", include("uploads.urls")),
    path("i18n/", include("core.i18n_urls")),
]
