import json
import re
from decimal import Decimal

from django.test import Client, TestCase
from django.urls import reverse

from .models import BarangayResolution, Report, User
from .report_workflow import report_version


class ReportCoordinateTests(TestCase):
    report_data = {
        'title': 'Road damage near the market',
        'description': 'The road requires inspection.',
        'category': 'infrastructure',
        'barangay': 'Bacay',
    }

    @classmethod
    def setUpTestData(cls):
        cls.citizen = User.objects.create_user(username='coordinate-citizen', role='citizen')
        cls.report = Report.objects.create(
            citizen=cls.citizen, **cls.report_data,
            latitude=Decimal('10.821581'), longitude=Decimal('122.712398'),
        )

    def setUp(self):
        self.guest = Client()
        self.client.force_login(self.citizen)
        self.edit_url = reverse('citizen_report_edit', args=[self.report.pk])
        self.submit_paths = (
            (self.guest, reverse('guest_report')),
            (self.client, reverse('citizen_submit')),
        )

    def test_rejects_invalid_and_partial_pins_with_visible_errors(self):
        incomplete = 'The map pin is incomplete. Choose a new location or clear the pin.'
        cases = (
            ('90.000001', '122.712398', 'latitude', 'Latitude must be between -90 and 90.'),
            ('-90.000001', '122.712398', 'latitude', 'Latitude must be between -90 and 90.'),
            ('10.821581', '180.000001', 'longitude', 'Longitude must be between -180 and 180.'),
            ('10.821581', '-180.000001', 'longitude', 'Longitude must be between -180 and 180.'),
            ('10.821581', '', 'longitude', incomplete),
            ('', '122.712398', 'latitude', incomplete),
            ('0', '', 'longitude', incomplete),
        )
        for client, url in (*self.submit_paths, (self.client, self.edit_url)):
            for latitude, longitude, field, message in cases:
                with self.subTest(url=url, latitude=latitude, longitude=longitude):
                    response = client.post(url, {**self.report_data, 'latitude': latitude, 'longitude': longitude})
                    self.assertEqual(response.status_code, 200)
                    self.assertFormError(response.context['form'], field, message)
                    self.assertContains(response, message)

        self.assertEqual(Report.objects.count(), 1)
        self.report.refresh_from_db()
        self.assertEqual((self.report.latitude, self.report.longitude), (Decimal('10.821581'), Decimal('122.712398')))

    def test_accepts_valid_pairs_and_optional_pins(self):
        for client, url in self.submit_paths:
            for latitude, longitude, expected in (
                ('10.821581', '122.712398', (Decimal('10.821581'), Decimal('122.712398'))),
                ('-90', '180', (Decimal('-90'), Decimal('180'))),
                ('0', '122.712398', (Decimal('0'), Decimal('122.712398'))),
                ('0', '0', (None, None)),
                ('', '', (None, None)),
            ):
                with self.subTest(url=url, latitude=latitude, longitude=longitude):
                    response = client.post(url, {**self.report_data, 'latitude': latitude, 'longitude': longitude})
                    self.assertEqual(response.status_code, 302)
                    saved = Report.objects.latest('pk')
                    self.assertEqual((saved.latitude, saved.longitude), expected)

    def test_can_clear_a_previously_saved_invalid_pin_when_editing(self):
        Report.objects.filter(pk=self.report.pk).update(latitude=91, longitude=None)
        self.assertContains(self.client.get(self.edit_url), 'id="clear-location"')

        response = self.client.post(self.edit_url, {**self.report_data, 'latitude': '', 'longitude': ''})
        self.assertRedirects(response, reverse('citizen_report_detail', args=[self.report.pk]))
        self.report.refresh_from_db()
        self.assertIsNone(self.report.latitude)
        self.assertIsNone(self.report.longitude)


class AdminReportRegressionTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_user(username='system-check-admin', role='admin')
        cls.report = Report.objects.create(
            title='Road damage near the school',
            description='The road requires inspection.',
            category='infrastructure',
            barangay='Bacay',
            status='forwarded',
            latitude='10.821581',
            longitude='122.712398',
        )

    def setUp(self):
        self.client.force_login(self.admin)

    def test_status_history_preserves_each_previous_status(self):
        for previous, current in [('forwarded', 'ongoing'), ('ongoing', 'resolved')]:
            with self.subTest(previous=previous, current=current):
                detail = self.client.get(reverse('admin_report_detail', args=[self.report.pk]))
                response = self.client.post(
                    reverse('admin_update_status', args=[self.report.pk]),
                    {
                        'status': current, 'admin_note': 'Inspection and repair update.',
                        'report_version': detail.context['form']['report_version'].value(),
                    },
                )

                self.assertRedirects(response, reverse('admin_report_detail', args=[self.report.pk]))
                self.report.refresh_from_db()
                self.assertEqual(self.report.status, current)
                action = self.report.actions.latest('pk')
                self.assertEqual(action.old_status, previous)
                self.assertEqual(action.new_status, current)
                self.assertEqual(action.actor, self.admin)

    def test_invalid_status_keeps_the_report_and_history_unchanged(self):
        detail = self.client.get(reverse('admin_report_detail', args=[self.report.pk]))
        response = self.client.post(
            reverse('admin_update_status', args=[self.report.pk]),
            {
                'status': 'unknown-status', 'admin_note': 'Invalid update.',
                'report_version': detail.context['form']['report_version'].value(),
            },
        )

        self.assertRedirects(response, reverse('admin_report_detail', args=[self.report.pk]))
        self.report.refresh_from_db()
        self.assertEqual(self.report.status, 'forwarded')
        self.assertFalse(self.report.actions.exists())

    def test_map_titles_cannot_break_out_of_the_json_script(self):
        title = '</script><script>alert(123)</script>'
        Report.objects.filter(pk=self.report.pk).update(title=title)

        response = self.client.get(reverse('admin_map'))

        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, title)
        match = re.search(
            r'<script id="admin-map-pins" type="application/json">(.*?)</script>',
            response.content.decode(),
            re.S,
        )
        self.assertIsNotNone(match)
        pins = json.loads(match.group(1))
        self.assertEqual(pins[0]['title'], title)
        self.assertEqual(pins[0]['id'], self.report.pk)


class BarangayReportAccessTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.official = User.objects.create_user(
            username='scope-bantud', role='barangay', barangay='Bantud',
        )
        cls.own_report = Report.objects.create(
            title='Assigned report', description='For Bantud officials.',
            category='infrastructure', barangay='bantud',
        )
        cls.other_report = Report.objects.create(
            title='Other barangay report', description='For Bantud Fabrica officials.',
            category='infrastructure', barangay='Bantud Fabrica',
        )
        cls.unassigned_reports = [
            Report.objects.create(
                title=f'Unassigned report {index}', description='Needs LGU routing.',
                category='infrastructure', barangay=barangay,
            )
            for index, barangay in enumerate(('', None))
        ]
        cls.other_resolution = BarangayResolution.objects.create(report=cls.other_report)

    def setUp(self):
        self.client.force_login(self.official)

    def test_dashboard_and_queue_only_include_exact_barangay(self):
        dashboard = self.client.get(reverse('brgy_dashboard'))
        self.assertEqual(dashboard.context['total'], 1)
        queue = self.client.get(reverse('brgy_validate_list'))
        self.assertQuerySetEqual(queue.context['reports'], [self.own_report])
        self.assertEqual(
            self.client.get(reverse('brgy_report_detail', args=[self.own_report.pk])).status_code,
            200,
        )

    def test_other_and_unassigned_reports_cannot_be_read_or_reviewed(self):
        for report in [self.other_report, *self.unassigned_reports]:
            with self.subTest(barangay=report.barangay):
                self.assert_report_access_denied(report)

    def test_official_without_barangay_cannot_read_or_review_reports(self):
        for barangay in ('', None, '   '):
            with self.subTest(barangay=barangay):
                self.official.barangay = barangay
                self.official.save(update_fields=['barangay'])
                dashboard = self.client.get(reverse('brgy_dashboard'))
                self.assertEqual(dashboard.context['total'], 0)
                self.assert_report_access_denied(self.own_report)

    def test_resolutions_follow_the_same_barangay_scope(self):
        for barangay in ('Bantud', ''):
            with self.subTest(barangay=barangay):
                self.official.barangay = barangay
                self.official.save(update_fields=['barangay'])
                response = self.client.get(reverse('brgy_resolutions'))
                self.assertQuerySetEqual(response.context['resolutions'], [])
                self.assertEqual(self.client.get(reverse(
                    'brgy_resolution_detail', args=[self.other_resolution.pk],
                )).status_code, 404)

    def assert_report_access_denied(self, report):
        self.assertEqual(
            self.client.get(reverse('brgy_report_detail', args=[report.pk])).status_code, 404,
        )
        for route in ('brgy_do_validate', 'brgy_do_reject'):
            response = self.client.post(reverse(route, args=[report.pk]), {
                'report_version': report_version(report),
                'brgy_note': 'Verified on site.', 'location_impact': '2',
                'rejection_reason': 'Duplicate report.',
            })
            self.assertEqual(response.status_code, 404)
            report.refresh_from_db()
            self.assertEqual(report.status, 'pending')
            self.assertFalse(report.actions.exists())
