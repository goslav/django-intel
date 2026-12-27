from allauth.account.adapter import DefaultAccountAdapter
from allauth.socialaccount.adapter import DefaultSocialAccountAdapter
from django.contrib.auth.decorators import login_not_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache

from .models import Invitation


def available(token):
    return Invitation.objects.filter(token=token, used_at=None, expires_at__gt=timezone.now())


@login_not_required
@never_cache
def accept(request, token):
    if request.user.is_authenticated:
        return redirect("home")
    if not available(token).exists():
        return render(request, "account/signup_closed.html", status=403)
    request.session["invitation"] = str(token)
    return redirect("account_signup")


def redeem(request):
    # A conditional write lets only one session redeem a shared link.
    token = request.session.pop("invitation", None)
    if not token or not available(token).update(used_at=timezone.now()):
        raise PermissionDenied


class InvitationAccountAdapter(DefaultAccountAdapter):
    def is_open_for_signup(self, request):
        token = request.session.get("invitation")
        return bool(token and available(token).exists())

    @transaction.atomic
    def save_user(self, request, user, form, commit=True):
        redeem(request)
        return super().save_user(request, user, form, commit=commit)


class InvitationSocialAdapter(DefaultSocialAccountAdapter):
    @transaction.atomic
    def save_user(self, request, sociallogin, form=None):
        # With a form, allauth delegates to the account adapter above.
        if not form:
            redeem(request)
        return super().save_user(request, sociallogin, form)
