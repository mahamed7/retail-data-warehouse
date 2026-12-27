from django.shortcuts import render

from shops.access import get_shop


def upload_list(request, shop_id):
    shop = get_shop(request.user, shop_id)
    return render(request, "uploads/list.html", {"shop": shop, "uploads": shop.uploads.all()})
