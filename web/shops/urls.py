from django.urls import path

from . import views
from .dashboard import FILES, dashboard

app_name = "shops"
urlpatterns = [
    path("", views.shop_list, name="list"),
    path("new/", views.shop_create, name="create"),
    path("invitations/<int:invitation_id>/accept/", views.invitation_accept, name="invitation_accept"),
    path("invitations/<int:invitation_id>/decline/", views.invitation_decline, name="invitation_decline"),
    path("<uuid:shop_id>/", views.shop_detail, name="detail"),
    path("<uuid:shop_id>/edit/", views.shop_edit, name="edit"),
    path("<uuid:shop_id>/people/", views.people_list, name="people"),
    path("<uuid:shop_id>/people/<int:member_id>/role/", views.person_role, name="person_role"),
    path("<uuid:shop_id>/people/<int:member_id>/remove/", views.person_remove, name="person_remove"),
    path("<uuid:shop_id>/people/invitations/<int:invitation_id>/cancel/", views.invitation_cancel,
         name="invitation_cancel"),
    path("<uuid:shop_id>/dashboard/", dashboard, name="dashboard"),
    # One fixed address per file, so there is no file name to read from the address.
    *(path(f"<uuid:shop_id>/dashboard/{name}", dashboard, {"name": name}) for name in FILES),
]
