"""Write security-relevant account events to the application log.

Entries never contain passwords, tokens, e-mail addresses or the text typed in
the sign-in form (people sometimes type a password there); accounts are named
by their numeric id.
"""
import logging

from django.contrib.auth.signals import user_logged_in, user_login_failed

log = logging.getLogger('django.security.accounts')


def _address(request):
    if request is None:
        return '-'
    import ipaddress
    from .ratelimit import client_address
    try:
        return str(ipaddress.ip_address(client_address(request)))
    except ValueError:
        return '-'


def sign_in_failed(sender, request=None, **kwargs):
    log.warning('event=sign_in_failed address=%s', _address(request))


def signed_in(sender, request=None, user=None, **kwargs):
    if user is not None and (user.is_staff or user.is_superuser):
        log.warning('event=administrator_sign_in user=%s address=%s', user.pk, _address(request))


def remember_privileges(sender, instance, raw=False, **kwargs):
    if raw:
        return
    before = sender.objects.filter(pk=instance.pk).values_list('is_staff', 'is_superuser').first() if instance.pk else None
    instance._privileges_before = before or (False, False)


def privileges_changed(sender, instance, raw=False, **kwargs):
    if raw:
        return
    before = getattr(instance, '_privileges_before', None)
    after = (instance.is_staff, instance.is_superuser)
    if before is not None and before != after:
        log.warning('event=privileges_changed user=%s staff=%s superuser=%s', instance.pk, *after)


def connect():
    from django.contrib.auth import get_user_model
    from django.db.models.signals import post_save, pre_save
    user_login_failed.connect(sign_in_failed, dispatch_uid='fgtida-sign-in-failed')
    user_logged_in.connect(signed_in, dispatch_uid='fgtida-administrator-sign-in')
    pre_save.connect(remember_privileges, sender=get_user_model(), dispatch_uid='fgtida-privileges-before')
    post_save.connect(privileges_changed, sender=get_user_model(), dispatch_uid='fgtida-privileges-changed')
