"""The one rule for who may see a shop. Every view that takes a shop id must start here."""

from django.http import Http404

from .models import Membership, Shop


def shops_for(user):
    return Shop.objects.filter(memberships__user=user)


def get_shop(user, shop_id, *, owner_only: bool = False) -> Shop:
    """The shop, or 404 both when it does not exist and when it is not theirs, so ids cannot be probed.

    Staff and superuser flags give no access: only membership does.
    """
    wanted = {"user": user, "shop_id": shop_id}
    if owner_only:
        wanted["role"] = Membership.Role.OWNER
    membership = Membership.objects.select_related("shop").filter(**wanted).first()
    if membership is None:
        raise Http404
    return membership.shop
