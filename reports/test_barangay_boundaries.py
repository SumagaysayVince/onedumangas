from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from .barangay_boundaries import barangay_boundaries, locate_barangay
from .forms import BARANGAYS
from .models import Report, User


class BarangayBoundaryTests(SimpleTestCase):
    def test_dataset_covers_each_barangay(self):
        features = barangay_boundaries()
        self.assertEqual(len(features), 45)
        self.assertCountEqual([feature['properties']['barangay'] for feature in features], BARANGAYS)
        self.assertEqual(len({feature['properties']['psgc'] for feature in features}), 45)

    def test_uses_the_polygon_even_at_a_different_barangays_reference_point(self):
        point = next(feature['properties']['reference_point'] for feature in barangay_boundaries()
                     if feature['properties']['barangay'] == 'Ilaya 2nd')
        longitude, latitude = point
        self.assertEqual(locate_barangay(latitude, longitude).barangay, 'Ilaya 3rd')

    def test_shared_border_and_gps_uncertainty_require_a_choice(self):
        border = locate_barangay(10.835710712, 122.712477614)
        self.assertEqual(border.status, 'ambiguous')
        self.assertIsNone(border.barangay)
        self.assertCountEqual(
            [feature['properties']['barangay'] for feature in border.features],
            ['Ilaya 2nd', 'Ilaya 3rd'],
        )
        self.assertEqual(locate_barangay(10.8012, 122.7332).barangay, 'Bacay')
        self.assertEqual(locate_barangay(10.8012, 122.7332, accuracy=1000).status, 'ambiguous')
        self.assertEqual(locate_barangay(10.75, 122.68).status, 'outside')

    def test_lookup_returns_the_boundary_and_validates_coordinates(self):
        url = reverse('report_barangay_lookup')
        result = self.client.post(url, {'latitude': '10.8012', 'longitude': '122.7332'}).json()
        self.assertEqual(result['barangay'], 'Bacay')
        self.assertEqual(result['boundaries']['features'][0]['properties']['barangay'], 'Bacay')
        for latitude, longitude in [('91', '122.7332'), ('0', '0'), ('', '122.7332')]:
            response = self.client.post(url, {'latitude': latitude, 'longitude': longitude})
            self.assertEqual(response.status_code, 400)


class ReportBarangayDetectionTests(TestCase):
    report_data = {
        'title': 'Damaged road',
        'description': 'Damage near the intersection.',
        'category': 'infrastructure',
        'latitude': '10.801200',
        'longitude': '122.733200',
    }

    @classmethod
    def setUpTestData(cls):
        cls.citizen = User.objects.create_user(username='boundary-citizen', role='citizen')

    def test_guest_and_citizen_can_submit_with_a_detected_barangay(self):
        self.assertEqual(self.client.post(reverse('guest_report'), self.report_data).status_code, 302)
        self.assertEqual(Report.objects.latest('pk').barangay, 'Bacay')
        self.client.force_login(self.citizen)
        response = self.client.post(reverse('citizen_submit'), self.report_data)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Report.objects.latest('pk').barangay, 'Bacay')

    def test_recomputes_automatic_choices_and_preserves_manual_choices(self):
        url = reverse('guest_report')
        for detected, expected in [('true', 'Bacay'), ('false', 'Sapao')]:
            with self.subTest(detected=detected):
                response = self.client.post(url, {
                    **self.report_data, 'barangay': 'Sapao', 'barangay_detected': detected,
                })
                self.assertEqual(response.status_code, 302)
                self.assertEqual(Report.objects.latest('pk').barangay, expected)

    def test_ambiguous_guest_pin_requires_a_barangay_choice(self):
        response = self.client.post(reverse('guest_report'), {
            **self.report_data, 'location_accuracy': '1000', 'barangay_detected': 'true', 'barangay': 'Bacay',
        })
        self.assertEqual(response.status_code, 200)
        self.assertIn('barangay', response.context['form'].errors)
        self.assertFalse(Report.objects.exists())
