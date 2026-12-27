from django.shortcuts import render

from .access import get_shop, shops_for


def shop_list(request):
    return render(request, "shops/list.html", {"shops": shops_for(request.user).order_by("name")})


def shop_detail(request, shop_id):
    return render(request, "shops/detail.html", {"shop": get_shop(request.user, shop_id)})
