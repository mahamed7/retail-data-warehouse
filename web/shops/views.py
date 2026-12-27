from django.conf import settings
from django.contrib import messages
from django.shortcuts import redirect, render
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from . import people
from .access import get_shop, shops_for
from .dashboard import has_dashboard
from .forms import InvitationForm, RoleForm, ShopForm, ShopNameForm
from .models import Membership


def shop_list(request):
    return render(request, "shops/list.html", {
        "shops": shops_for(request.user).order_by("name"),
        "invitations": people.invitations_for(request.user).order_by("created_at"),
    })


def shop_create(request):
    form = ShopForm(request.POST or None)
    if form.is_valid():
        shop = form.save(commit=False)
        try:
            people.create_shop(request.user, shop)
        except people.TooManyShops:
            form.add_error(None, _("You already have %(count)s shops, and that is the most one person can have.")
                           % {"count": settings.MAX_SHOPS_PER_PERSON})
        else:
            return redirect("shops:detail", shop.id)
    return render(request, "shops/create.html", {"form": form})


def shop_detail(request, shop_id):
    shop = get_shop(request.user, shop_id)
    return render(request, "shops/detail.html", {
        "shop": shop,
        "has_dashboard": has_dashboard(shop),
        "is_owner": shop.memberships.filter(user=request.user, role=Membership.Role.OWNER).exists(),
    })


def shop_edit(request, shop_id):
    shop = get_shop(request.user, shop_id, owner_only=True)
    form = ShopNameForm(request.POST or None, instance=shop)
    if form.is_valid():
        form.save()
        messages.success(request, _("The new name is saved."))
        return redirect("shops:detail", shop.id)
    return render(request, "shops/edit.html", {"form": form, "shop": shop})


def people_list(request, shop_id):
    shop = get_shop(request.user, shop_id, owner_only=True)
    form = InvitationForm(request.POST or None)
    if form.is_valid():
        email = form.cleaned_data["email"]
        try:
            people.invite(request.user, shop.id, email, form.cleaned_data["role"])
        except people.AlreadyMember:
            form.add_error("email", _("This person is already in the shop."))
        else:
            messages.success(request, _("Invitation saved. Tell %(email)s to sign in with that address and accept it.")
                             % {"email": email})
            return redirect("shops:people", shop.id)
    return render(request, "shops/people.html", {
        "shop": shop,
        "form": form,
        "members": shop.memberships.select_related("user").order_by("role", "user__email"),
        "invitations": shop.invitations.order_by("email"),
        "roles": Membership.Role.choices,
    })


@require_POST
def person_role(request, shop_id, member_id):
    shop = get_shop(request.user, shop_id, owner_only=True)
    form = RoleForm(request.POST)
    if not form.is_valid():
        messages.error(request, _("Choose owner or staff."))
        return redirect("shops:people", shop.id)
    try:
        member = people.change_role(request.user, shop.id, member_id, form.cleaned_data["role"])
    except people.LastOwner:
        return _last_owner(request, shop)
    messages.success(request, _("The change is saved."))
    if member.user_id == request.user.id and member.role != Membership.Role.OWNER:
        return redirect("shops:detail", shop.id)
    return redirect("shops:people", shop.id)


@require_POST
def person_remove(request, shop_id, member_id):
    shop = get_shop(request.user, shop_id, owner_only=True)
    try:
        member = people.remove(request.user, shop.id, member_id)
    except people.LastOwner:
        return _last_owner(request, shop)
    messages.success(request, _("%(email)s can no longer see this shop.") % {"email": member.user.email})
    if member.user_id == request.user.id:
        return redirect("shops:list")
    return redirect("shops:people", shop.id)


def _last_owner(request, shop):
    messages.error(request, _("A shop needs at least one owner. Make someone else an owner first."))
    return redirect("shops:people", shop.id)


@require_POST
def invitation_cancel(request, shop_id, invitation_id):
    shop = get_shop(request.user, shop_id, owner_only=True)
    people.cancel_invitation(request.user, shop.id, invitation_id)
    messages.success(request, _("The invitation is cancelled."))
    return redirect("shops:people", shop.id)


@require_POST
def invitation_accept(request, invitation_id):
    return redirect("shops:detail", people.answer_invitation(request.user, invitation_id, accept=True).id)


@require_POST
def invitation_decline(request, invitation_id):
    people.answer_invitation(request.user, invitation_id, accept=False)
    return redirect("shops:list")
