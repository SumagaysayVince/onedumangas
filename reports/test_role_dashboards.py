from datetime import timedelta

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from .models import BarangayResolution, Report, ReportNotification, User


class DashboardTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.citizen = User.objects.create_user(username='resident', role='citizen')
        cls.official = User.objects.create_user(username='official', role='barangay', barangay='Bacay')
        cls.admin = User.objects.create_user(username='lgu', role='admin')
        cls.mayor = User.objects.create_user(username='mayor', role='mayor')

    def report(self, title, status='pending', **kwargs):
        return Report.objects.create(
            title=title, description='Concern', category='infrastructure', status=status,
            barangay=kwargs.pop('barangay', 'Bacay'), **kwargs,
        )

    def test_featured_report_is_most_recent_update_and_filters_are_personal(self):
        self.client.force_login(self.citizen)
        self.assertContains(self.client.get(reverse('citizen_dashboard')), 'No reports yet.')
        recent = self.report('New update', 'forwarded', citizen=self.citizen, photo='reports/photos/example.jpg')
        earlier = self.report('Earlier update', citizen=self.citizen)
        Report.objects.filter(pk=earlier.pk).update(updated_at=timezone.now()-timedelta(days=1))
        self.report('Private update', 'forwarded')
        response = self.client.get(reverse('citizen_dashboard'))
        self.assertEqual(response.context['featured'], recent)
        self.assertContains(response, 'reports/photos/example.jpg')
        self.assertContains(response, 'LGU review')
        self.assertNotContains(response, 'Private update')
        self.assertContains(response, reverse('citizen_report_edit', args=[earlier.pk]))
        self.assertNotContains(response, reverse('citizen_report_edit', args=[recent.pk]))
        response = self.client.get(reverse('citizen_my_reports'), {'status': 'forwarded'})
        self.assertEqual(list(response.context['reports']), [recent])
        self.assertEqual(response.context['report_filters'][0][2], 2)

    def test_counts_include_multiple_reports_with_the_same_status(self):
        self.client.force_login(self.citizen)
        for index in range(7):
            self.report(f'Issue {index}', citizen=self.citizen)
        for route in ('citizen_dashboard', 'citizen_my_reports'):
            response = self.client.get(reverse(route))
            self.assertEqual([count for key, label, count in response.context['report_filters']], [7, 7])

    def test_resolution_action_filter_matches_the_barangay_count(self):
        self.client.force_login(self.official)
        for status in ('requested', 'returned', 'pending_mayor', 'denied'):
            BarangayResolution.objects.create(report=self.report(status), status=status)
        self.assertEqual(self.client.get(reverse('brgy_dashboard')).context['resolution_requests'], 2)
        response = self.client.get(reverse('brgy_resolutions'), {'action': 'required'})
        self.assertEqual({r.status for r in response.context['resolutions']}, {'requested', 'returned'})

    def test_rejected_report_does_not_show_false_progress(self):
        self.client.force_login(self.citizen)
        self.report('Duplicate', 'rejected', citizen=self.citizen, rejection_reason='Already submitted.')
        response = self.client.get(reverse('citizen_dashboard'))
        self.assertContains(response, 'Already submitted.')
        self.assertNotContains(response, 'class="desk-progress"')

    def test_barangay_queue_and_grouped_inbox_respect_assignment_and_unread_filter(self):
        self.client.force_login(self.official)
        pending = self.report('School drain')
        self.report('Outside assignment', barangay='Balabag')
        self.report('Completed work', 'resolved')
        # Creation generates the initial alert for the assigned official.
        pending.staff_notifications.filter(recipient=self.official).update(is_read=True)
        reminder = ReportNotification.objects.create(
            recipient=self.official, report=pending, notification_type='pending_reminder',
        )
        response = self.client.get(reverse('brgy_dashboard'))
        self.assertEqual(list(response.context['waiting_reports']), [pending])
        self.assertNotContains(response, 'Outside assignment')
        self.assertContains(response, 'Waiting')
        self.assertEqual(list(response.context['report_notices']), [reminder])
        inbox = self.client.get(reverse('staff_notifications'))
        self.assertEqual(inbox.context['page_obj'].paginator.count, 1)
        group = inbox.context['page_obj'][0]
        self.assertEqual(group.notice_count, 2)
        self.assertEqual(len(group.other_notices), 1)
        unread = self.client.get(reverse('staff_notifications'), {'unread': 1})
        self.assertEqual(unread.context['page_obj'][0].notice_count, 1)

    def test_lgu_queue_separates_analytics_and_preserves_filter_across_pages(self):
        self.client.force_login(self.admin)
        for index in range(11):
            self.report(f'Forwarded {index}', 'forwarded')
        ongoing = self.report('Still underway', 'ongoing')
        self.report('Already resolved', 'resolved')
        response = self.client.get(reverse('admin_dashboard'), {'queue': 'forwarded', 'page': 2})
        self.assertEqual(len(response.context['page_obj']), 1)
        self.assertContains(response, 'queue=forwarded&amp;page=1')
        self.assertNotContains(response, 'Still underway')
        self.assertNotContains(response, 'Already resolved')
        self.assertNotContains(response, 'id="trend-chart"')
        response = self.client.get(reverse('admin_dashboard'), {'queue': 'ongoing'})
        self.assertEqual(list(response.context['page_obj']), [ongoing])
        analytics = self.client.get(reverse('admin_dashboard'), {'view': 'analytics'})
        self.assertContains(analytics, 'id="trend-chart"')
        self.assertContains(analytics, 'id="admin-dashboard-chart-data"')
        self.assertEqual(analytics.context['total'], 13)

    def test_project_posting_queue_excludes_unapproved_and_already_posted_items(self):
        self.client.force_login(self.admin)
        for status in ('pending_mayor', 'approved', 'forwarded_mpdo'):
            item = BarangayResolution.objects.create(report=self.report(status), status=status)
        response = self.client.get(reverse('admin_dashboard'), {'queue': 'posting'})
        self.assertEqual(list(response.context['page_obj']), [item])
        self.assertContains(response, f"{reverse('admin_ann_create')}?resolution={item.pk}")

    def test_mayor_can_reach_evidence_and_decision_from_queue(self):
        self.client.force_login(self.mayor)
        report = self.report('Damaged road', photo='reports/photos/evidence.jpg')
        resolution = BarangayResolution.objects.create(
            report=report, status='pending_mayor', submitted_at=timezone.now()-timedelta(days=1),
        )
        path = reverse('mayor_resolution_detail', args=[resolution.pk])
        self.assertContains(self.client.get(reverse('mayor_dashboard')), path)
        detail = self.client.get(path)
        for section in ('photos', 'documents', 'decision', 'history'):
            self.assertContains(detail, f'href="#{section}"')
            self.assertContains(detail, f'id="{section}"')
