from django import forms
from django.utils.translation import gettext_lazy as _

from .models import Invitation, Membership, Shop

CURRENCIES = [
    ("USD", _("US dollars (USD)")),
    ("SLSH", _("Somaliland shillings (SLSH)")),
    ("ETB", _("Ethiopian birr (ETB)")),
    ("DJF", _("Djibouti francs (DJF)")),
]


class ShopNameForm(forms.ModelForm):
    class Meta:
        model = Shop
        fields = ["name"]

    def clean_name(self):
        name = self.cleaned_data["name"]
        if name.startswith("-"):  # the name is given to pipeline/run_shop.py, which would read it as an option
            raise forms.ValidationError(_("The name cannot start with a dash."))
        return name


class ShopForm(ShopNameForm):
    currency = forms.ChoiceField(label=_("Currency"), choices=CURRENCIES,
                                 help_text=_("The money your sales book is written in."))

    class Meta(ShopNameForm.Meta):
        fields = ["name", "currency"]


class RoleForm(forms.Form):
    role = forms.ChoiceField(choices=Membership.Role.choices)


class InvitationForm(forms.ModelForm):
    class Meta:
        model = Invitation
        fields = ["email", "role"]
        help_texts = {"role": _("Staff can add sales files and see the dashboard. "
                                "Owners can also change the shop and its people.")}

    def clean_email(self):
        return self.cleaned_data["email"].lower()
