from contextlib import contextmanager

from django.contrib.admin.models import ADDITION, CHANGE, LogEntry
from django.conf import settings
from django.contrib.auth.tokens import default_token_generator
from django.contrib.contenttypes.models import ContentType
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.core.mail import get_connection, send_mail
from django.core.mail.backends.console import EmailBackend as ConsoleEmailBackend
from django.core.mail.backends.dummy import EmailBackend as DummyEmailBackend
from django.db import IntegrityError, transaction
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode
from django.utils.translation import gettext as _

from .models import ACCOUNT_EMAIL_CONSTRAINT, ACCOUNT_EMAIL_IN_USE


OFFICE_ACCOUNT_ROLES = ('admin', 'barangay', 'mayor')


@contextmanager
def save_account_changes(form):
    try:
        with transaction.atomic():
            yield
    except IntegrityError as error:
        constraint = getattr(getattr(error.__cause__, 'diag', None), 'constraint_name', None)
        if constraint != ACCOUNT_EMAIL_CONSTRAINT and str(error) != ACCOUNT_EMAIL_CONSTRAINT:
            raise
        form.add_error('email', ValidationError(ACCOUNT_EMAIL_IN_USE, code='unique'))


def is_account_administrator(actor):
    return (
        actor.is_authenticated and actor.is_active and actor.role == 'admin'
        and actor.has_perm('reports.change_user')
    )


def can_manage_user(actor, account):
    # Citizen profiles are managed by their owners, including for account administrators.
    return (
        actor.is_authenticated and actor.is_active and actor.role == 'admin'
        and account.role in OFFICE_ACCOUNT_ROLES
        and (actor.is_superuser or not (account.is_staff or account.is_superuser))
    )


def can_support_user(actor, account):
    if not actor.is_authenticated or not actor.is_active or actor.role != 'admin':
        return False
    if account.is_staff or account.is_superuser:
        return actor.is_superuser
    return account.role == 'citizen' or (
        is_account_administrator(actor) and can_manage_user(actor, account)
    )


def masked_email(email):
    local, separator, domain = email.partition('@')
    if not separator or not local or not domain:
        return _('No recovery email')
    # Do not expose an institutional domain or the full local part in the directory.
    return f'{local[0]}***@***'


def recovery_email_available():
    backend = get_connection()
    if isinstance(backend, DummyEmailBackend) or (not settings.DEBUG and isinstance(backend, ConsoleEmailBackend)):
        return False
    return getattr(backend, 'is_configured', True)


def send_recovery_email(account):
    """Send a one-use recovery link to the saved address; never return its token."""
    if not account.is_active or not account.email or not account.has_usable_password():
        return False
    if not recovery_email_available():
        raise OSError('Recovery email delivery is unavailable.')
    cooldown_key = f'account-recovery:{account.pk}'
    if not cache.add(cooldown_key, True, timeout=60):
        return False
    uid = urlsafe_base64_encode(force_bytes(account.pk))
    token = default_token_generator.make_token(account)
    reset_path = reverse('password_reset_confirm', kwargs={'uidb64': uid, 'token': token})
    context = {
        'reset_url': f'{settings.SITE_URL.rstrip("/")}{reset_path}',
        'username': account.username,
    }
    try:
        sent = send_mail(
            'Reset your One Dumangas password',
            render_to_string('registration/password_reset_email.txt', context),
            settings.DEFAULT_FROM_EMAIL, [account.email], fail_silently=False,
        )
        if not sent:
            raise OSError('The email backend did not accept the recovery message.')
    except Exception:
        cache.delete(cooldown_key)
        raise
    return True


def send_account_status_email(account, active):
    if account.email:
        send_mail(
            'One Dumangas account status updated',
            ('Your One Dumangas account has been reactivated.' if active else
             'Your One Dumangas account has been suspended. Contact the LGU support office '
             'if you believe this was a mistake or wish to request a review.'),
            settings.DEFAULT_FROM_EMAIL, [account.email], fail_silently=False,
        )


def log_user_change(actor, account, message, *, created=False):
    # Reuse the existing audit table; the custom interface needs no schema changes.
    LogEntry.objects.create(
        user=actor,
        content_type=ContentType.objects.get_for_model(account, for_concrete_model=False),
        object_id=str(account.pk),
        object_repr=str(account)[:200],
        action_flag=ADDITION if created else CHANGE,
        change_message=message,
    )
