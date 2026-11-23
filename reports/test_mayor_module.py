from datetime import timedelta
from unittest.mock import patch

from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import Client, TestCase, TransactionTestCase
from django.urls import reverse
from django.utils import timezone

from .models import Announcement, BarangayNotification, BarangayResolution, Report, ResolutionActivity, User
from .report_priorities import refresh_report_priorities
from .resolution_workflow import resolution_version


class MayorModuleTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.mayor = User.objects.create_user(username='review-mayor', role='mayor')
        cls.other_mayor = User.objects.create_user(username='other-reviewer', role='mayor')
        cls.admin = User.objects.create_user(username='review-admin', role='admin')
        cls.official = User.objects.create_user(username='review-official', role='barangay', barangay='Bacay')
        cls.citizen = User.objects.create_user(username='review-citizen', role='citizen')

    def setUp(self):
        self.report = Report.objects.create(
            title='Collapsed drainage', description='Drainage requires repair.', category='flooding',
            barangay='Bacay', status='forwarded', brgy_note='Inspected by the barangay.',
        )
        self.resolution = BarangayResolution.objects.create(
            report=self.report, requested_by=self.admin, submitted_by=self.official,
            status='pending_mayor', revision=1, resolution_title='Drainage rehabilitation',
            resolution_number='2026-001', resolution_details='Please rehabilitate this drainage.',
            submitted_at=timezone.now(),
        )
        self.client.force_login(self.mayor)

    def decision(self, decision='approved', **changes):
        self.resolution.refresh_from_db()
        fields = {
            'resolution_version': resolution_version(self.resolution),
            'mayor_decision': decision, 'mayor_remarks': 'Review explanation.',
            'project_name': 'Bacay Drainage Rehabilitation', 'project_location': 'School road',
            'project_description': 'Rehabilitate the damaged drainage.',
            'estimated_budget': '100000',
        }
        fields.update(changes)
        return fields

    def post_decision(self, fields):
        return self.client.post(reverse('mayor_resolution_detail', args=[self.resolution.pk]), fields)

    def publication_data(self, published=True):
        data = {
            'post_type': 'project', 'title': 'Drainage rehabilitation project',
            'content': 'Rehabilitation of the drainage near the school.',
            'concerned_barangay': 'Bacay', 'location': 'School road',
            'schedule_date': '2026-12-01', 'target_completion_date': '2027-01-15',
            'municipal_status': 'Planned',
        }
        if published:
            data['is_published'] = 'on'
        return data

    def test_dashboard_stages_do_not_overlap_and_history_is_searchable(self):
        for index, status in enumerate(('returned', 'denied', 'forwarded_mpdo', 'approved', 'requested')):
            report = Report.objects.create(title=f'Another concern {index}', description='Details', category='infrastructure', barangay='Balabag')
            BarangayResolution.objects.create(report=report, status=status, resolution_title=f'Request {index}')
        response = self.client.get(reverse('mayor_dashboard'))
        self.assertEqual([stage['count'] for stage in response.context['stage_cards']], [1, 1, 1, 1, 1])
        self.assertEqual(list(response.context['page_obj']), [self.resolution])
        response = self.client.get(reverse('mayor_dashboard'), {'status': 'all'})
        self.assertEqual(response.context['page_obj'].paginator.count, 5)
        for search in ('2026-001', 'Collapsed drainage', 'Drainage rehabilitation'):
            response = self.client.get(reverse('mayor_dashboard'), {'status': 'all', 'search': search, 'barangay': 'Bacay'})
            self.assertEqual(list(response.context['page_obj']), [self.resolution])
        response = self.client.get(reverse('mayor_dashboard'), {'status': 'denied', 'barangay': 'Balabag'})
        self.assertEqual(response.context['page_obj'].paginator.count, 1)
        self.assertContains(response, 'View record')

    def test_history_pagination_preserves_filters(self):
        for index in range(26):
            report = Report.objects.create(title=f'Drainage {index}', description='Details', category='flooding', barangay='Bacay')
            BarangayResolution.objects.create(report=report, status='denied', resolution_title='Drainage request')
        response = self.client.get(reverse('mayor_dashboard'), {'status': 'denied', 'barangay': 'Bacay', 'search': 'Drainage', 'page': '2'})
        self.assertEqual(len(response.context['page_obj']), 1)
        self.assertContains(response, 'status=denied&amp;barangay=Bacay&amp;search=Drainage&amp;page=1')

    def test_two_forms_cannot_overwrite_a_decision_or_duplicate_notifications(self):
        first = self.decision()
        second = dict(first, mayor_decision='denied', mayor_remarks='Conflicting decision')
        self.post_decision(first)
        self.client.force_login(self.other_mayor)
        response = self.post_decision(second)
        self.assertRedirects(response, reverse('mayor_resolution_detail', args=[self.resolution.pk]))
        self.resolution.refresh_from_db()
        self.assertEqual(self.resolution.mayor_decision, 'approved')
        self.assertEqual(self.resolution.reviewed_by, self.mayor)
        self.assertEqual(self.resolution.history.count(), 1)
        self.assertEqual(BarangayNotification.objects.filter(resolution=self.resolution).count(), 1)
        self.report.refresh_from_db()
        self.assertEqual(self.report.status, 'forwarded')

    def test_missing_tampered_and_wrong_resolution_versions_are_rejected(self):
        other = BarangayResolution.objects.create(report=Report.objects.create(title='Other', description='Other', category='flooding'))
        for token in ('', 'tampered', resolution_version(other)):
            self.post_decision(self.decision(resolution_version=token))
        self.resolution.refresh_from_db()
        self.assertEqual(self.resolution.status, 'pending_mayor')
        self.assertFalse(self.resolution.history.exists())

    def test_report_edits_invalidate_review_even_if_timestamp_does_not_change(self):
        fields = self.decision()
        Report.objects.filter(pk=self.report.pk).update(admin_note='Updated LGU recommendation')
        self.post_decision(fields)
        self.resolution.refresh_from_db()
        self.assertEqual(self.resolution.status, 'pending_mayor')

    def test_automatic_priority_updates_do_not_invalidate_review(self):
        Report.objects.filter(pk=self.report.pk).update(created_at=timezone.now() - timedelta(days=15))
        fields = self.decision()
        refresh_report_priorities()
        self.post_decision(fields)
        self.resolution.refresh_from_db()
        self.assertEqual(self.resolution.status, 'forwarded_mpdo')

    def test_notification_or_history_failure_rolls_back_the_entire_decision(self):
        for target in ('reports.views.record_resolution_activity', 'reports.views.create_barangay_mayor_decision_notification'):
            with self.subTest(target=target):
                fields = self.decision()
                with patch(target, side_effect=RuntimeError('Write failed')):
                    with self.assertRaises(RuntimeError):
                        self.post_decision(fields)
                self.resolution.refresh_from_db()
                self.assertEqual(self.resolution.status, 'pending_mayor')
                self.assertIsNone(self.resolution.reviewed_by)
                self.assertFalse(self.resolution.history.exists())
                self.assertFalse(BarangayNotification.objects.filter(resolution=self.resolution).exists())

    def test_rejected_form_does_not_change_summary_or_create_history(self):
        response = self.post_decision(self.decision(project_name='', project_description=''))
        self.assertEqual(response.status_code, 200)
        self.assertFormError(response.context['form'], 'project_name', 'This field is required when approving a resolution.')
        self.assertEqual(response.context['resolution'].status, 'pending_mayor')
        self.assertFalse(self.resolution.history.exists())

    def test_return_resubmit_and_approve_preserves_all_previous_details(self):
        old_review = self.decision()
        self.post_decision(self.decision('returned', mayor_remarks='Add a detailed cost estimate.'))
        returned = self.resolution.history.get()
        self.client.force_login(self.official)
        detail = self.client.get(reverse('brgy_resolution_detail', args=[self.resolution.pk]))
        fields = {
            'resolution_version': detail.context['form']['resolution_version'].value(),
            'resolution_title': 'Revised drainage rehabilitation',
            'resolution_number': '2026-001-R1', 'resolution_details': 'Revised estimate attached in the request.',
        }
        self.client.post(reverse('brgy_resolution_detail', args=[self.resolution.pk]), fields)
        self.resolution.refresh_from_db()
        self.assertEqual(self.resolution.revision, 2)
        self.assertIsNone(self.resolution.mayor_decision)
        returned.refresh_from_db()
        self.assertEqual(returned.remarks, 'Add a detailed cost estimate.')
        self.assertEqual(returned.snapshot['resolution_title'], 'Drainage rehabilitation')
        self.assertIsNone(returned.snapshot['project_name'])
        self.client.force_login(self.mayor)
        self.post_decision(old_review)
        self.resolution.refresh_from_db()
        self.assertEqual(self.resolution.status, 'pending_mayor')
        self.post_decision(self.decision())
        self.assertEqual(list(self.resolution.history.values_list('event_type', flat=True)), ['returned', 'submitted', 'approved'])
        response = self.client.get(reverse('mayor_resolution_detail', args=[self.resolution.pk]))
        self.assertContains(response, 'Add a detailed cost estimate.')
        self.assertContains(response, 'Revised drainage rehabilitation')

    def test_resubmission_cannot_replay_or_overwrite_newer_submission(self):
        self.resolution.status = 'returned'
        self.resolution.save()
        self.client.force_login(self.official)
        data = {'resolution_version': resolution_version(self.resolution), 'resolution_details': 'Latest barangay revision'}
        self.client.post(reverse('brgy_resolution_detail', args=[self.resolution.pk]), data)
        self.client.post(reverse('brgy_resolution_detail', args=[self.resolution.pk]), dict(data, resolution_details='Stale duplicate'))
        self.resolution.refresh_from_db()
        self.assertEqual(self.resolution.resolution_details, 'Latest barangay revision')
        self.assertEqual(self.resolution.history.count(), 1)

    def test_submission_and_history_are_atomic(self):
        self.resolution.status = 'returned'
        self.resolution.save()
        self.client.force_login(self.official)
        data = {'resolution_version': resolution_version(self.resolution), 'resolution_details': 'Revision'}
        with patch('reports.views.record_resolution_activity', side_effect=RuntimeError('Write failed')):
            with self.assertRaises(RuntimeError):
                self.client.post(reverse('brgy_resolution_detail', args=[self.resolution.pk]), data)
        self.resolution.refresh_from_db()
        self.assertEqual(self.resolution.status, 'returned')
        self.assertEqual(self.resolution.revision, 1)

    def test_lgu_request_is_recorded_and_failed_history_rolls_back_creation(self):
        self.resolution.delete()
        self.client.force_login(self.admin)
        route = reverse('admin_request_resolution', args=[self.report.pk])
        with patch('reports.views.record_resolution_activity', side_effect=RuntimeError('Write failed')):
            with self.assertRaises(RuntimeError):
                self.client.post(route, {'mpdo_remarks': 'Formal action needed.'})
        self.assertFalse(BarangayResolution.objects.filter(report=self.report).exists())
        self.client.post(route, {'mpdo_remarks': 'Formal action needed.'})
        resolution = BarangayResolution.objects.get(report=self.report)
        self.assertEqual(resolution.history.get().event_type, 'requested')
        self.client.post(route, {'mpdo_remarks': 'Updated reason for formal action.'})
        self.client.post(route, {'mpdo_remarks': 'Updated reason for formal action.'})
        self.assertEqual(list(resolution.history.values_list('event_type', flat=True)), ['requested', 'request_updated'])

    def test_publication_draft_publish_withdraw_and_delete_keep_stages_current(self):
        self.post_decision(self.decision())
        self.client.force_login(self.admin)
        create_url = reverse('admin_ann_create') + f'?resolution={self.resolution.pk}'
        self.client.post(create_url, self.publication_data(published=False))
        post = Announcement.objects.get(source_resolution=self.resolution)
        self.resolution.refresh_from_db()
        self.assertEqual(self.resolution.status, 'forwarded_mpdo')
        self.assertEqual(self.resolution.history.count(), 1)
        self.assertRedirects(self.client.get(create_url), reverse('admin_ann_edit', args=[post.pk]))
        edit_url = reverse('admin_ann_edit', args=[post.pk])
        self.client.post(edit_url, dict(self.publication_data(), post_type='event'))
        post.refresh_from_db()
        self.assertEqual(post.post_type, 'project')
        self.resolution.refresh_from_db()
        self.assertEqual(self.resolution.status, 'approved')
        self.assertEqual(self.resolution.history.latest('pk').actor, self.admin)
        self.client.post(edit_url, self.publication_data(published=False))
        self.resolution.refresh_from_db()
        self.assertEqual(self.resolution.status, 'forwarded_mpdo')
        self.client.post(edit_url, self.publication_data())
        self.client.post(reverse('admin_ann_delete', args=[post.pk]))
        self.resolution.refresh_from_db()
        self.assertEqual(self.resolution.status, 'forwarded_mpdo')
        self.assertEqual(list(self.resolution.history.values_list('event_type', flat=True)), [
            'approved', 'project_posted', 'project_unpublished', 'project_posted', 'project_unpublished',
        ])

    def test_publication_and_history_failure_roll_back_post_and_stage(self):
        self.post_decision(self.decision())
        self.client.force_login(self.admin)
        with patch('reports.resolution_workflow.record_resolution_activity', side_effect=RuntimeError('Write failed')):
            with self.assertRaises(RuntimeError):
                self.client.post(reverse('admin_ann_create') + f'?resolution={self.resolution.pk}', self.publication_data())
        self.resolution.refresh_from_db()
        self.assertEqual(self.resolution.status, 'forwarded_mpdo')
        self.assertFalse(Announcement.objects.filter(source_resolution=self.resolution).exists())

    def test_history_and_decisions_require_mayor_role_and_csrf(self):
        route = reverse('mayor_resolution_detail', args=[self.resolution.pk])
        csrf_client = Client(enforce_csrf_checks=True)
        csrf_client.force_login(self.mayor)
        self.assertEqual(csrf_client.post(route, self.decision()).status_code, 403)
        for user in (self.admin, self.official, self.citizen):
            self.client.force_login(user)
            self.assertEqual(self.client.get(reverse('mayor_dashboard')).status_code, 302)
            self.assertEqual(self.client.post(route, self.decision()).status_code, 302)
        self.assertFalse(self.resolution.history.exists())


