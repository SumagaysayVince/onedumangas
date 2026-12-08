import json
from decimal import Decimal
from pathlib import Path

from django.contrib.staticfiles import finders
from django.test import TestCase
from django.urls import reverse

from .forms import AnnouncementForm, MayorResolutionReviewForm
from .models import Announcement, BarangayNotification, BarangayResolution, Report, User
from .views import build_decision_support_data


class MayorResolutionWorkflowTests(TestCase):
    def setUp(self):
        self.mayor = User.objects.create_user(
            username='mayor',
            password='pass12345',
            role='mayor',
        )
        self.admin = User.objects.create_user(
            username='mpdo',
            password='pass12345',
            role='admin',
        )
        self.barangay = User.objects.create_user(
            username='brgy',
            password='pass12345',
            role='barangay',
            barangay='Bacay',
        )
        self.report = Report.objects.create(
            title='Damaged drainage near school',
            description='Drainage has collapsed and affects nearby households.',
            category='flooding',
            status='forwarded',
            barangay='Bacay',
            brgy_note='Validated on-site by barangay personnel.',
            admin_note='Needs formal barangay resolution for funding review.',
            location_impact=3,
            latitude='11.175400',
            longitude='122.718600',
        )
        self.resolution = BarangayResolution.objects.create(
            report=self.report,
            requested_by=self.admin,
            submitted_by=self.barangay,
            status='pending_mayor',
            resolution_title='Resolution for drainage rehabilitation',
            resolution_details='Barangay requests municipal action.',
            mpdo_remarks='Formal action is needed due to safety and flooding risk.',
        )

    def test_mayor_detail_shows_supporting_decision_data(self):
        self.client.login(username='mayor', password='pass12345')

        response = self.client.get(reverse('mayor_resolution_detail', args=[self.resolution.pk]))

        self.assertContains(response, 'Supporting Decision Data')
        self.assertContains(response, 'PS = (2CW) + FF + TF + (2LI)')
        self.assertContains(response, 'MPDO remarks / reason for request')
        self.assertContains(response, 'This map is read-only')

    def test_denied_and_returned_decisions_require_remarks(self):
        form = MayorResolutionReviewForm(data={'mayor_decision': 'denied'}, instance=self.resolution)

        self.assertFalse(form.is_valid())
        self.assertIn('mayor_remarks', form.errors)

    def test_approved_decision_forwards_project_and_notifies_barangay(self):
        self.client.login(username='mayor', password='pass12345')

        detail = self.client.get(reverse('mayor_resolution_detail', args=[self.resolution.pk]))
        response = self.client.post(reverse('mayor_resolution_detail', args=[self.resolution.pk]), {
            'resolution_version': detail.context['form']['resolution_version'].value(),
            'mayor_decision': 'approved',
            'mayor_remarks': 'Approved for MPDO project posting preparation.',
            'project_name': 'Bacay Drainage Rehabilitation',
            'project_barangay': 'Bacay',
            'project_location': 'Near Bacay Elementary School',
            'project_description': 'Rehabilitate damaged drainage line.',
            'estimated_budget': '150,000.50',
            'target_start_date': '2026-06-01',
            'target_completion_date': '2026-07-15',
            'funding_status_remarks': 'For funding consideration by proper officials.',
        })

        self.assertRedirects(response, reverse('mayor_dashboard'))
        self.resolution.refresh_from_db()
        self.assertEqual(self.resolution.status, 'forwarded_mpdo')
        self.assertEqual(self.resolution.reviewed_by, self.mayor)
        self.assertEqual(self.resolution.estimated_budget, Decimal('150000.50'))
        self.assertTrue(BarangayNotification.objects.filter(
            recipient_barangay='Bacay',
            resolution=self.resolution,
            notification_type='mayor_decision',
        ).exists())

    def test_decision_support_data_uses_priority_formula(self):
        Report.objects.create(
            title='Similar drainage issue',
            description='Same barangay and category.',
            category='flooding',
            status='ongoing',
            barangay='Bacay',
            location_impact=2,
        )

        data = build_decision_support_data(self.report)

        expected = (
            (2 * data['category_weight'])
            + data['frequency_factor']
            + data['time_factor']
            + (2 * data['location_impact'])
        )
        self.assertEqual(data['computed_score'], expected)
        self.assertGreaterEqual(data['similar_count'], 1)


