from datetime import timedelta
from unittest.mock import patch

from django.core import mail
from django.db import transaction
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .models import AdminAction, Report, ReportNotification, User
from .report_priorities import refresh_report_priorities
from .report_workflow import report_version


@override_settings(EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend')
class ReportStatusWorkflowTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_user(username='workflow-admin', role='admin')
        cls.other_admin = User.objects.create_user(username='workflow-other-admin', role='admin')
        cls.official = User.objects.create_user(username='workflow-bacay', role='barangay', barangay='Bacay')
        cls.other_official = User.objects.create_user(username='workflow-balabag', role='barangay', barangay='Balabag')
        cls.citizen = User.objects.create_user(username='workflow-citizen', role='citizen')
        cls.mayor = User.objects.create_user(username='workflow-mayor', role='mayor')

    def setUp(self):
        self.report = Report.objects.create(
            title='Road damage', description='Please inspect this road.',
            citizen=self.citizen, category='infrastructure', barangay='Bacay',
        )

    def data(self, **changes):
        self.report.refresh_from_db()
        fields = {
            'report_version': report_version(self.report),
            'status': 'ongoing', 'admin_note': 'An inspection team was assigned.',
            'validated_by_name': 'María de la Cruz',
            'brgy_note': 'The damage was verified on site.', 'location_impact': '2',
            'rejection_reason': 'A duplicate of an existing report.',
        }
        fields.update(changes)
        return fields

    def post(self, user, route, **changes):
        self.client.force_login(user)
        return self.client.post(reverse(route, args=[self.report.pk]), self.data(**changes))

    def set_status(self, status):
        self.report.status = status
        self.report.save()

    def test_full_barangay_and_lgu_path_preserves_each_status_and_actor(self):
        self.post(self.official, 'brgy_do_validate', validated_by_name='  María de la Cruz  ')
        self.report.refresh_from_db()
        self.assertEqual(self.report.status, 'forwarded')
        self.assertEqual(self.report.validated_by, self.official)
        self.assertEqual(self.report.validated_by_name, 'María de la Cruz')
        self.assertEqual(self.report.location_impact, 2)
        self.client.force_login(self.admin)
        self.assertContains(self.client.get(reverse('admin_dashboard')), 'María de la Cruz')
        activity = self.client.get(reverse('admin_activity'), {'kind': 'reports'})
        self.assertContains(activity, 'María de la Cruz')
        self.assertContains(activity, self.official.username)
        self.post(self.admin, 'admin_update_status', status='ongoing')
        self.post(self.other_admin, 'admin_update_status', status='resolved')
        self.report.refresh_from_db()
        self.assertEqual(self.report.status, 'resolved')
        detail = self.client.get(reverse('admin_report_detail', args=[self.report.pk]))
        self.assertContains(detail, 'María de la Cruz')
        self.assertContains(detail, self.official.username)
        self.assertEqual(list(self.report.actions.order_by('pk').values_list(
            'old_status', 'new_status', 'actor_id',
        )), [
            ('pending', 'forwarded', self.official.pk),
            ('forwarded', 'ongoing', self.admin.pk),
            ('ongoing', 'resolved', self.other_admin.pk),
        ])

    def test_lgu_only_accepts_current_step_or_the_next_allowed_step(self):
        statuses = [value for value, _ in Report.STATUS_CHOICES]
        allowed = {'forwarded': ('forwarded', 'ongoing'), 'ongoing': ('ongoing', 'resolved')}
        for source in statuses:
            for target in statuses:
                with self.subTest(source=source, target=target):
                    self.report.actions.all().delete()
                    self.report.refresh_from_db()
                    self.report.status, self.report.admin_note = source, 'Original note'
                    self.report.save()
                    self.post(self.admin, 'admin_update_status', status=target)
                    self.report.refresh_from_db()
                    accepted = target in allowed.get(source, ())
                    self.assertEqual(self.report.status, target if accepted else source)
                    self.assertEqual(self.report.actions.count(), int(accepted))
                    if not accepted:
                        self.assertEqual(self.report.admin_note, 'Original note')

    def test_lgu_form_shows_only_available_statuses_and_closes_terminal_forms(self):
        self.client.force_login(self.admin)
        for status, choices in [
            ('forwarded', ['forwarded', 'ongoing']), ('ongoing', ['ongoing', 'resolved']),
            ('pending', ['pending']), ('resolved', ['resolved']), ('rejected', ['rejected']),
        ]:
            with self.subTest(status=status):
                self.set_status(status)
                response = self.client.get(reverse('admin_report_detail', args=[self.report.pk]))
                self.assertEqual([value for value, _ in response.context['form'].fields['status'].choices], choices)
                if status in ('forwarded', 'ongoing'):
                    self.assertContains(response, 'name="report_version"')
                    self.assertContains(response, 'Save status update')
                else:
                    self.assertNotContains(response, 'Save status update')

    def test_barangay_can_reject_pending_report_with_an_audit_reason(self):
        self.post(self.official, 'brgy_do_reject', validated_by_name='')
        self.report.refresh_from_db()
        self.assertEqual(self.report.status, 'rejected')
        action = self.report.actions.get()
        self.assertEqual((action.old_status, action.new_status), ('pending', 'rejected'))
        self.assertEqual(action.note, self.report.rejection_reason)

    def test_legacy_validated_report_displays_the_officials_username(self):
        self.report.validated_by = self.official
        self.set_status('forwarded')
        self.client.force_login(self.admin)
        detail = self.client.get(reverse('admin_report_detail', args=[self.report.pk]))
        self.assertContains(detail, self.official.username)

    def test_validation_rejects_a_missing_name(self):
        data = self.data()
        del data['validated_by_name']
        self.client.force_login(self.official)
        response = self.client.post(reverse('brgy_do_validate', args=[self.report.pk]), data)
        self.assertEqual(response.status_code, 200)
        self.assertIn('validated_by_name', response.context['validate_form'].errors)
        self.report.refresh_from_db()
        self.assertEqual(self.report.status, 'pending')
        self.assertFalse(self.report.actions.exists())

    def test_barangay_cannot_validate_or_reject_reports_after_pending(self):
        for status in ('forwarded', 'ongoing', 'resolved', 'rejected'):
            for route in ('brgy_do_validate', 'brgy_do_reject'):
                with self.subTest(status=status, route=route):
                    self.set_status(status)
                    self.post(self.official, route)
                    self.report.refresh_from_db()
                    self.assertEqual(self.report.status, status)
                    self.assertFalse(self.report.actions.exists())

    def test_required_validation_fields_and_rejection_reason_are_enforced(self):
        for route, field, value in [
            ('brgy_do_validate', 'validated_by_name', '   '),
            ('brgy_do_validate', 'brgy_note', '   '),
            ('brgy_do_validate', 'location_impact', ''),
            ('brgy_do_validate', 'location_impact', '9'),
            ('brgy_do_reject', 'rejection_reason', '   '),
        ]:
            with self.subTest(route=route, field=field):
                response = self.post(self.official, route, **{field: value})
                self.assertEqual(response.status_code, 200)
                form = response.context['validate_form' if route == 'brgy_do_validate' else 'reject_form']
                self.assertIn(field, form.errors)
                self.assertContains(response, form.errors[field][0])
                self.report.refresh_from_db()
                self.assertEqual(self.report.status, 'pending')
                self.assertFalse(self.report.actions.exists())

    def test_missing_tampered_and_wrong_report_versions_cannot_bypass_checks(self):
        unrelated = Report.objects.create(title='Other', description='Other.', category='flooding')
        for user, route, source in [
            (self.admin, 'admin_update_status', 'forwarded'),
            (self.official, 'brgy_do_validate', 'pending'),
            (self.official, 'brgy_do_reject', 'pending'),
        ]:
            for token in ('', 'tampered-version', report_version(unrelated)):
                with self.subTest(route=route, token=token):
                    self.set_status(source)
                    self.post(user, route, report_version=token)
                    self.report.refresh_from_db()
                    self.assertEqual(self.report.status, source)
                    self.assertFalse(self.report.actions.exists())

    def test_two_staff_forms_cannot_overwrite_each_other(self):
        self.set_status('forwarded')
        self.client.force_login(self.admin)
        detail = self.client.get(reverse('admin_report_detail', args=[self.report.pk]))
        token = detail.context['form']['report_version'].value()
        self.post(self.admin, 'admin_update_status', report_version=token, admin_note='First staff decision')
        self.post(self.other_admin, 'admin_update_status', report_version=token, admin_note='Outdated second decision')
        self.report.refresh_from_db()
        self.assertEqual(self.report.status, 'ongoing')
        self.assertEqual(self.report.admin_note, 'First staff decision')
        self.assertEqual(self.report.actions.count(), 1)
        response = self.client.get(reverse('admin_report_detail', args=[self.report.pk]))
        self.assertContains(response, 'This report has changed or the form is outdated.')

    def test_same_status_note_edit_also_invalidates_other_forms(self):
        self.set_status('ongoing')
        token = self.data()['report_version']
        self.post(self.admin, 'admin_update_status', status='ongoing', admin_note='Latest note')
        self.post(self.other_admin, 'admin_update_status', report_version=token, status='resolved')
        self.report.refresh_from_db()
        self.assertEqual(self.report.status, 'ongoing')
        self.assertEqual(self.report.admin_note, 'Latest note')
        self.assertEqual(self.report.actions.count(), 1)

    def test_repeated_approval_and_conflicting_rejection_only_record_one_decision(self):
        fields = self.data()
        self.client.force_login(self.official)
        self.client.post(reverse('brgy_do_validate', args=[self.report.pk]), fields)
        self.client.post(reverse('brgy_do_validate', args=[self.report.pk]), {
            **fields, 'validated_by_name': 'Different Official',
        })
        self.client.post(reverse('brgy_do_reject', args=[self.report.pk]), fields)
        self.report.refresh_from_db()
        self.assertEqual(self.report.status, 'forwarded')
        self.assertEqual(self.report.validated_by_name, fields['validated_by_name'])
        self.assertEqual(self.report.actions.count(), 1)
        self.assertFalse(self.report.rejection_reason)

    def assert_citizen_edit_invalidates_staff_review(self):
        fields = self.data()
        self.client.force_login(self.citizen)
        self.client.post(reverse('citizen_report_edit', args=[self.report.pk]), {
            'title': 'Corrected road location', 'description': 'Updated details.',
            'category': 'infrastructure', 'barangay': 'Bacay',
        })
        self.client.force_login(self.official)
        self.client.post(reverse('brgy_do_validate', args=[self.report.pk]), fields)
        self.report.refresh_from_db()
        self.assertEqual(self.report.status, 'pending')
        self.assertEqual(self.report.title, 'Corrected road location')
        self.assertFalse(self.report.actions.exists())

    def test_citizen_edit_invalidates_a_barangay_review_of_older_details(self):
        self.assert_citizen_edit_invalidates_staff_review()

    def test_citizen_edit_with_identical_timestamp_invalidates_staff_review(self):
        with patch('django.utils.timezone.now', return_value=self.report.updated_at):
            self.assert_citizen_edit_invalidates_staff_review()

    def test_priority_refresh_does_not_invalidate_staff_review_forms(self):
        self.set_status('forwarded')
        Report.objects.filter(pk=self.report.pk).update(created_at=timezone.now() - timedelta(days=12))
        fields = self.data()
        original_updated_at = self.report.updated_at
        refresh_report_priorities()
        self.report.refresh_from_db()
        self.assertEqual(self.report.updated_at, original_updated_at)
        self.client.force_login(self.admin)
        self.client.post(reverse('admin_update_status', args=[self.report.pk]), fields)
        self.report.refresh_from_db()
        self.assertEqual(self.report.status, 'ongoing')

    def test_unchanged_note_submission_is_a_no_op(self):
        self.set_status('ongoing')
        original_updated_at = self.report.updated_at
        self.post(self.admin, 'admin_update_status', status='ongoing', admin_note='')
        self.report.refresh_from_db()
        self.assertEqual(self.report.updated_at, original_updated_at)
        self.assertFalse(self.report.actions.exists())

    def test_audit_failure_rolls_back_status_notes_priority_and_queued_callbacks(self):
        for user, route, source in [
            (self.admin, 'admin_update_status', 'forwarded'),
            (self.official, 'brgy_do_validate', 'pending'),
            (self.official, 'brgy_do_reject', 'pending'),
        ]:
            with self.subTest(route=route):
                self.set_status(source)
                before = Report.objects.values().get(pk=self.report.pk)
                self.client.force_login(user)
                with self.captureOnCommitCallbacks(execute=True) as callbacks:
                    with patch('reports.views.log_action', side_effect=RuntimeError('Audit unavailable')):
                        with self.assertRaises(RuntimeError):
                            self.client.post(reverse(route, args=[self.report.pk]), self.data())
                self.assertEqual(Report.objects.values().get(pk=self.report.pk), before)
                self.assertFalse(self.report.actions.exists())
                self.assertEqual(callbacks, [])
                self.assertEqual(len(mail.outbox), 0)

    def test_status_failures_do_not_create_activity_entries(self):
        self.set_status('forwarded')
        fields = self.data()
        self.client.force_login(self.admin)
        with patch.object(Report, 'save', side_effect=RuntimeError('Save unavailable')):
            with self.assertRaises(RuntimeError):
                self.client.post(reverse('admin_update_status', args=[self.report.pk]), fields)
        self.report.refresh_from_db()
        self.assertEqual(self.report.status, 'forwarded')
        self.assertFalse(self.report.actions.exists())

    def test_successful_history_and_status_share_one_transaction(self):
        self.set_status('forwarded')
        fields = self.data()
        self.client.force_login(self.admin)
        from .views import log_action
        observations = []

        def observe(*args, **kwargs):
            observations.append(transaction.get_connection().in_atomic_block)
            return log_action(*args, **kwargs)

        with patch('reports.views.log_action', side_effect=observe):
            self.client.post(reverse('admin_update_status', args=[self.report.pk]), fields)
        self.assertEqual(observations, [True])
        self.assertEqual(self.report.actions.count(), 1)

    def test_role_barangay_scope_post_only_and_csrf_protections_remain(self):
        for user, route in [
            (self.citizen, 'admin_update_status'), (self.mayor, 'admin_update_status'),
            (self.admin, 'brgy_do_validate'), (self.citizen, 'brgy_do_reject'),
        ]:
            self.post(user, route)
        self.assertEqual(self.post(self.other_official, 'brgy_do_validate').status_code, 404)
        for user, route in [
            (self.admin, 'admin_update_status'), (self.official, 'brgy_do_validate'),
            (self.official, 'brgy_do_reject'),
        ]:
            self.client.force_login(user)
            self.assertEqual(self.client.get(reverse(route, args=[self.report.pk])).status_code, 405)
            csrf_client = Client(enforce_csrf_checks=True)
            csrf_client.force_login(user)
            self.assertEqual(csrf_client.post(reverse(route, args=[self.report.pk]), self.data()).status_code, 403)
        self.report.refresh_from_db()
        self.assertEqual(self.report.status, 'pending')
        self.assertFalse(AdminAction.objects.exists())

    def test_existing_pending_alerts_survive_failed_transition(self):
        notices = list(ReportNotification.objects.filter(report=self.report).values())
        self.post(self.admin, 'admin_update_status', status='resolved')
        self.assertEqual(list(ReportNotification.objects.filter(report=self.report).values()), notices)
        self.report.refresh_from_db()
        self.assertEqual(self.report.status, 'pending')
