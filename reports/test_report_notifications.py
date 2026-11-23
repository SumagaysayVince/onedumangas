from datetime import timedelta
from io import StringIO
import json
from unittest.mock import patch

from django.core import mail
from django.core.management import call_command, CommandError
from django.db import transaction
from django.db import OperationalError
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .models import Report, ReportNotification, User
from .report_notifications import (
    deliver_report_notification, process_report_notifications, queue_report_notifications,
    visible_report_notifications,
)


@override_settings(
    EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend',
    SITE_URL='https://portal.example',
    REPORT_PENDING_REMINDER_HOURS=24,
    REPORT_PENDING_ESCALATION_HOURS=72,
    REPORT_NOTIFICATION_RETRY_MINUTES=60,
)
class ReportNotificationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.official = User.objects.create_user('bacay-official', role='barangay', barangay='Bacay', email='bacay@example.com')
        cls.opted_out = User.objects.create_user('bacay-other', role='barangay', barangay='Bacay', email='other@example.com', receive_email_notifications=False)
        cls.other = User.objects.create_user('balabag-official', role='barangay', barangay='Balabag', email='balabag@example.com')
        cls.inactive = User.objects.create_user('inactive-official', role='barangay', barangay='Bacay', email='inactive@example.com', is_active=False)
        cls.unassigned_official = User.objects.create_user('no-assignment', role='barangay', email='unassigned@example.com')
        cls.admin = User.objects.create_user('lgu-notices', role='admin', email='lgu@example.com')
        cls.citizen = User.objects.create_user('report-owner', email='private@example.com', first_name='PrivateCitizen', phone='09123456789')
        cls.mayor = User.objects.create_user('mayor-notices', role='mayor', email='mayor@example.com')

    def setUp(self):
        self.now = timezone.now()

    def report_data(self, **kwargs):
        data = {
            'title': 'Private report title', 'description': 'Private report content',
            'category': 'flooding', 'barangay': 'Bacay',
        }
        data.update(kwargs)
        return data

    def pending_report(self, age_hours=0, **kwargs):
        report = Report.objects.create(citizen=self.citizen, **self.report_data(**kwargs))
        Report.objects.filter(pk=report.pk).update(created_at=self.now - timedelta(hours=age_hours))
        report.refresh_from_db()
        return report

    def test_guest_and_citizen_submission_notify_only_assigned_active_officials(self):
        for route in ('guest_report', 'citizen_submit'):
            if route == 'citizen_submit':
                self.client.force_login(self.citizen)
            with self.captureOnCommitCallbacks(execute=True):
                response = self.client.post(reverse(route), self.report_data())
            self.assertEqual(response.status_code, 302)
            report = Report.objects.latest('pk')
            self.assertSetEqual(set(report.staff_notifications.values_list('recipient_id', flat=True)),
                                {self.official.pk, self.opted_out.pk})
        self.assertEqual(len(mail.outbox), 2)
        self.assertEqual(mail.outbox[0].to, [self.official.email])
        self.assertIn('https://portal.example/barangay/validate/', mail.outbox[0].body)
        for private_value in ('Private report title', 'Private report content', 'PrivateCitizen', 'private@example.com', '09123456789'):
            self.assertNotIn(private_value, mail.outbox[0].body)
            self.assertNotIn(private_value, mail.outbox[0].subject)

    def test_email_waits_for_submission_transaction_commit(self):
        with self.captureOnCommitCallbacks(execute=False) as callbacks:
            self.client.post(reverse('guest_report'), self.report_data())
        self.assertTrue(callbacks)
        self.assertEqual(len(mail.outbox), 0)
        self.assertEqual(ReportNotification.objects.count(), 2)
        for callback in callbacks:
            callback()
        self.assertEqual(len(mail.outbox), 1)

    def test_rolled_back_report_does_not_leave_alerts_or_send_email(self):
        with self.captureOnCommitCallbacks(execute=True):
            with self.assertRaises(RuntimeError):
                with transaction.atomic():
                    Report.objects.create(**self.report_data())
                    raise RuntimeError('Rollback the submission')
        self.assertFalse(Report.objects.exists())
        self.assertFalse(ReportNotification.objects.exists())
        self.assertEqual(len(mail.outbox), 0)

    def test_reminder_boundary_and_repeated_runs_do_not_repeat_alerts(self):
        report = self.pending_report(age_hours=23)
        process_report_notifications(now=self.now)
        self.assertFalse(report.staff_notifications.filter(notification_type='pending_reminder').exists())
        process_report_notifications(now=self.now + timedelta(hours=1))
        self.assertEqual(report.staff_notifications.filter(notification_type='pending_reminder').count(), 2)
        count = len(mail.outbox)
        process_report_notifications(now=self.now + timedelta(hours=2))
        self.assertEqual(len(mail.outbox), count)
        self.assertFalse(report.staff_notifications.filter(notification_type='pending_escalation').exists())

    def test_escalation_boundary_alerts_lgu_without_changing_report_status(self):
        report = self.pending_report(age_hours=71)
        score = report.priority_score
        process_report_notifications(now=self.now)
        self.assertFalse(report.staff_notifications.filter(notification_type='pending_escalation').exists())
        process_report_notifications(now=self.now + timedelta(hours=1))
        escalation = report.staff_notifications.get(notification_type='pending_escalation')
        self.assertEqual(escalation.recipient_id, self.admin.pk)
        self.assertEqual(mail.outbox[-1].to, [self.admin.email])
        self.assertIn('/admin-lgu/reports/', mail.outbox[-1].body)
        count = len(mail.outbox)
        process_report_notifications(now=self.now + timedelta(hours=2))
        self.assertEqual(len(mail.outbox), count)
        report.refresh_from_db()
        self.assertEqual(report.status, 'pending')
        self.assertEqual(report.priority_score, score)

    def test_failed_email_remains_queued_and_retries_after_cooldown(self):
        report = self.pending_report(age_hours=24)
        with patch('reports.report_notifications.send_mail', side_effect=OSError('SMTP failed')):
            with self.assertLogs('reports.report_notifications', level='WARNING'):
                result = process_report_notifications(now=self.now)
        notice = report.staff_notifications.get(recipient=self.official, notification_type='pending_reminder')
        self.assertEqual(result['failed'], 1)
        self.assertEqual(notice.email_status, 'pending')
        self.assertEqual(notice.email_attempts, 1)
        process_report_notifications(now=self.now + timedelta(minutes=59))
        self.assertEqual(len(mail.outbox), 0)
        process_report_notifications(now=self.now + timedelta(minutes=60))
        notice.refresh_from_db()
        self.assertEqual(notice.email_status, 'sent')
        self.assertEqual(notice.email_attempts, 2)
        self.assertEqual(len(mail.outbox), 1)

    def test_submission_survives_smtp_failure_and_keeps_in_app_notice(self):
        with patch('reports.report_notifications.send_mail', side_effect=OSError('Offline')):
            with self.assertLogs('reports.report_notifications', level='WARNING'):
                with self.captureOnCommitCallbacks(execute=True):
                    response = self.client.post(reverse('guest_report'), self.report_data())
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Report.objects.count(), 1)
        self.assertTrue(ReportNotification.objects.filter(recipient=self.official, email_status='pending').exists())

    def test_reading_alert_does_not_stop_pending_reminder(self):
        report = self.pending_report(age_hours=24)
        notice = report.staff_notifications.get(recipient=self.official)
        self.client.force_login(self.official)
        response = self.client.post(reverse('open_staff_notification', args=[notice.pk]))
        self.assertRedirects(response, notice.report_url)
        notice.refresh_from_db()
        self.assertTrue(notice.is_read)
        process_report_notifications(now=self.now)
        self.assertTrue(report.staff_notifications.filter(notification_type='pending_reminder').exists())
        report.refresh_from_db()
        self.assertEqual(report.status, 'pending')

    def test_no_reminders_after_any_status_leaves_pending(self):
        for status in ('forwarded', 'ongoing', 'resolved', 'rejected'):
            report = self.pending_report(age_hours=100)
            Report.objects.filter(pk=report.pk).update(status=status)
        process_report_notifications(now=self.now)
        self.assertEqual(len(mail.outbox), 0)
        self.assertFalse(ReportNotification.objects.filter(email_status='pending').exists())
        self.assertFalse(ReportNotification.objects.exclude(notification_type='new_report').exists())

    def test_status_is_checked_again_immediately_before_email(self):
        report = self.pending_report(age_hours=24)
        queue_report_notifications(report, now=self.now)
        notice = report.staff_notifications.get(recipient=self.official, notification_type='pending_reminder')
        Report.objects.filter(pk=report.pk).update(status='forwarded')
        self.assertEqual(deliver_report_notification(notice.pk, now=self.now), 'cancelled')
        self.assertEqual(len(mail.outbox), 0)

    def test_repeated_delivery_does_not_send_email_twice(self):
        report = self.pending_report()
        notice = report.staff_notifications.get(recipient=self.official)
        self.assertEqual(deliver_report_notification(notice.pk, now=self.now), 'sent')
        self.assertEqual(deliver_report_notification(notice.pk, now=self.now), 'already_processed')
        self.assertEqual(len(mail.outbox), 1)

    def test_missing_or_unstaffed_barangay_alerts_lgu_for_assignment(self):
        for barangay in ('', 'No assigned staff'):
            report = self.pending_report(barangay=barangay)
            notice = report.staff_notifications.get()
            self.assertEqual(notice.notification_type, 'unassigned_report')
            self.assertEqual(notice.recipient_id, self.admin.pk)

    def test_email_preference_and_missing_address_keep_in_app_alerts(self):
        User.objects.filter(pk=self.official.pk).update(email='')
        report = self.pending_report()
        process_report_notifications(now=self.now)
        self.assertEqual(len(mail.outbox), 0)
        self.assertEqual(report.staff_notifications.filter(email_status='skipped').count(), 2)
        self.assertEqual(visible_report_notifications(self.official).count(), 1)
        self.assertEqual(visible_report_notifications(self.opted_out).count(), 1)

    def test_notifications_are_private_per_account_and_barangay(self):
        report = self.pending_report()
        own = report.staff_notifications.get(recipient=self.official)
        other = report.staff_notifications.get(recipient=self.opted_out)
        self.client.force_login(self.official)
        self.assertContains(self.client.get(reverse('staff_notifications')), own.title)
        self.assertEqual(self.client.post(reverse('open_staff_notification', args=[other.pk])).status_code, 404)
        self.client.post(reverse('read_staff_notifications'))
        own.refresh_from_db()
        other.refresh_from_db()
        self.assertTrue(own.is_read)
        self.assertFalse(other.is_read)
        for user in (self.other, self.unassigned_official, self.admin):
            self.client.force_login(user)
            self.assertEqual(self.client.post(reverse('open_staff_notification', args=[own.pk])).status_code, 404)

    def test_citizens_and_mayor_cannot_access_staff_report_alerts(self):
        for user in (self.citizen, self.mayor):
            self.client.force_login(user)
            self.assertEqual(self.client.get(reverse('staff_notifications')).status_code, 403)
            self.assertEqual(self.client.post(reverse('read_staff_notifications')).status_code, 403)

    def test_read_actions_require_post_and_csrf(self):
        report = self.pending_report()
        notice = report.staff_notifications.get(recipient=self.official)
        self.client.force_login(self.official)
        self.assertEqual(self.client.get(reverse('open_staff_notification', args=[notice.pk])).status_code, 405)
        self.assertEqual(self.client.get(reverse('read_staff_notifications')).status_code, 405)
        secure_client = Client(enforce_csrf_checks=True)
        secure_client.force_login(self.official)
        self.assertEqual(secure_client.post(reverse('open_staff_notification', args=[notice.pk])).status_code, 403)

    def test_reassignment_does_not_email_or_expose_report_to_previous_official(self):
        report = self.pending_report()
        notice = report.staff_notifications.get(recipient=self.official)
        Report.objects.filter(pk=report.pk).update(barangay='Balabag')
        self.assertEqual(deliver_report_notification(notice.pk, now=self.now), 'cancelled')
        self.assertFalse(visible_report_notifications(self.official).exists())
        process_report_notifications(now=self.now)
        self.assertEqual(mail.outbox[0].to, [self.other.email])

    def test_dry_run_does_not_create_due_notices_or_send_email(self):
        self.pending_report(age_hours=100)
        before = ReportNotification.objects.count()
        output = StringIO()
        call_command('process_report_notifications', dry_run=True, stdout=output)
        counts = json.loads(output.getvalue())
        self.assertEqual(counts['at_escalation_age'], 1)
        self.assertEqual(ReportNotification.objects.count(), before)
        self.assertEqual(len(mail.outbox), 0)

    def test_command_watch_mode_runs_then_stops_cleanly_on_interrupt(self):
        output = StringIO()
        with patch('reports.management.commands.process_report_notifications.close_old_connections'):
            with patch('reports.management.commands.process_report_notifications.time.sleep', side_effect=KeyboardInterrupt):
                call_command('process_report_notifications', watch=True, stdout=output)
        self.assertIn('worker stopped', output.getvalue())
        with self.assertRaises(CommandError):
            call_command('process_report_notifications', batch_size=0)

    def test_watch_mode_survives_temporary_database_failure(self):
        output, errors = StringIO(), StringIO()
        with patch('reports.management.commands.process_report_notifications.close_old_connections'):
            with patch('reports.management.commands.process_report_notifications.process_report_notifications', side_effect=OperationalError):
                with patch('reports.management.commands.process_report_notifications.time.sleep', side_effect=KeyboardInterrupt):
                    call_command('process_report_notifications', watch=True, stdout=output, stderr=errors)
        self.assertIn('will be retried', errors.getvalue())

    @override_settings(REPORT_PENDING_REMINDER_HOURS=1, REPORT_PENDING_ESCALATION_HOURS=3)
    def test_thresholds_are_configurable_and_old_reports_get_current_stage_only(self):
        report = self.pending_report(age_hours=4)
        process_report_notifications(now=self.now)
        self.assertTrue(report.staff_notifications.filter(notification_type='pending_reminder').exists())
        self.assertTrue(report.staff_notifications.filter(notification_type='pending_escalation').exists())
        self.assertFalse(report.staff_notifications.filter(notification_type='new_report', email_status='sent').exists())
