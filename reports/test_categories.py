from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse

from .forms import GuestReportForm, ReportAdminForm, ReportForm
from .models import Report, User


class ReportCategoryTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.citizen = User.objects.create_user(username='category-citizen', role='citizen')
        cls.admin = User.objects.create_user(username='category-admin', role='admin')

    def report_data(self, category):
        return {
            'title': 'Municipal infrastructure concern',
            'description': 'The site requires municipal inspection and rehabilitation.',
            'barangay': 'Bacay',
            'category': category,
        }

    def test_guest_and_citizen_can_submit_each_of_the_five_categories(self):
        categories = ('flooding', 'infrastructure', 'environmental', 'public_facility', 'development')
        for route in ('guest_report', 'citizen_submit'):
            if route == 'citizen_submit':
                self.client.force_login(self.citizen)
            for category in categories:
                with self.subTest(route=route, category=category):
                    response = self.client.post(reverse(route), self.report_data(category))
                    self.assertEqual(response.status_code, 302)
                    report = Report.objects.latest('pk')
                    self.assertEqual(report.category, category)
                    self.assertEqual(report.citizen_id, self.citizen.pk if route == 'citizen_submit' else None)
                    self.assertEqual(report.category_weight(), {
                        'flooding': 5, 'infrastructure': 4, 'environmental': 4,
                        'public_facility': 3, 'development': 2,
                    }[category])

    def test_previous_category_is_rejected_for_new_submissions(self):
        for route in ('guest_report', 'citizen_submit'):
            if route == 'citizen_submit':
                self.client.force_login(self.citizen)
            with self.subTest(route=route):
                response = self.client.post(reverse(route), self.report_data('safety'))
                self.assertEqual(response.status_code, 200)
                self.assertIn('category', response.context['form'].errors)
        self.assertFalse(Report.objects.exists())

    def test_new_forms_and_maintenance_admin_offer_only_five_categories(self):
        for form_class in (GuestReportForm, ReportForm, ReportAdminForm):
            with self.subTest(form=form_class.__name__):
                field = form_class().fields['category']
                self.assertEqual(len([value for value, _ in field.choices if value]), 5)
                with self.assertRaises(ValidationError):
                    field.clean('safety')

    def test_citizen_can_edit_previous_report_without_reclassification(self):
        report = Report.objects.create(citizen=self.citizen, **self.report_data('safety'))
        original_score = report.priority_score
        self.client.force_login(self.citizen)
        data = self.report_data('safety')
        data['title'] = 'Updated inspection details'
        response = self.client.post(reverse('citizen_report_edit', args=[report.pk]), data)
        self.assertRedirects(response, reverse('citizen_report_detail', args=[report.pk]))
        report.refresh_from_db()
        self.assertEqual(report.title, data['title'])
        self.assertEqual(report.category, 'safety')
        self.assertEqual(report.priority_score, original_score)
        self.assertEqual(report.category_weight(), 5)
        self.assertContains(self.client.get(reverse('citizen_report_detail', args=[report.pk])),
                            'Public Safety Structural Concerns (previous category)')
        self.assertEqual(ReportAdminForm(instance=report).fields['category'].clean('safety'), 'safety')

    def test_current_report_cannot_be_changed_to_previous_category(self):
        report = Report.objects.create(citizen=self.citizen, **self.report_data('flooding'))
        self.client.force_login(self.citizen)
        response = self.client.post(reverse('citizen_report_edit', args=[report.pk]), self.report_data('safety'))
        self.assertEqual(response.status_code, 200)
        self.assertIn('category', response.context['form'].errors)
        report.refresh_from_db()
        self.assertEqual(report.category, 'flooding')

    def test_previous_reports_remain_filterable_and_counted_in_dashboard(self):
        previous = Report.objects.create(**self.report_data('safety'))
        current = Report.objects.create(**self.report_data('flooding'))
        self.client.force_login(self.admin)
        response = self.client.get(reverse('admin_all_reports'), {'category': 'safety'})
        self.assertEqual(list(response.context['reports']), [previous])
        self.assertContains(response, '<optgroup label="Previous categories">', html=False)
        dashboard = self.client.get(reverse('admin_dashboard'))
        categories = {item['category']: item for item in dashboard.context['category_counts']}
        self.assertEqual(categories['safety']['count'], 1)
        self.assertEqual(categories['safety']['label'], previous.get_category_display())
        self.assertEqual(categories['flooding']['label'], current.get_category_display())

    def test_new_category_descriptions_are_available_on_public_and_submission_pages(self):
        for route in ('landing', 'guest_report', 'citizen_submit'):
            if route == 'citizen_submit':
                self.client.force_login(self.citizen)
            response = self.client.get(reverse(route))
            with self.subTest(route=route):
                for description in Report.CATEGORY_DESCRIPTIONS.values():
                    self.assertContains(response, description)
                self.assertNotContains(response, 'Public Safety Structural Concerns')
