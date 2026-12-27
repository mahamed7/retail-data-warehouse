"""Who belongs to a shop. Every change locks the shop first, so two at once cannot leave it without an owner."""

from contextlib import contextmanager

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404

from .access import get_shop
from .models import Invitation, Membership, Shop


class LastOwner(Exception):
    pass


class AlreadyMember(Exception):
    pass


class TooManyShops(Exception):
    pass


def create_shop(user, shop: Shop) -> None:
    """Save a new shop with its owner, unless they have settings.MAX_SHOPS_PER_PERSON already.

    Each shop becomes a database. Shops they made count even after they left, or handing them over would make
    room for more without end. Shops someone else made them owner of count too, but nobody is refused that
    role: it makes no new database, and a refusal would tell the other owner about their shops.
    """
    with transaction.atomic():
        # Two requests at once must not both take the last place. no_key: other work that only refers to them goes on.
        get_user_model().objects.select_for_update(no_key=True).get(pk=user.pk)
        theirs = Q(created_by=user) | Q(pk__in=Membership.objects.filter(
            user=user, role=Membership.Role.OWNER).values("shop"))
        if Shop.objects.filter(theirs).count() >= settings.MAX_SHOPS_PER_PERSON:
            raise TooManyShops
        shop.created_by = user
        shop.save()
        Membership.objects.create(user=user, shop=shop, role=Membership.Role.OWNER)


def _lock(shop_id) -> None:
    # A row lock in PostgreSQL. SQLite has none, but its IMMEDIATE transactions already run one at a time.
    Shop.objects.select_for_update().get(pk=shop_id)


@contextmanager
def _owner_change(user, shop_id):
    shop = get_shop(user, shop_id, owner_only=True)
    with transaction.atomic():
        _lock(shop.pk)
        yield get_shop(user, shop_id, owner_only=True)  # again: they may have been removed while we waited


def _stop_being_owner(shop, member) -> None:
    if member.role != Membership.Role.OWNER:
        return
    if shop.memberships.filter(role=Membership.Role.OWNER).count() < 2:
        raise LastOwner
    # Otherwise a removed owner could come back through an invitation to another of their addresses.
    shop.invitations.filter(invited_by=member.user).delete()


def change_role(user, shop_id, member_id, role) -> Membership:
    with _owner_change(user, shop_id) as shop:
        member = get_object_or_404(shop.memberships.select_related("user"), pk=member_id)
        if role != Membership.Role.OWNER:
            _stop_being_owner(shop, member)
        member.role = role
        member.save(update_fields=["role"])
    return member


def remove(user, shop_id, member_id) -> Membership:
    with _owner_change(user, shop_id) as shop:
        member = get_object_or_404(shop.memberships.select_related("user"), pk=member_id)
        _stop_being_owner(shop, member)
        member.delete()
    return member


def invite(user, shop_id, email, role) -> None:
    """Behaves the same whether or not the email has an account, so it cannot be used to find out."""
    with _owner_change(user, shop_id) as shop:
        if shop.memberships.filter(user__email=email).exists():
            raise AlreadyMember
        shop.invitations.update_or_create(email=email, defaults={"role": role, "invited_by": user})


def cancel_invitation(user, shop_id, invitation_id) -> None:
    with _owner_change(user, shop_id) as shop:
        get_object_or_404(shop.invitations, pk=invitation_id).delete()


def invitations_for(user):
    """Safe to match on email: an account can only be made from a link sent to that address."""
    return Invitation.objects.filter(email=user.email).select_related("shop", "invited_by")


def answer_invitation(user, invitation_id, accept: bool) -> Shop:
    invitation = get_object_or_404(invitations_for(user), pk=invitation_id)
    with transaction.atomic():
        _lock(invitation.shop_id)
        invitation = get_object_or_404(invitations_for(user), pk=invitation_id)  # may have just been cancelled
        if accept:
            Membership.objects.get_or_create(user=user, shop=invitation.shop, defaults={"role": invitation.role})
        invitation.delete()
    return invitation.shop
