from django.conf import settings
from django.test import Client, TestCase
from django.urls import reverse

from .models import Announcement, BarangayResolution, Report, User
from .report_workflow import report_version
from .resolution_workflow import resolution_version


class LanguageSwitchTests(TestCase):
    def test_guest_can_switch_language_and_keep_the_current_page(self):
        guest = Client(enforce_csrf_checks=True)
        guest_path = f'{reverse("guest_report")}?source=home'
        switch_path = reverse('set_language')
        page = guest.get(guest_path)
        self.assertContains(page, 'English')
        csrf = guest.cookies[settings.CSRF_COOKIE_NAME].value

        for code, button in (
            ('fil', 'Isumite ang ulat bilang bisita'),
            ('hil', 'Ipasa ang report bilang bisita'),
            ('en-us', 'Submit guest report'),
        ):
            with self.subTest(language=code):
                response = guest.post(switch_path, {
                    'language': code, 'next': guest_path, 'csrfmiddlewaretoken': csrf,
                })
                self.assertRedirects(response, guest_path, fetch_redirect_response=False)
                self.assertEqual(response.cookies[settings.LANGUAGE_COOKIE_NAME].value, code)
                page = guest.get(guest_path)
                self.assertContains(page, f'<html lang="{code}">')
                self.assertContains(page, button)
                self.assertContains(page, f'value="{code}" lang="{code}" aria-current="true"')
                self.assertContains(page, 'Bantud Fabrica')

    def test_translated_citizen_form_keeps_category_and_barangay_values(self):
        user = User.objects.create_user(username='translated-citizen', role='citizen')
        self.client.force_login(user)
        self.client.post(reverse('set_language'), {'language': 'hil', 'next': reverse('citizen_submit')})
        url = reverse('citizen_submit')
        form = self.client.get(url)
        self.assertContains(form, 'Ipasa ang report')
        self.assertContains(form, 'Pagkontrol sang Baha kag Pagpauswag sang Agianan sang Tubig')
        self.assertContains(form, 'Magpili ukon magpangita sang barangay')
        self.assertContains(self.client.post(url, {}), 'Kinahanglan ini sabton.')

        response = self.client.post(url, {
            'title': 'Broken drain', 'description': 'The drain is blocked.',
            'category': 'flooding', 'barangay': 'Bantud Fabrica',
        }, follow=True)
        self.assertContains(response, 'Napasa na ang report.')
        report = Report.objects.get(citizen=user)
        self.assertEqual((report.category, report.barangay), ('flooding', 'Bantud Fabrica'))

    def test_barangay_review_translates_controls_and_preserves_report_text(self):
        official = User.objects.create_user(username='translated-official', role='barangay', barangay='Bacay')
        report = Report.objects.create(
            title='Uncollected garbage', description='Waste near the court.', category='environmental', barangay='Bacay',
        )
        self.client.force_login(official)
        detail_path = reverse('brgy_report_detail', args=[report.pk])
        for code, button, name_label, impact in (
            ('hil', 'Usisaa kag Ipasa sa LGU', 'Imo bug-os nga ngalan', 'Kasagaran nga Epekto (2)'),
            ('fil', 'Suriin at Ipasa sa LGU', 'Buong pangalan mo', 'Katamtamang Epekto (2)'),
        ):
            with self.subTest(language=code):
                self.client.post(reverse('set_language'), {'language': code, 'next': detail_path})
                detail = self.client.get(detail_path)
                for text in (button, name_label, impact, report.title, report.description):
                    self.assertContains(detail, text)

        self.client.post(reverse('set_language'), {'language': 'hil', 'next': detail_path})
        validation_path = reverse('brgy_do_validate', args=[report.pk])
        report.refresh_from_db()
        data = {'report_version': report_version(report), 'brgy_note': 'Verified on site.', 'location_impact': '2'}
        missing = self.client.post(validation_path, data)
        self.assertContains(missing, 'Kinahanglan ini sabton.')
        response = self.client.post(validation_path, {**data, 'validated_by_name': 'Maria Santos'}, follow=True)
        self.assertContains(response, f'Nausisa kag napasa sa LGU ang “{report.title}”.')
        report.refresh_from_db()
        self.assertEqual(report.status, 'forwarded')

    def test_barangay_report_notification_uses_the_viewers_language(self):
        official = User.objects.create_user(username='localized-notice', role='barangay', barangay='Bacay')
        report = Report.objects.create(title='Flooding', description='A blocked drain.', category='flooding', barangay='Bacay')
        self.client.force_login(official)
        path = reverse('staff_notifications')
        self.client.post(reverse('set_language'), {'language': 'hil', 'next': path})
        response = self.client.get(path)
        self.assertContains(response, 'Mga pahibalo sa report')
        self.assertContains(response, f'Bag-o nga report nga ginapaabot nga usisaon — Report #{report.pk}')

    def test_lgu_announcement_labels_translate_without_changing_stored_values(self):
        admin = User.objects.create_user(username='localized-lgu', role='admin')
        self.client.force_login(admin)
        path = reverse('admin_ann_create')
        self.client.post(reverse('set_language'), {'language': 'hil', 'next': path})
        form = self.client.get(path)
        self.assertContains(form, 'Klase sang pahibalo')
        self.assertContains(form, 'data-event="Titulo sang aktibidad"')
        self.assertContains(form, 'value="Municipality-wide"')
        invalid = self.client.post(path, {'post_type': 'project'})
        self.assertContains(invalid, 'Kinahanglan ini sabton para sa sini nga klase sang pahibalo.')

        response = self.client.post(path, {
            'post_type': 'project', 'title': 'Drainage repairs', 'content': 'Work starts next month.',
            'concerned_barangay': Announcement.MUNICIPALITY_WIDE, 'location': 'Main road',
            'schedule_date': '2027-01-10', 'target_completion_date': '2027-02-10', 'municipal_status': 'Planned',
        }, follow=True)
        self.assertContains(response, 'Natipigan bilang burador ang impormasyon sang munisipyo.')
        self.assertContains(response, 'Bug-os nga munisipyo')
        self.assertContains(response, 'Naplano')
        announcement = Announcement.objects.get(title='Drainage repairs')
        self.assertEqual(announcement.concerned_barangay, 'Municipality-wide')
        self.assertEqual(announcement.municipal_status, 'Planned')

    def test_mayor_decision_interface_and_validation_follow_selected_language(self):
        mayor = User.objects.create_user(username='localized-mayor', role='mayor')
        report = Report.objects.create(
            title='Drainage repairs', description='A blocked drain.', category='flooding', barangay='Bacay',
        )
        resolution = BarangayResolution.objects.create(report=report, status='pending_mayor')
        self.client.force_login(mayor)
        path = reverse('mayor_resolution_detail', args=[resolution.pk])
        self.client.post(reverse('set_language'), {'language': 'fil', 'next': path})
        response = self.client.get(path)
        self.assertContains(response, 'Suriin ang resolusyon ng barangay')
        self.assertContains(response, 'I-save ang Desisyon')
        self.assertContains(self.client.get(reverse('mayor_dashboard')), '1 kahilingan ang nahanap.')
        resolution.refresh_from_db()
        response = self.client.post(path, {'resolution_version': resolution_version(resolution), 'mayor_decision': 'denied'})
        self.assertContains(response, 'Kailangan ang tala para sa mga resolusyong tinanggihan o ibinalik.')

    def test_account_password_fields_and_help_use_the_site_language(self):
        self.client.post(reverse('set_language'), {'language': 'hil', 'next': reverse('register')})
        page = self.client.get(reverse('register'))
        self.assertContains(page, 'Dapat may indi magkubos sa 8 ka karakter ang password.')
        user = User.objects.create_user(username='localized-account', role='citizen')
        self.client.force_login(user)
        page = self.client.get(reverse('password_change'))
        self.assertContains(page, 'Daan nga password')
        self.assertContains(page, 'Bag-o nga password')