class AnnouncementTemplateFormTests(TestCase):
    def test_event_requires_event_specific_fields(self):
        form = AnnouncementForm(data={
            'post_type': 'event',
            'title': 'Municipal Job Fair',
            'content': 'A job fair for local applicants.',
            'concerned_barangay': 'Municipality-wide',
            'schedule_date': '2026-06-15',
            'location': 'Municipal gym',
            'is_published': 'on',
        })

        self.assertFalse(form.is_valid())
        self.assertIn('start_time', form.errors)
        self.assertIn('end_time', form.errors)
        self.assertIn('organizer', form.errors)

    def test_program_accepts_municipality_wide_coverage(self):
        form = AnnouncementForm(data={
            'post_type': 'program',
            'title': 'Livelihood Assistance',
            'content': 'Skills training and livelihood support.',
            'concerned_barangay': 'Municipality-wide',
            'schedule_date': '2026-06-20',
            'location': 'Municipal hall',
            'target_beneficiaries': 'Qualified residents of Dumangas',
            'contact_person': 'MPDO Office',
            'is_published': 'on',
        })

        self.assertTrue(form.is_valid(), form.errors)

    def test_development_project_accepts_peso_budget(self):
        form = AnnouncementForm(data={
            'post_type': 'project',
            'title': 'Drainage Improvement',
            'content': 'Drainage line rehabilitation.',
            'concerned_barangay': 'Bacay',
            'location': 'Purok 2',
            'schedule_date': '2026-07-01',
            'target_completion_date': '2026-08-30',
            'municipal_status': 'Planned',
            'project_budget': '\u20b11,250,000.75',
            'is_published': 'on',
        })

        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.cleaned_data['project_budget'], Decimal('1250000.75'))

    def test_barangay_query_includes_municipality_wide_announcements(self):
        brgy = User.objects.create_user(
            username='barangay-viewer',
            password='pass12345',
            role='barangay',
            barangay='Bacay',
        )
        barangay_post = Announcement.objects.create(
            post_type='program',
            title='Bacay Program',
            content='For Bacay residents.',
            concerned_barangay='Bacay',
            is_published=True,
        )
        wide_post = Announcement.objects.create(
            post_type='event',
            title='Municipal Event',
            content='For all barangays.',
            concerned_barangay='Municipality-wide',
            is_published=True,
        )
        other_post = Announcement.objects.create(
            post_type='project',
            title='Other Barangay Project',
            content='For another barangay.',
            concerned_barangay='Calao',
            is_published=True,
        )

        self.client.login(username='barangay-viewer', password='pass12345')
        response = self.client.get(reverse('brgy_announcements'))

        self.assertContains(response, barangay_post.title)
        self.assertContains(response, wide_post.title)
        self.assertNotContains(response, other_post.title)


