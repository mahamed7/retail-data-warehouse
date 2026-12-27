import pytest
from accounts.models import User
from shops.models import Membership, Shop


@pytest.fixture(autouse=True)
def private_folders(settings, tmp_path):
    """No test may touch real shop data."""
    settings.SHOPS_DIR = tmp_path / "shops"
    settings.MEDIA_ROOT = tmp_path / "uploads"
    settings.STATUS_DIR = tmp_path / "status"


@pytest.fixture
def make_shop(db):
    def make(name="Hodan Mini Market", email="owner@example.com", role=Membership.Role.OWNER):
        user = User.objects.filter(email=email).first() or User.objects.create_user(email, "a-long-test-phrase")
        shop = Shop.objects.create(name=name)
        Membership.objects.create(user=user, shop=shop, role=role)
        return shop, user
    return make
