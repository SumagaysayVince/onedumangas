"""Durable, per-recipient report alerts and retryable email delivery."""
from datetime import timedelta
import logging

from django.conf import settings
from django.core.mail import send_mail
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from django.utils.translation import override

from .models import Report, ReportNotification, User

logger = logging.getLogger(__name__)
BARANGAY_TYPES = ('new_report', 'pending_reminder')
ADMIN_TYPES = ('pending_escalation', 'unassigned_report')


def visible_report_notifications(user):
    notices = ReportNotification.objects.select_related('report', 'recipient')
    if not user.is_authenticated or not user.is_active:
        return notices.none()
    notices = notices.filter(recipient=user)
    if user.role == 'admin':
        return notices.filter(notification_type__in=ADMIN_TYPES)
    barangay = (user.barangay or '').strip()
    if user.role == 'barangay' and barangay:
        return notices.filter(notification_type__in=BARANGAY_TYPES, report__barangay__iexact=barangay)
    return notices.none()


def barangay_recipients(report):
    barangay = (report.barangay or '').strip()
    if not barangay:
        return User.objects.none()
    return User.objects.filter(is_active=True, role='barangay', barangay__iexact=barangay)


def queue_report_notifications(report, now=None):
    """Each report/recipient/stage is created once, including by concurrent workers."""
    if report.status != 'pending':
        return []
    now = now or timezone.now()
    age = now - report.created_at
    reminder_due = age >= timedelta(hours=settings.REPORT_PENDING_REMINDER_HOURS)
    escalation_due = age >= timedelta(hours=settings.REPORT_PENDING_ESCALATION_HOURS)
    officials = list(barangay_recipients(report))
    targets = [(user, 'pending_reminder' if reminder_due else 'new_report') for user in officials]
    if not officials or escalation_due:
        kind = 'pending_escalation' if escalation_due else 'unassigned_report'
        targets.extend((user, kind) for user in User.objects.filter(is_active=True, role='admin'))
    notification_ids = []
    for user, kind in targets:
        notice, _ = ReportNotification.objects.get_or_create(
            report=report, recipient=user, notification_type=kind,
        )
        notification_ids.append(notice.pk)
    return notification_ids


def _cancel_reason(notice, report, now):
    if report.status != 'pending':
        return 'report_processed'
    user = notice.recipient
    if not user.is_active or not visible_report_notifications(user).filter(pk=notice.pk).exists():
        return 'recipient_changed'
    if notice.notification_type == 'new_report' and (
        now - report.created_at >= timedelta(hours=settings.REPORT_PENDING_REMINDER_HOURS)
    ):
        return 'replaced_by_reminder'
    if notice.notification_type == 'unassigned_report' and (
        barangay_recipients(report).exists()
        or now - report.created_at >= timedelta(hours=settings.REPORT_PENDING_ESCALATION_HOURS)
    ):
        return 'routing_updated'
    return None


def deliver_report_notification(notification_id, now=None):
    """Lock before sending; failures remain queued and never undo a submitted report."""
    now = now or timezone.now()
    report_id = ReportNotification.objects.filter(pk=notification_id).values_list('report_id', flat=True).first()
    if report_id is None:
        return 'missing'
    with transaction.atomic():
        # Use the same lock order as a report status update, and check status immediately before delivery.
        report = Report.objects.select_for_update().filter(pk=report_id).first()
        notice = ReportNotification.objects.select_for_update(of=('self',)).select_related('recipient').filter(
            pk=notification_id,
        ).first()
        if report is None or notice is None:
            return 'missing'
        if notice.email_status != 'pending':
            return 'already_processed'
        if _cancel_reason(notice, report, now):
            notice.email_status = 'cancelled'
            notice.save(update_fields=['email_status'])
            return 'cancelled'
        if notice.email_last_attempt_at and now - notice.email_last_attempt_at < timedelta(
            minutes=settings.REPORT_NOTIFICATION_RETRY_MINUTES
        ):
            return 'cooldown'
        user = notice.recipient
        if not user.email or not user.receive_email_notifications:
            notice.email_status = 'skipped'
            notice.save(update_fields=['email_status'])
            return 'skipped'
        notice.email_attempts += 1
        notice.email_last_attempt_at = now
        notice.report = report
        link = settings.SITE_URL.rstrip('/') + notice.report_url
        with override(settings.LANGUAGE_CODE):
            subject = notice.title
            notification_label = notice.get_notification_type_display()
        body = (
            f'{notification_label}.\n\n'
            f'Report reference: #{report.pk}\n'
            f'Barangay: {report.barangay or "Not assigned"}\n'
            'The report is still pending barangay review.\n\n'
            f'Sign in to review it: {link}\n\n'
            'One Dumangas\n'
        )
        try:
            sent = send_mail(subject, body, settings.DEFAULT_FROM_EMAIL, [user.email], fail_silently=False)
            if not sent:
                raise RuntimeError('Email backend did not confirm delivery')
        except Exception:
            # Do not log SMTP exceptions, recipient addresses, or report content.
            logger.warning('Report notification email failed for notification %s; queued for retry.', notice.pk)
            result = 'failed'
        else:
            notice.email_status = 'sent'
            notice.email_sent_at = now
            result = 'sent'
        notice.save(update_fields=['email_attempts', 'email_last_attempt_at', 'email_status', 'email_sent_at'])
        return result


def deliver_report_notifications(notification_ids):
    for notification_id in notification_ids:
        try:
            deliver_report_notification(notification_id)
        except Exception:
            logger.error('Report notification %s remains queued after a delivery error.', notification_id)


def process_report_notifications(batch_size=500, now=None):
    now = now or timezone.now()
    queued = 0
    # Paginate by primary key instead of opening server cursors on pooled Supabase connections.
    last_pk = 0
    while True:
        reports = list(Report.objects.filter(status='pending', pk__gt=last_pk).order_by('pk')[:200])
        if not reports:
            break
        for report in reports:
            queued += len(queue_report_notifications(report, now=now))
        last_pk = reports[-1].pk
    cancelled = ReportNotification.objects.filter(email_status='pending').exclude(
        report__status='pending',
    ).update(email_status='cancelled')
    retry_before = now - timedelta(minutes=settings.REPORT_NOTIFICATION_RETRY_MINUTES)
    eligible = ReportNotification.objects.filter(email_status='pending').filter(
        Q(email_last_attempt_at__isnull=True) | Q(email_last_attempt_at__lte=retry_before)
    ).order_by('created_at', 'pk').values_list('pk', flat=True)[:batch_size]
    results = {'stages_checked': queued, 'cancelled': cancelled, 'sent': 0, 'failed': 0, 'skipped': 0}
    for notification_id in list(eligible):
        result = deliver_report_notification(notification_id, now=now)
        results[result] = results.get(result, 0) + 1
    return results