class CitizenReportManagementTests(TestCase):
    def setUp(self):
        self.citizen = User.objects.create_user(
            username='citizen-owner',
            password='pass12345',
            role='citizen',
        )
        self.other_citizen = User.objects.create_user(
            username='other-citizen',
            password='pass12345',
            role='citizen',
        )
        self.barangay = User.objects.create_user(
            username='balabag-desk',
            password='pass12345',
            role='barangay',
            barangay='Balabag',
        )
        self.pending_report = Report.objects.create(
            citizen=self.citizen,
            title='Drainage concern',
            description='Water is pooling near the road.',
            category='flooding',
            status='pending',
            barangay='Bacay',
            location_name='Purok 1',
        )
        self.forwarded_report = Report.objects.create(
            citizen=self.citizen,
            title='Forwarded concern',
            description='Already validated by barangay.',
            category='infrastructure',
            status='forwarded',
            barangay='Balabag',
            location_name='Municipal road',
        )

    def test_visitor_and_citizen_can_load_the_bundled_report_location_index(self):
        asset_path = 'reports/data/dumangas-locations.json'
        guest_response = self.client.get(reverse('guest_report'))
        self.client.force_login(self.citizen)
        citizen_response = self.client.get(reverse('citizen_submit'))
        for response in (guest_response, citizen_response):
            self.assertContains(response, f'data-locations-url="/static/{asset_path}?')

        index_path = finders.find(asset_path)
        self.assertIsNotNone(index_path)
        locations = json.loads(Path(index_path).read_text(encoding='utf-8'))['locations']
        by_name = {location['name']: location for location in locations}
        market = by_name['Dumangas Public Market']
        self.assertEqual((market['latitude'], market['longitude']), (10.819794, 122.712064))
        self.assertIn('Barangay Balabag', by_name['Balabag']['aliases'])

    def test_citizen_report_forms_show_the_required_description_error(self):
        self.client.force_login(self.citizen)
        forms = (
            reverse('citizen_submit'),
            reverse('citizen_report_edit', args=[self.pending_report.pk]),
        )
        for url in forms:
            with self.subTest(url=url):
                response = self.client.post(url, {
                    'title': 'Missing description',
                    'category': 'flooding',
                    'description': '',
                    'barangay': 'Balabag',
                })
                self.assertFormError(response.context['form'], 'description', 'This field is required.')
                self.assertContains(response, (
                    '<ul class="errorlist" id="id_description_error">'
                    '<li>This field is required.</li></ul>'
                ), html=True)
                self.assertContains(response, 'aria-describedby="id_description_error"')

        self.assertFalse(Report.objects.filter(title='Missing description').exists())

    def test_citizen_can_edit_pending_report_and_barangay_queue_uses_updated_record(self):
        self.client.login(username='citizen-owner', password='pass12345')

        response = self.client.post(reverse('citizen_report_edit', args=[self.pending_report.pk]), {
            'title': 'Updated drainage concern',
            'description': 'Updated details for barangay validation.',
            'category': 'flooding',
            'barangay': 'Balabag',
            'location_name': 'Near the barangay hall',
            'latitude': '10.821581',
            'longitude': '122.712398',
        })

        self.assertRedirects(response, reverse('citizen_report_detail', args=[self.pending_report.pk]))
        self.pending_report.refresh_from_db()
        self.assertEqual(self.pending_report.title, 'Updated drainage concern')
        self.assertEqual(self.pending_report.barangay, 'Balabag')
        self.assertEqual(self.pending_report.status, 'pending')

        self.client.logout()
        self.client.login(username='balabag-desk', password='pass12345')
        response = self.client.get(reverse('brgy_validate_list'))

        self.assertContains(response, 'Updated drainage concern')

    def test_citizen_can_delete_pending_report(self):
        self.client.login(username='citizen-owner', password='pass12345')

        response = self.client.post(reverse('citizen_report_delete', args=[self.pending_report.pk]))

        self.assertRedirects(response, reverse('citizen_my_reports'))
        self.assertFalse(Report.objects.filter(pk=self.pending_report.pk).exists())

    def test_citizen_cannot_edit_or_delete_forwarded_report(self):
        self.client.login(username='citizen-owner', password='pass12345')

        edit_response = self.client.get(reverse('citizen_report_edit', args=[self.forwarded_report.pk]))
        delete_response = self.client.post(reverse('citizen_report_delete', args=[self.forwarded_report.pk]))

        self.assertRedirects(edit_response, reverse('citizen_report_detail', args=[self.forwarded_report.pk]))
        self.assertRedirects(delete_response, reverse('citizen_report_detail', args=[self.forwarded_report.pk]))
        self.assertTrue(Report.objects.filter(pk=self.forwarded_report.pk).exists())

    def test_citizen_cannot_manage_another_citizens_report(self):
        self.client.login(username='other-citizen', password='pass12345')

        edit_response = self.client.get(reverse('citizen_report_edit', args=[self.pending_report.pk]))
        delete_response = self.client.post(reverse('citizen_report_delete', args=[self.pending_report.pk]))

        self.assertEqual(edit_response.status_code, 404)
        self.assertEqual(delete_response.status_code, 404)
        self.assertTrue(Report.objects.filter(pk=self.pending_report.pk).exists())
