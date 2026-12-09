from datetime import timedelta
from math import ceil

from django.contrib.auth import authenticate
from django.db import transaction
from django.utils import timezone
from django.utils.crypto import salted_hmac

from .models import LoginAttempt


MAX_FAILURES = 5
FAILURE_WINDOW = timedelta(minutes=5)
COOLDOWN = timedelta(seconds=30)


def authenticate_with_cooldown(request, *, username, password):
    key = salted_hmac('reports.login_attempt', username, algorithm='sha256').hexdigest()
    now = timezone.now()
    LoginAttempt.objects.filter(expires_at__lte=now).delete()

    with transaction.atomic():
        initial = LoginAttempt(key=key, expires_at=now + FAILURE_WINDOW)
        # On SQLite this takes the write lock before reading, without relying on SELECT FOR UPDATE.
        LoginAttempt.objects.bulk_create([initial], ignore_conflicts=True)
        attempt, _ = LoginAttempt.objects.select_for_update().get_or_create(
            pk=key, defaults={'expires_at': initial.expires_at},
        )
        now = timezone.now()
        if attempt.expires_at <= now:
            attempt.failures = 0
            attempt.expires_at = now + FAILURE_WINDOW
        if attempt.failures >= MAX_FAILURES:
            return None, ceil((attempt.expires_at - now).total_seconds())

        user = authenticate(request, username=username, password=password)
        if user is not None:
            attempt.delete()
            return user, 0

        attempt.failures += 1
        retry_after = 0
        if attempt.failures == MAX_FAILURES:
            attempt.expires_at = timezone.now() + COOLDOWN
            retry_after = ceil(COOLDOWN.total_seconds())
        attempt.save(update_fields=('failures', 'expires_at'))
        return None, retry_after
