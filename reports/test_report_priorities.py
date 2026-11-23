from datetime import timedelta
from io import StringIO
import json
from unittest.mock import patch

from django.core import mail
from django.core.management import call_command, CommandError
from django.db import OperationalError, transaction
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .models import AdminAction, Report, ReportNotification, User
from .report_priorities import refresh_report_priorities


@override_settings(EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend')
class AutomaticReportPriorityTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_user(username='priority-admin', role='admin')
        cls.citizen = User.objects.create_user(username='priority-citizen', role='citizen')
        cls.official = User.objects.create_user(username='priority-official', role='barangay', barangay='Bacay')
        cls.mayor = User.objects.create_user(username='priority-mayor', role='mayor')

    def setUp(self):
        self.now = timezone.now()

    def report(self, **changes):
        fields = {
            'title': 'Road inspection needed', 'description': 'Test infrastructure concern.',
            'category': 'infrastructure', 'barangay': 'Bacay', 'status': 'forwarded',
            'citizen': self.citizen,
        }
        fields.update(changes)
        return Report.objects.create(**fields)

    def age(self, report, delta):
        Report.objects.filter(pk=report.pk).update(created_at=self.now - delta)
        report.refresh_from_db()

    def test_time_factor_refreshes_at_elapsed_three_day_boundaries_and_caps_at_five(self):
        report = self.report()
        for age, factor in [
            (timedelta(days=-1), 0), (timedelta(0), 0),
            (timedelta(days=3, microseconds=-1), 0), (timedelta(days=3), 1),
            (timedelta(days=6), 2), (timedelta(days=9), 3),
            (timedelta(days=12), 4), (timedelta(days=15), 5),
            (timedelta(days=300), 5),
        ]:
            with self.subTest(age=age):
                self.age(report, age)
                refresh_report_priorities(now=self.now)
                report.refresh_from_db()
                self.assertEqual(report.priority_score, 8 + factor)
                self.assertEqual(report.time_factor(now=self.now), factor)
                self.assertEqual(report.priority_level, 'high' if factor >= 3 else 'medium')

    def test_all_active_statuses_and_legacy_categories_follow_the_existing_formula(self):
        for index, (category, weight) in enumerate(Report.CATEGORY_WEIGHTS.items()):
            for status in ('pending', 'forwarded', 'ongoing'):
                with self.subTest(category=category, status=status):
                    report = self.report(category=category, barangay=f'isolated-{index}-{status}', status=status, location_impact=3)
                    self.age(report, timedelta(days=12))
                    refresh_report_priorities(now=self.now)
                    report.refresh_from_db()
                    self.assertEqual(report.priority_score, (2 * weight) + 4 + 6)
                    score = report.priority_score
                    report.compute_priority()
                    self.assertEqual(score, report.priority_score)

    def test_related_submission_updates_existing_reports_after_commit(self):
        report = self.report()
        with self.captureOnCommitCallbacks(execute=True):
            sibling = self.report(barangay='bacay')
        report.refresh_from_db()
        sibling.refresh_from_db()
        self.assertEqual(report.priority_score, 9)
        self.assertEqual(sibling.priority_score, 9)

    def test_reclassification_and_reassignment_refresh_both_old_and_new_groups(self):
        original = self.report()
        destination = self.report(category='environmental', barangay='Balabag')
        with self.captureOnCommitCallbacks(execute=True):
            moved = self.report()
        original.refresh_from_db()
        self.assertEqual(original.priority_score, 9)

        moved.category = 'environmental'
        moved.barangay = 'Balabag'
        with self.captureOnCommitCallbacks(execute=True):
            moved.save(update_fields=['category', 'barangay'])
        original.refresh_from_db()
        destination.refresh_from_db()
        moved.refresh_from_db()
        self.assertEqual(original.priority_score, 8)
        self.assertEqual(destination.priority_score, 9)
        self.assertEqual(moved.priority_score, 9)

    def test_rejection_and_restoration_update_peer_frequency(self):
        report = self.report()
        with self.captureOnCommitCallbacks(execute=True):
            sibling = self.report()
        sibling.status = 'rejected'
        with self.captureOnCommitCallbacks(execute=True):
            sibling.save(update_fields=['status'])
        report.refresh_from_db()
        self.assertEqual(report.priority_score, 8)
        sibling.status = 'forwarded'
        with self.captureOnCommitCallbacks(execute=True):
            sibling.save(update_fields=['status'])
        report.refresh_from_db()
        self.assertEqual(report.priority_score, 9)

    def test_queryset_deletion_refreshes_surviving_peers(self):
        report = self.report()
        with self.captureOnCommitCallbacks(execute=True):
            sibling = self.report()
        with self.captureOnCommitCallbacks(execute=True):
            Report.objects.filter(pk=sibling.pk).delete()
        report.refresh_from_db()
        self.assertEqual(report.priority_score, 8)

    def test_rolled_back_submission_does_not_change_peer_priorities(self):
        report = self.report()
        with self.captureOnCommitCallbacks(execute=True) as callbacks:
            with self.assertRaises(RuntimeError):
                with transaction.atomic():
                    self.report()
                    raise RuntimeError('Roll back the test submission.')
        self.assertEqual(callbacks, [])
        report.refresh_from_db()
        self.assertEqual(report.priority_score, 8)

    def test_frequency_caps_at_five_and_counts_resolved_but_not_rejected_peers(self):
        report = self.report()
        for _ in range(7):
            self.report(status='resolved')
        self.report(status='rejected')
        refresh_report_priorities(now=self.now)
        report.refresh_from_db()
        self.assertEqual(report.similar_report_count(), 7)
        self.assertEqual(report.priority_score, 13)

    def test_missing_barangay_has_no_frequency_bonus(self):
        for barangay in ('', None):
            with self.subTest(barangay=barangay):
                report = self.report(barangay=barangay)
                self.report(barangay=barangay)
                refresh_report_priorities(now=self.now)
                report.refresh_from_db()
                self.assertEqual(report.priority_score, 8)

    def test_background_refresh_preserves_closed_report_priorities(self):
        for status in ('resolved', 'rejected'):
            with self.subTest(status=status):
                report = self.report(status=status)
                self.age(report, timedelta(days=100))
                original = report.priority_score, report.priority_level, report.updated_at
                refresh_report_priorities(now=self.now)
                report.refresh_from_db()
                self.assertEqual((report.priority_score, report.priority_level, report.updated_at), original)

    def test_refresh_only_changes_priorities_and_is_idempotent(self):
        report = self.report(admin_note='Keep this note.')
        self.age(report, timedelta(days=12))
        before = report.created_at, report.updated_at, report.status, report.admin_note
        notice_count = ReportNotification.objects.count()
        with self.assertNumQueries(1):
            self.assertEqual(refresh_report_priorities(now=self.now), 1)
        report.refresh_from_db()
        self.assertEqual((report.created_at, report.updated_at, report.status, report.admin_note), before)
        self.assertFalse(AdminAction.objects.exists())
        self.assertEqual(ReportNotification.objects.count(), notice_count)
        self.assertEqual(len(mail.outbox), 0)
        self.assertEqual(refresh_report_priorities(now=self.now), 0)

    def test_group_refresh_does_not_touch_unrelated_stale_reports(self):
        report = self.report()
        unrelated = self.report(barangay='Balabag')
        self.age(unrelated, timedelta(days=12))
        with self.captureOnCommitCallbacks(execute=True):
            self.report()
        report.refresh_from_db()
        unrelated.refresh_from_db()
        self.assertEqual(report.priority_score, 9)
        self.assertEqual(unrelated.priority_score, 8)

    def test_partial_save_refreshes_priority_using_persisted_group_values(self):
        report = self.report()
        self.age(report, timedelta(days=12))
        report.title = 'New title'
        report.category = 'flooding'  # Deliberately omitted from update_fields.
        with self.captureOnCommitCallbacks(execute=True):
            report.save(update_fields=['title'])
        report.refresh_from_db()
        self.assertEqual(report.category, 'infrastructure')
        self.assertEqual(report.priority_score, 12)
        self.assertEqual(report.priority_level, 'high')

    def test_priority_pages_refresh_before_filtering_and_ordering(self):
        older = self.report(status='pending')
        newer = self.report(status='pending', category='flooding', barangay='Balabag')
        self.age(older, timedelta(days=12))
        for user, route in [
            (self.admin, 'admin_dashboard'), (self.admin, 'admin_all_reports'),
            (self.admin, 'analytics_json'), (self.official, 'brgy_validate_list'),
            (self.citizen, 'citizen_my_reports'), (self.mayor, 'mayor_dashboard'),
        ]:
            with self.subTest(route=route):
                Report.objects.filter(pk=older.pk).update(priority_score=8, priority_level='medium')
                self.client.force_login(user)
                response = self.client.get(reverse(route))
                self.assertEqual(response.status_code, 200)
                older.refresh_from_db()
                self.assertEqual(older.priority_level, 'high')
                if route == 'admin_all_reports':
                    self.assertEqual(list(response.context['reports']), [older, newer])
        self.client.force_login(self.admin)
        Report.objects.filter(pk=older.pk).update(priority_score=8, priority_level='medium')
        response = self.client.get(reverse('admin_all_reports'), {'priority': 'high'})
        self.assertEqual(list(response.context['reports']), [older])

    def test_unauthorized_requests_do_not_refresh_priorities(self):
        report = self.report()
        self.age(report, timedelta(days=12))
        self.client.get(reverse('admin_dashboard'))
        self.client.force_login(self.citizen)
        self.client.get(reverse('admin_dashboard'))
        report.refresh_from_db()
        self.assertEqual(report.priority_score, 8)

    def test_command_dry_run_is_read_only_and_one_shot_refresh_sends_no_mail(self):
        report = self.report()
        self.age(report, timedelta(days=12))
        output = StringIO()
        call_command('refresh_report_priorities', dry_run=True, stdout=output)
        self.assertEqual(json.loads(output.getvalue()), {'priorities_due': 1})
        report.refresh_from_db()
        self.assertEqual(report.priority_score, 8)
        output = StringIO()
        with patch('reports.management.commands.refresh_report_priorities.close_old_connections'):
            call_command('refresh_report_priorities', stdout=output)
        self.assertEqual(json.loads(output.getvalue()), {'priorities_updated': 1})
        report.refresh_from_db()
        self.assertEqual(report.priority_score, 12)
        self.assertEqual(len(mail.outbox), 0)

    def test_command_watch_recovers_after_database_failure(self):
        output, errors = StringIO(), StringIO()
        with patch('reports.management.commands.refresh_report_priorities.close_old_connections'):
            with patch('reports.management.commands.refresh_report_priorities.refresh_report_priorities', side_effect=[OperationalError, 0]):
                with patch('reports.management.commands.refresh_report_priorities.time.sleep', side_effect=[None, KeyboardInterrupt]):
                    call_command('refresh_report_priorities', watch=True, stdout=output, stderr=errors)
        self.assertIn('next run', errors.getvalue())
        self.assertIn('"priorities_updated": 0', output.getvalue())
        self.assertIn('worker stopped', output.getvalue())
        with self.assertRaises(CommandError):
            call_command('refresh_report_priorities', interval=0)

    def test_notification_worker_also_refreshes_priorities(self):
        report = self.report()
        self.age(report, timedelta(days=12))
        output = StringIO()
        with patch('reports.management.commands.process_report_notifications.close_old_connections'):
            call_command('process_report_notifications', stdout=output)
        self.assertEqual(json.loads(output.getvalue())['priorities_updated'], 1)
        report.refresh_from_db()
        self.assertEqual(report.priority_level, 'high')