class ResolutionHistoryMigrationTests(TransactionTestCase):
    def test_existing_resolution_is_preserved_without_inventing_past_events(self):
        executor = MigrationExecutor(connection)
        old_target = [('reports', '0014_report_notifications')]
        new_target = [('reports', '0015_resolution_history_and_publication')]
        executor.migrate(old_target)
        try:
            apps = executor.loader.project_state(old_target).apps
            UserModel = apps.get_model('reports', 'User')
            ReportModel = apps.get_model('reports', 'Report')
            ResolutionModel = apps.get_model('reports', 'BarangayResolution')
            mayor = UserModel.objects.create(username='legacy-mayor', role='mayor')
            report = ReportModel.objects.create(title='Existing concern', description='Existing details', category='flooding')
            resolution = ResolutionModel.objects.create(
                report=report, status='returned', mayor_decision='returned', reviewed_by=mayor,
                mayor_remarks='Original review explanation.', resolution_details='Original request.', decided_at=timezone.now(),
            )
            executor = MigrationExecutor(connection)
            executor.migrate(new_target)
            current = BarangayResolution.objects.get(pk=resolution.pk)
            self.assertEqual(current.status, 'returned')
            self.assertEqual(current.mayor_remarks, 'Original review explanation.')
            entry = current.history.get()
            self.assertTrue(entry.imported)
            self.assertEqual(entry.actor_name, 'legacy-mayor')
            self.assertEqual(entry.snapshot['resolution_details'], 'Original request.')
            self.assertEqual(entry.event_type, 'imported')
            self.assertIsNone(entry.snapshot['project_name'])
        finally:
            executor = MigrationExecutor(connection)
            executor.migrate(executor.loader.graph.leaf_nodes())
