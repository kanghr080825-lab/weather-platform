from django.contrib.auth.signals import user_logged_in, user_login_failed
from django.dispatch import receiver

from .models import AuditLog
from .utils import client_ip, get_profile


@receiver(user_logged_in)
def on_login(sender, request, user, **kwargs):
    get_profile(user)
    AuditLog.objects.create(user=user, action="login", ip=client_ip(request))


@receiver(user_login_failed)
def on_login_failed(sender, credentials, request=None, **kwargs):
    AuditLog.objects.create(action="login_failed", target=credentials.get("username", "")[:200], ip=client_ip(request))
