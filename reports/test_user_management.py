import json
from datetime import datetime, timedelta
from importlib import reload
from io import StringIO
import re
from urllib.parse import parse_qs, urlsplit
from unittest.mock import patch

from django.contrib import admin as django_admin
from django.contrib.admin.models import ADDITION, CHANGE, LogEntry
from django.contrib.auth.models import Permission
from django.contrib.auth.tokens import default_token_generator
from django.contrib.contenttypes.models import ContentType
from django.core import mail
from django.core.cache import cache
from django.core.management import call_command, CommandError
from django.db import IntegrityError, transaction
from django.test import Client, RequestFactory, SimpleTestCase, TestCase, override_settings
from django.urls import clear_url_caches, resolve, Resolver404, reverse
from django.utils import timezone

from .models import AdminAction, LoginAttempt, Report, User
from .forms import RegisterForm


@override_settings(
    PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'],
    EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend',
    SITE_URL='https://portal.example',
)
class UserManagementTests(TestCase):
    password = 'Office!TrialPass482'

    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_user('lgu-desk', password=cls.password, role='admin', email='desk@example.com')
        cls.manager = User.objects.create_user('accounts-office', password=cls.password, role='admin', email='accounts@example.com')
        permission = Permission.objects.get(content_type__app_label='reports', content_type__model='user', codename='change_user')
        cls.manager.user_permissions.add(permission)
        cls.citizen = User.objects.create_user(
            'resident', password=cls.password, email='resident@example.com',
            first_name='Private', last_name='Resident', phone='09123456789',
        )
        cls.official = User.objects.create_user(
            'official', password=cls.password, role='barangay', barangay='Bacay',
            email='official@example.com', first_name='Private', last_name='Staff', phone='09123456780',
        )
        cls.mayor = User.objects.create_user('mayor', password=cls.password, role='mayor')
        cls.owner = User.objects.create_superuser('system-owner', email='owner@example.com', password=cls.password, role='admin')

    def setUp(self):
        cache.clear()
        self.client.force_login(self.admin)

    def account_data(self, account=None, **changes):
        data = {
            'username': account.username if account else 'new-account',
            'email': account.email if account else 'new@example.com',
            'first_name': 'Office', 'last_name': 'User', 'phone': '',
            'role': account.role if account else 'admin', 'barangay': '',
        }
        if not account:
            data.update(password1=self.password, password2=self.password)
        data.update(changes)
        return data

    def profile_data(self, **changes):
        data = {
            'username': self.citizen.username, 'first_name': 'Private', 'last_name': 'Resident',
            'email': self.citizen.email, 'phone': self.citizen.phone,
            'receive_email_notifications': 'on', 'current_password': self.password,
        }
        data.update(changes)
        return data

    def support_url(self, name='admin_user_password', account=None):
        return reverse(name, args=[(account or self.citizen).pk])

    def request_link(self, **extra):
        return self.client.post(self.support_url(), {'reason': 'Citizen requested help, ticket 42.', **extra})

    def recovery_path(self):
        return re.search(r'https://portal\.example(\S+)', mail.outbox[-1].body).group(1)

    def test_directory_lists_only_office_accounts_and_hides_personal_details(self):
        User.objects.create_user('legacy-account', role='legacy')
        response = self.client.get(reverse('admin_users'))
        self.assertCountEqual(
            response.context['page_obj'],
            [self.admin, self.manager, self.official, self.mayor, self.owner],
        )
        self.assertEqual(response.context['page_obj'].paginator.count, 5)
        self.assertNotContains(response, self.citizen.username)
        self.assertNotContains(response, '<option value="citizen">')
        self.assertContains(response, 'o***@***')
        for private in (self.official.get_full_name(), self.official.email, self.official.phone):
            self.assertNotContains(response, private)
        self.assertNotContains(response, reverse('admin_user_edit', args=[self.citizen.pk]))
        self.assertContains(response, reverse('admin_user_create'))
        self.assertContains(response, 'Create Account')
        self.assertNotContains(response, self.support_url())
        self.assertNotContains(response, self.support_url('admin_user_status'))

    def test_directory_search_cannot_probe_names_or_email_addresses(self):
        for search in (self.official.email, self.official.get_full_name(), self.official.phone):
            with self.subTest(search=search):
                response = self.client.get(reverse('admin_users'), {'search': search})
                self.assertEqual(list(response.context['page_obj']), [])

    def test_directory_filters_stay_within_office_roles(self):
        url = reverse('admin_users')
        for filters in ({'search': self.citizen.username}, {'role': 'citizen'}):
            with self.subTest(filters=filters):
                response = self.client.get(url, filters)
                self.assertEqual(list(response.context['page_obj']), [])
        response = self.client.get(url, {'search': self.official.username, 'role': 'barangay', 'status': 'active'})
        self.assertEqual(list(response.context['page_obj']), [self.official])

    def test_regular_admin_cannot_edit_citizen_or_protected_accounts_through_direct_urls(self):
        protected = User.objects.create_user('protected-office', role='admin', is_staff=True)
        for name, args in [('admin_user_edit', [self.citizen.pk]), ('admin_user_edit', [self.owner.pk]), ('admin_user_edit', [protected.pk])]:
            for method in ('get', 'post'):
                with self.subTest(route=name, args=args, method=method):
                    self.assertEqual(getattr(self.client, method)(reverse(name, args=args), self.account_data()).status_code, 403)
        self.assertFalse(User.objects.filter(username='new-account').exists())

    def test_lgu_account_creation_has_a_visibility_toggle_for_each_password(self):
        response = self.client.get(reverse('admin_user_create'))
        self.assertContains(response, 'reports/js/access.js')
        for name in ('password1', 'password2'):
            self.assertContains(response, f'<input type="password" name="{name}"')
            self.assertContains(
                response, f'<button type="button" class="access-password-toggle" hidden aria-controls="id_{name}"',
                count=1,
            )

    def test_lgu_admin_can_create_lgu_barangay_and_mayor_accounts(self):
        response = self.client.get(reverse('admin_user_create'))
        self.assertContains(response, 'Create Account')
        self.assertEqual(list(response.context['form'].fields['role'].choices), [
            ('', 'Choose account type'), ('admin', 'LGU Admin'), ('barangay', 'Barangay Official'),
            ('mayor', 'Office of the Mayor'),
        ])
        for role in ('admin', 'barangay', 'mayor'):
            with self.subTest(role=role):
                response = self.client.post(reverse('admin_user_create'), self.account_data(
                    username=f'created-{role}', email=f'created-{role}@example.com', role=role, barangay='Bacay',
                    is_staff='on', is_superuser='on', user_permissions=['1'],
                ))
                self.assertRedirects(response, reverse('admin_users'))
                account = User.objects.get(username=f'created-{role}')
                self.assertEqual(account.role, role)
                self.assertEqual(account.barangay, 'Bacay' if role == 'barangay' else '')
                self.assertTrue(account.is_active)
                self.assertTrue(account.check_password(self.password))
                self.assertFalse(account.is_staff)
                self.assertFalse(account.is_superuser)
                self.assertFalse(account.has_perm('reports.change_user'))
                entry = LogEntry.objects.get(user=self.admin, object_id=str(account.pk))
                self.assertEqual(entry.content_type, ContentType.objects.get_for_model(account))
                self.assertEqual(entry.action_flag, ADDITION)
                self.assertEqual(entry.object_repr, str(account))
                self.assertEqual(entry.change_message, f'Created account with role: {account.get_role_display()}.')
                self.assertTrue(Client().login(username=account.username, password=self.password))

    def test_regular_admin_creation_rejects_citizen_and_unknown_roles(self):
        for role in ('citizen', 'superuser', ''):
            with self.subTest(role=role):
                response = self.client.post(reverse('admin_user_create'), self.account_data(role=role))
                self.assertEqual(response.status_code, 200)
                self.assertIn('role', response.context['form'].errors)
        self.assertFalse(User.objects.filter(username='new-account').exists())

    def test_regular_admin_creation_requires_barangay_and_unique_username(self):
        for data, error_field in (
            (self.account_data(role='barangay'), 'barangay'),
            (self.account_data(username=self.citizen.username), 'username'),
        ):
            response = self.client.post(reverse('admin_user_create'), data)
            self.assertEqual(response.status_code, 200)
            self.assertIn(error_field, response.context['form'].errors)
        self.assertFalse(User.objects.filter(username='new-account').exists())

    def test_staff_creation_and_edit_reject_an_email_used_by_another_account(self):
        email = ' Resident@EXAMPLE.COM '
        response = self.client.post(reverse('admin_user_create'), self.account_data(email=email))
        self.assertFormError(response.context['form'], 'email', 'This email address is already in use.')
        response = self.client.post(
            self.support_url('admin_user_edit', self.official), self.account_data(self.official, email=email),
        )
        self.assertFormError(response.context['form'], 'email', 'This email address is already in use.')
        self.assertFalse(User.objects.filter(username='new-account').exists())
        self.official.refresh_from_db()
        self.assertEqual(self.official.email, 'official@example.com')

    def test_profile_accepts_own_email_and_rejects_another_accounts_email(self):
        self.client.force_login(self.citizen)
        url = reverse('account_profile')
        response = self.client.post(url, self.profile_data(email=' Official@EXAMPLE.COM '))
        self.assertFormError(response.context['form'], 'email', 'This email address is already in use.')
        self.assertRedirects(self.client.post(url, self.profile_data(email='Resident@EXAMPLE.COM')), url)

    def test_registration_rejects_an_existing_email_at_validation_and_save(self):
        self.client.logout()
        url = reverse('register')
        data = self.account_data(email=' RESIDENT@example.com ')
        response = self.client.post(url, data)
        self.assertFormError(response.context['form'], 'email', 'This email address is already in use.')

        # Exercise the save path when the form lookup misses a concurrent claim.
        with patch.object(RegisterForm, 'clean_email', lambda form: form.cleaned_data['email']):
            response = self.client.post(url, data)
        self.assertFormError(response.context['form'], 'email', 'This email address is already in use.')
        self.assertFalse(User.objects.filter(username='new-account').exists())
        self.assertFalse(response.wsgi_request.user.is_authenticated)

    def test_direct_email_updates_obey_the_same_uniqueness_rule(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            User.objects.filter(pk=self.official.pk).update(email=' Resident@EXAMPLE.COM ')
        self.official.refresh_from_db()
        self.assertEqual(self.official.email, 'official@example.com')

    def test_create_account_link_is_available_from_lgu_dashboard(self):
        self.assertContains(self.client.get(reverse('admin_dashboard')), reverse('admin_user_create'))

    def test_citizen_edit_blocked_even_for_designated_admin_and_superuser(self):
        for actor in (self.admin, self.manager, self.owner):
            self.client.force_login(actor)
            for method in ('get', 'post'):
                response = getattr(self.client, method)(self.support_url('admin_user_edit'), self.account_data(self.citizen, role='admin'))
                self.assertEqual(response.status_code, 403)
        self.citizen.refresh_from_db()
        self.assertEqual(self.citizen.email, 'resident@example.com')
        self.assertEqual(self.citizen.role, 'citizen')

    def test_regular_admin_can_edit_each_office_account_and_changes_are_audited(self):
        for account in (self.manager, self.official, self.mayor):
            with self.subTest(role=account.role):
                edit_url = self.support_url('admin_user_edit', account)
                self.assertContains(self.client.get(reverse('admin_users')), edit_url)
                response = self.client.get(edit_url)
                self.assertEqual(response.status_code, 200)
                self.assertNotContains(response, self.support_url('admin_user_password', account))
                original_password = account.password
                original_role = account.role
                response = self.client.post(edit_url, self.account_data(
                    account, first_name='Updated', last_name='Office',
                    email=f'{account.username}-updated@example.com', phone='09999999999',
                    barangay='Balabag', is_active='', is_staff='on', is_superuser='on',
                    receive_email_notifications='', user_permissions=['1'],
                    password='Attacker!Password761',
                ))
                self.assertRedirects(response, reverse('admin_users'))
                account.refresh_from_db()
                self.assertEqual(account.first_name, 'Updated')
                self.assertEqual(account.last_name, 'Office')
                self.assertEqual(account.email, f'{account.username}-updated@example.com')
                self.assertEqual(account.phone, '09999999999')
                self.assertEqual(account.role, original_role)
                self.assertEqual(account.barangay, 'Balabag' if original_role == 'barangay' else '')
                self.assertEqual(account.password, original_password)
                self.assertTrue(account.is_active)
                self.assertTrue(account.receive_email_notifications)
                self.assertFalse(account.is_staff)
                self.assertFalse(account.is_superuser)
                entry = LogEntry.objects.get(user=self.admin, object_id=str(account.pk))
                self.assertIn('Updated account fields:', entry.change_message)

    def test_regular_admin_can_change_office_roles_but_cannot_convert_to_citizen(self):
        edit_url = self.support_url('admin_user_edit', self.official)
        for role in ('mayor', 'admin', 'barangay'):
            response = self.client.post(edit_url, self.account_data(self.official, role=role, barangay='Bacay'))
            self.assertRedirects(response, reverse('admin_users'))
            self.official.refresh_from_db()
            self.assertEqual(self.official.role, role)
        response = self.client.post(edit_url, self.account_data(self.official, role='citizen'))
        self.assertIn('role', response.context['form'].errors)
        self.official.refresh_from_db()
        self.assertEqual(self.official.role, 'barangay')

    def test_regular_admin_cannot_change_own_role_or_access_status_when_editing(self):
        response = self.client.post(self.support_url('admin_user_edit', self.admin), self.account_data(
            self.admin, role='mayor', is_active='', is_staff='on', is_superuser='on',
        ))
        self.assertRedirects(response, reverse('admin_users'))
        self.admin.refresh_from_db()
        self.assertEqual(self.admin.role, 'admin')
        self.assertTrue(self.admin.is_active)
        self.assertFalse(self.admin.is_staff)
        self.assertFalse(self.admin.is_superuser)

    def test_designated_admin_can_create_staff_without_granting_system_privileges(self):
        self.client.force_login(self.manager)
        response = self.client.post(reverse('admin_user_create'), self.account_data(is_staff='on', is_superuser='on', user_permissions=['1']))
        self.assertRedirects(response, reverse('admin_users'))
        account = User.objects.get(username='new-account')
        self.assertEqual(account.role, 'admin')
        self.assertTrue(account.check_password(self.password))
        self.assertFalse(account.is_staff)
        self.assertFalse(account.is_superuser)
        self.assertFalse(account.has_perm('reports.change_user'))

    def test_designated_admin_cannot_create_citizen_or_convert_staff_to_citizen(self):
        self.client.force_login(self.manager)
        response = self.client.post(reverse('admin_user_create'), self.account_data(role='citizen'))
        self.assertTrue(response.context['form'].errors)
        self.assertFalse(User.objects.filter(username='new-account').exists())
        response = self.client.post(self.support_url('admin_user_edit', self.official), self.account_data(self.official, role='citizen'))
        self.assertTrue(response.context['form'].errors)
        self.official.refresh_from_db()
        self.assertEqual(self.official.role, 'barangay')

    def test_staff_role_assignment_and_required_barangay(self):
        self.client.force_login(self.manager)
        response = self.client.post(reverse('admin_user_create'), self.account_data(role='barangay'))
        self.assertContains(response, 'Select a barangay for this official.')
        for role in ('admin', 'mayor', 'barangay'):
            response = self.client.post(self.support_url('admin_user_edit', self.official), self.account_data(self.official, role=role, barangay='Bacay'))
            self.assertRedirects(response, reverse('admin_users'))
            self.official.refresh_from_db()
            self.assertEqual(self.official.role, role)
            self.assertEqual(self.official.barangay, 'Bacay' if role == 'barangay' else '')

    def test_staff_edit_cannot_change_status_or_notification_preferences(self):
        self.client.force_login(self.manager)
        response = self.client.post(self.support_url('admin_user_edit', self.official), self.account_data(self.official, barangay='Bacay', is_active='', receive_email_notifications=''))
        self.assertRedirects(response, reverse('admin_users'))
        self.official.refresh_from_db()
        self.assertTrue(self.official.is_active)
        self.assertTrue(self.official.receive_email_notifications)

    def test_designated_admin_cannot_change_own_role_or_suspend_self(self):
        self.client.force_login(self.manager)
        response = self.client.post(self.support_url('admin_user_edit', self.manager), self.account_data(self.manager, role='mayor', is_active=''))
        self.assertRedirects(response, reverse('admin_users'))
        self.manager.refresh_from_db()
        self.assertEqual(self.manager.role, 'admin')
        self.assertTrue(self.manager.is_active)
        self.assertEqual(self.client.post(self.support_url('admin_user_status', self.manager), {'reason': 'Self suspension', 'expected_active': 'true'}).status_code, 403)

    def test_anonymous_and_other_roles_cannot_use_management_actions(self):
        routes = [
            ('admin_users', []), ('admin_user_create', []), ('admin_activity', []),
            ('admin_user_edit', [self.citizen.pk]), ('admin_user_password', [self.citizen.pk]),
            ('admin_user_status', [self.citizen.pk]),
        ]
        self.client.logout()
        for name, args in routes:
            self.assertRedirects(self.client.get(reverse(name, args=args)),
                f'{reverse("login")}?next={reverse(name, args=args)}', fetch_redirect_response=False)
        for actor in (self.citizen, self.official, self.mayor):
            self.client.force_login(actor)
            for name, args in routes:
                for method in ('get', 'post'):
                    self.assertEqual(getattr(self.client, method)(reverse(name, args=args), {'reason': 'Attempt', 'expected_active': 'true'}).status_code, 302)

    def test_ordinary_admin_cannot_support_staff_or_protected_citizens(self):
        protected = User.objects.create_user('protected', is_staff=True, password=self.password)
        for target in (self.official, self.manager, self.owner, protected):
            for name in ('admin_user_password', 'admin_user_status'):
                for method in ('get', 'post'):
                    self.assertEqual(getattr(self.client, method)(self.support_url(name, target), {'reason': 'Attempt', 'expected_active': 'true'}).status_code, 403)

    def test_suspension_requires_reason_and_does_not_change_identity(self):
        for data in ({}, {'reason': '   ', 'expected_active': 'true'}, {'reason': 'Missing expected status'}):
            response = self.client.post(self.support_url('admin_user_status'), data)
            self.assertTrue(response.context['form'].errors)
        self.citizen.refresh_from_db()
        self.assertTrue(self.citizen.is_active)
        self.assertFalse(LogEntry.objects.filter(object_id=str(self.citizen.pk)).exists())

    def test_suspend_reactivate_preserves_reports_blocks_sessions_and_notifies(self):
        report = Report.objects.create(citizen=self.citizen, title='Road concern', description='Road damage.', category='infrastructure')
        resident_client = Client()
        resident_client.force_login(self.citizen)
        for expected_active in (True, False):
            with self.captureOnCommitCallbacks(execute=True):
                response = self.client.post(self.support_url('admin_user_status'), {
                    'reason': 'Verified abuse review, ticket 42.' if expected_active else 'Review completed.',
                    'expected_active': 'true' if expected_active else 'false',
                    'email': 'attacker@example.com', 'role': 'admin',
                })
            self.assertRedirects(response, reverse('admin_users'))
            self.citizen.refresh_from_db()
            self.assertEqual(self.citizen.is_active, not expected_active)
            self.assertEqual(self.citizen.email, 'resident@example.com')
            self.assertEqual(self.citizen.role, 'citizen')
            self.assertTrue(Report.objects.filter(pk=report.pk, citizen=self.citizen).exists())
            self.assertEqual(Client().login(username=self.citizen.username, password=self.password), not expected_active)
            self.assertEqual(mail.outbox[-1].to, ['resident@example.com'])
            if expected_active:
                self.assertEqual(resident_client.get(reverse('citizen_dashboard')).status_code, 302)
        entries = LogEntry.objects.filter(object_id=str(self.citizen.pk))
        self.assertEqual(entries.count(), 2)
        self.assertTrue(any('Verified abuse review' in entry.change_message for entry in entries))

    def test_status_action_rejects_stale_confirmation(self):
        response = self.client.post(self.support_url('admin_user_status'), {'reason': 'A stale request.', 'expected_active': 'false'})
        self.assertContains(response, 'This account status changed.')
        self.citizen.refresh_from_db()
        self.assertTrue(self.citizen.is_active)

    def test_status_notification_failure_does_not_undo_audited_status(self):
        with patch('reports.views.send_account_status_email', side_effect=OSError('SMTP unavailable')):
            with self.captureOnCommitCallbacks(execute=True):
                response = self.client.post(self.support_url('admin_user_status'), {'reason': 'Abuse review.', 'expected_active': 'true'})
        self.assertEqual(response.status_code, 302)
        self.citizen.refresh_from_db()
        self.assertFalse(self.citizen.is_active)
        self.assertTrue(LogEntry.objects.filter(object_id=str(self.citizen.pk), change_message__contains='Abuse review').exists())

    def test_recovery_emails_saved_address_without_setting_password_or_exposing_token(self):
        old_hash = self.citizen.password
        response = self.request_link(new_password1='Attacker!Password761', new_password2='Attacker!Password761', email='attacker@example.com')
        self.assertRedirects(response, reverse('admin_users'))
        self.citizen.refresh_from_db()
        self.assertEqual(self.citizen.password, old_hash)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ['resident@example.com'])
        reset_path = self.recovery_path()
        self.assertNotIn(reset_path, response.content.decode())
        self.assertNotIn('attacker@example.com', mail.outbox[0].to)
        entry = LogEntry.objects.get(object_id=str(self.citizen.pk))
        self.assertIn('ticket 42', entry.change_message)
        self.assertNotIn(reset_path, entry.change_message)

    def test_recovery_requires_reason_is_post_only_and_rate_limited(self):
        response = self.client.get(self.support_url())
        self.assertNotContains(response, 'new_password1')
        self.assertEqual(len(mail.outbox), 0)
        response = self.client.post(self.support_url(), {})
        self.assertTrue(response.context['form'].errors)
        self.request_link()
        self.request_link()
        self.assertEqual(len(mail.outbox), 1)

    def test_ineligible_accounts_receive_no_recovery_email(self):
        for changes in ({'email': ''}, {'email': 'resident@example.com', 'is_active': False}):
            User.objects.filter(pk=self.citizen.pk).update(**changes)
            self.request_link()
        self.assertEqual(len(mail.outbox), 0)

    def test_delivery_failure_preserves_password_and_allows_retry(self):
        with patch('reports.user_management.send_mail', side_effect=OSError('SMTP unavailable')):
            response = self.request_link()
        self.assertEqual(response.status_code, 302)
        self.citizen.refresh_from_db()
        self.assertTrue(self.citizen.check_password(self.password))
        self.request_link()
        self.assertEqual(len(mail.outbox), 1)

    def test_public_recovery_does_not_disclose_account_existence(self):
        self.client.logout()
        responses = [self.client.post(reverse('password_reset'), {'email': email}, follow=True)
            for email in ('resident@example.com', 'unknown@example.com')]
        # The language form gets a fresh masked CSRF token on each render.
        pages = [re.sub(rb'(name="csrfmiddlewaretoken" value=")[^"]+', rb'\1TOKEN', response.content)
                 for response in responses]
        self.assertEqual(pages[0], pages[1])
        self.assertEqual(len(mail.outbox), 1)

    def test_recovery_shows_an_unavailable_message_without_a_delivery_configuration(self):
        guest = Client()
        disabled_configs = (
            {'EMAIL_BACKEND': 'django.core.mail.backends.dummy.EmailBackend'},
            {'EMAIL_BACKEND': 'reports.email_backends.BrevoEmailBackend', 'BREVO_API_KEY': ''},
            {'EMAIL_BACKEND': 'reports.email_backends.BrevoEmailBackend', 'BREVO_API_KEY': 'test-key', 'DEFAULT_FROM_EMAIL': ''},
        )
        for config in disabled_configs:
            with self.subTest(config=config), override_settings(**config):
                url = reverse('password_reset')
                for response in (guest.get(url), guest.post(url, {'email': self.citizen.email}),
                                 guest.post(url, {'email': 'unknown@example.com'})):
                    self.assertContains(response, 'Email recovery is temporarily unavailable.', status_code=503)
                    self.assertNotContains(response, 'Check your email', status_code=503)

    @override_settings(EMAIL_BACKEND='django.core.mail.backends.dummy.EmailBackend')
    def test_admin_recovery_does_not_record_success_for_a_discarded_email(self):
        with patch('reports.user_management.send_mail') as send:
            response = self.request_link()
        self.assertRedirects(response, reverse('admin_users'), fetch_redirect_response=False)
        send.assert_not_called()
        self.assertFalse(LogEntry.objects.filter(object_id=str(self.citizen.pk)).exists())
        self.assertContains(self.client.get(response.url), 'The recovery email could not be sent.')

    @override_settings(
        EMAIL_BACKEND='reports.email_backends.BrevoEmailBackend',
        BREVO_API_KEY='test-key',
        DEFAULT_FROM_EMAIL='One Dumangas LGU <recovery@example.com>',
        EMAIL_TIMEOUT=5,
    )
    def test_public_recovery_passes_a_password_reset_link_to_brevo(self):
        with patch('reports.email_backends.HTTPSConnection') as connect:
            connection = connect.return_value
            connection.getresponse.return_value.__enter__.return_value.status = 201
            response = Client().post(reverse('password_reset'), {'email': self.citizen.email})

        self.assertRedirects(response, reverse('password_reset_done'))
        connect.assert_called_once_with('api.brevo.com', timeout=5)
        method, endpoint, body, headers = connection.request.call_args.args
        self.assertEqual((method, endpoint), ('POST', '/v3/smtp/email'))
        self.assertEqual(headers['api-key'], 'test-key')
        payload = json.loads(body)
        self.assertEqual(payload['sender'], {'email': 'recovery@example.com', 'name': 'One Dumangas LGU'})
        self.assertEqual(payload['to'], [{'email': self.citizen.email}])
        reset_url = re.search(r'https://portal\.example/password/reset/[^\s]+/', payload['textContent'])
        self.assertIsNotNone(reset_url)
        response = Client().get(reset_url.group().removeprefix('https://portal.example'), follow=True)
        self.assertTrue(response.context['validlink'])

    @override_settings(
        EMAIL_BACKEND='reports.email_backends.BrevoEmailBackend',
        BREVO_API_KEY='test-key',
        DEFAULT_FROM_EMAIL='recovery@example.com',
    )
    def test_brevo_rejection_does_not_record_delivery_and_permits_retry(self):
        with patch('reports.email_backends.HTTPSConnection') as connect:
            api_response = connect.return_value.getresponse.return_value.__enter__.return_value
            api_response.status = 401
            self.request_link()
            self.assertFalse(LogEntry.objects.filter(object_id=str(self.citizen.pk)).exists())
            api_response.status = 201
            self.request_link()

        self.assertTrue(LogEntry.objects.filter(
            object_id=str(self.citizen.pk), change_message__startswith='Sent password recovery email.',
        ).exists())

    def test_public_recovery_ip_limit_applies_across_accounts(self):
        self.client.logout()
        User.objects.bulk_create([User(username=f'recovery-{i}', email=f'recovery-{i}@example.com', password=self.citizen.password) for i in range(6)])
        for i in range(6):
            response = self.client.post(reverse('password_reset'), {'email': f'recovery-{i}@example.com'})
            self.assertRedirects(response, reverse('password_reset_done'))
        self.assertEqual(len(mail.outbox), 5)

    def test_citizen_can_complete_recovery_once_and_old_sessions_are_invalidated(self):
        resident_client = Client()
        resident_client.force_login(self.citizen)
        self.request_link()
        path = self.recovery_path()
        recovery_client = Client()
        response = recovery_client.get(path, follow=True)
        self.assertTrue(response.context['validlink'])
        confirmation_path = response.request['PATH_INFO']
        new_password = 'Private!NewPassword834'
        response = recovery_client.post(confirmation_path, {'new_password1': new_password, 'new_password2': new_password})
        self.assertRedirects(response, reverse('password_reset_complete'))
        self.citizen.refresh_from_db()
        self.assertTrue(self.citizen.check_password(new_password))
        self.assertFalse(self.citizen.check_password(self.password))
        self.assertEqual(resident_client.get(reverse('citizen_dashboard')).status_code, 302)
        self.assertFalse(Client().get(path, follow=True).context['validlink'])

    def test_expired_recovery_link_is_rejected(self):
        self.request_link()
        with patch.object(default_token_generator, '_now', return_value=datetime.now() + timedelta(hours=2)):
            response = Client().get(self.recovery_path(), follow=True)
        self.assertFalse(response.context['validlink'])

    def test_suspension_invalidates_outstanding_recovery_link(self):
        self.request_link()
        path = self.recovery_path()
        User.objects.filter(pk=self.citizen.pk).update(is_active=False)
        response = Client().get(path, follow=True)
        self.assertFalse(response.context['validlink'])

    def test_recovery_rejects_weak_or_mismatched_passwords(self):
        self.request_link()
        recovery_client = Client()
        response = recovery_client.get(self.recovery_path(), follow=True)
        path = response.request['PATH_INFO']
        for first, second in (('12345678', '12345678'), ('Private!NewPassword834', 'Mismatch!Password762')):
            response = recovery_client.post(path, {'new_password1': first, 'new_password2': second})
            self.assertTrue(response.context['form'].errors)
        self.citizen.refresh_from_db()
        self.assertTrue(self.citizen.check_password(self.password))

    def test_citizen_profile_is_self_only_and_requires_current_password(self):
        self.client.force_login(self.citizen)
        response = self.client.post(reverse('account_profile'), self.profile_data(first_name='Changed', current_password='wrong'))
        self.assertTrue(response.context['form'].errors)
        self.citizen.refresh_from_db()
        self.assertEqual(self.citizen.first_name, 'Private')
        response = self.client.post(reverse('account_profile'), self.profile_data(
            first_name='Changed', email='new-address@example.com', phone='09999999999',
            role='admin', is_staff='on', is_superuser='on', is_active='', user_id=self.admin.pk,
            receive_email_notifications='',
        ))
        self.assertRedirects(response, reverse('account_profile'))
        self.citizen.refresh_from_db()
        self.assertEqual(self.citizen.first_name, 'Changed')
        self.assertEqual(self.citizen.email, 'new-address@example.com')
        self.assertEqual(self.citizen.phone, '09999999999')
        self.assertFalse(self.citizen.receive_email_notifications)
        self.assertEqual(self.citizen.role, 'citizen')
        self.assertTrue(self.citizen.is_active)
        self.assertFalse(self.citizen.is_staff)
        self.assertFalse(self.citizen.is_superuser)
        self.assertFalse(self.citizen.has_perm('reports.change_user'))
        self.admin.refresh_from_db()
        self.assertEqual(self.admin.email, 'desk@example.com')
        self.assertNotIn(self.password, LogEntry.objects.get(object_id=str(self.citizen.pk)).change_message)

    def test_change_own_password_requires_old_password_and_preserves_current_session(self):
        self.client.force_login(self.citizen)
        data = {'old_password': 'wrong', 'new_password1': 'Private!NewPassword834', 'new_password2': 'Private!NewPassword834'}
        self.assertEqual(self.client.post(reverse('password_change'), data).status_code, 200)
        data['old_password'] = self.password
        self.assertRedirects(self.client.post(reverse('password_change'), data), reverse('account_profile'))
        self.assertEqual(self.client.get(reverse('citizen_dashboard')).status_code, 200)
        self.citizen.refresh_from_db()
        self.assertTrue(self.citizen.check_password(data['new_password1']))

    def test_profile_save_cannot_undo_a_concurrent_suspension(self):
        from .forms import ProfileForm
        original_clean = ProfileForm.clean_current_password

        def suspend_after_password_check(form):
            password = original_clean(form)
            User.objects.filter(pk=form.instance.pk).update(is_active=False)
            return password

        self.client.force_login(self.citizen)
        with patch.object(ProfileForm, 'clean_current_password', suspend_after_password_check):
            response = self.client.post(reverse('account_profile'), self.profile_data(first_name='Changed'))
        self.assertEqual(response.status_code, 302)
        self.citizen.refresh_from_db()
        self.assertEqual(self.citizen.first_name, 'Changed')
        self.assertFalse(self.citizen.is_active)

    def test_password_form_cannot_undo_a_concurrent_suspension(self):
        from .forms import RecoverySetPasswordForm
        form = RecoverySetPasswordForm(self.citizen, {
            'new_password1': 'Private!NewPassword834', 'new_password2': 'Private!NewPassword834',
        })
        self.assertTrue(form.is_valid())
        User.objects.filter(pk=self.citizen.pk).update(is_active=False)
        form.save()
        self.citizen.refresh_from_db()
        self.assertFalse(self.citizen.is_active)
        self.assertTrue(self.citizen.check_password('Private!NewPassword834'))

    def test_profile_and_recovery_are_discoverable(self):
        self.client.force_login(self.citizen)
        self.assertContains(self.client.get(reverse('citizen_dashboard')), reverse('account_profile'))
        self.client.logout()
        self.assertContains(self.client.get(reverse('login')), reverse('password_reset'))
        self.assertEqual(self.client.get(reverse('account_profile')).status_code, 302)
        self.assertEqual(self.client.get(reverse('password_change')).status_code, 302)

    def test_account_password_pages_use_custom_templates_instead_of_admin_templates(self):
        self.client.logout()
        response = self.client.get(reverse('password_reset'))
        self.assertTemplateUsed(response, 'reports/account/password_reset_form.html')
        self.assertContains(response, 'Recover your account')
        self.assertContains(response, 'reports/css/mobile.css')
        self.client.force_login(self.citizen)
        response = self.client.get(reverse('password_change'))
        self.assertTemplateUsed(response, 'reports/account/password_change_form.html')
        self.assertContains(response, 'Change my password')

    def test_login_and_profile_accept_passwords_with_intentional_whitespace(self):
        password = '  Private!SpacedPassword984  '
        self.citizen.set_password(password)
        self.citizen.save(update_fields=['password'])
        self.client.logout()
        self.assertRedirects(self.client.post(reverse('login'), {
            'username': self.citizen.username, 'password': password,
        }), reverse('citizen_dashboard'))
        self.assertRedirects(self.client.post(reverse('account_profile'), self.profile_data(
            current_password=password,
        )), reverse('account_profile'))

    @override_settings(PASSWORD_HASHERS=['django.contrib.auth.hashers.PBKDF2PasswordHasher'])
    def test_login_accepts_existing_django_5_0_password_hash_and_upgrades_it(self):
        from django.contrib.auth.hashers import PBKDF2PasswordHasher

        hasher = PBKDF2PasswordHasher()
        legacy_hash = hasher.encode(self.password, 'legacy-login-salt', iterations=720_000)
        self.citizen.password = legacy_hash
        self.citizen.save(update_fields=['password'])
        self.client.logout()

        response = self.client.post(reverse('login'), {
            'username': self.citizen.username, 'password': self.password,
        })

        self.assertRedirects(response, reverse('citizen_dashboard'))
        self.citizen.refresh_from_db()
        self.assertTrue(self.citizen.check_password(self.password))
        self.assertNotEqual(self.citizen.password, legacy_hash)
        self.assertEqual(hasher.decode(self.citizen.password)['iterations'], hasher.iterations)

    def test_login_returns_to_the_requested_page_and_preserves_its_query(self):
        destinations = (
            f'{reverse("citizen_my_reports")}?status=pending&category=flooding',
            reverse('account_profile'),
        )
        for destination in destinations:
            with self.subTest(destination=destination):
                client = Client()
                response = client.get(destination)
                self.assertEqual(response.status_code, 302)
                login_url = urlsplit(response.url)
                self.assertEqual(login_url.path, reverse('login'))
                self.assertEqual(parse_qs(login_url.query)['next'], [destination])

                rejected = client.post(response.url, {
                    'username': self.citizen.username, 'password': 'Wrong password', 'next': destination,
                })
                self.assertContains(rejected, 'name="next"')
                self.assertEqual(rejected.context['next_url'], destination)

                accepted = client.post(reverse('login'), {
                    'username': self.citizen.username, 'password': self.password, 'next': destination,
                })
                self.assertRedirects(accepted, destination)

    def test_login_rejects_external_return_urls(self):
        for next_url in ('https://other.example/report/', '//other.example/report/'):
            with self.subTest(next_url=next_url):
                response = Client().post(reverse('login'), {
                    'username': self.citizen.username, 'password': self.password, 'next': next_url,
                })
                self.assertRedirects(response, reverse('citizen_dashboard'))

    def test_returning_to_a_page_after_sign_in_keeps_role_permissions(self):
        client = Client()
        destination = reverse('admin_all_reports')
        response = client.post(reverse('login'), {
            'username': self.citizen.username, 'password': self.password, 'next': destination,
        })
        self.assertRedirects(response, destination, fetch_redirect_response=False)
        self.assertRedirects(client.get(destination), reverse('citizen_dashboard'))

    def test_logout_forms_require_post_with_csrf_for_each_portal(self):
        accounts = (
            (self.citizen, 'citizen_dashboard'),
            (self.official, 'brgy_dashboard'),
            (self.admin, 'admin_dashboard'),
            (self.mayor, 'mayor_dashboard'),
        )
        logout_url = reverse('logout')
        profile_url = reverse('account_profile')
        for account, dashboard in accounts:
            with self.subTest(role=account.role):
                client = Client(enforce_csrf_checks=True)
                client.force_login(account)
                page = client.get(reverse(dashboard))
                forms = re.findall(
                    rf'<form class="logout-form" method="post" action="{re.escape(logout_url)}">(.*?)</form>',
                    page.content.decode(), re.DOTALL,
                )
                self.assertEqual(len(forms), 2)
                for form in forms:
                    self.assertIn('name="csrfmiddlewaretoken"', form)
                    self.assertIn('<button type="submit"', form)

                self.assertEqual(client.get(logout_url).status_code, 405)
                self.assertEqual(client.head(logout_url).status_code, 405)
                self.assertEqual(client.post(logout_url).status_code, 403)
                self.assertEqual(client.get(profile_url).status_code, 200)

                response = client.post(logout_url, {'csrfmiddlewaretoken': client.cookies['csrftoken'].value})
                self.assertRedirects(response, reverse('landing'))
                self.assertEqual(client.get(profile_url).status_code, 302)

    def test_login_errors_are_shown_inside_the_form(self):
        self.client.logout()
        response = self.client.post(reverse('login'), {
            'username': self.citizen.username, 'password': 'Incorrect!Password943',
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'access-error-summary')
        self.assertContains(response, 'Invalid username or password.')
        self.assertTrue(response.context['form'].non_field_errors())
        self.assertFalse(response.wsgi_request.user.is_authenticated)

    def test_login_starts_a_shared_cooldown_after_five_failures(self):
        client = Client()
        url = reverse('login')
        credentials = {'username': self.citizen.username, 'password': self.password}
        incorrect = {**credentials, 'password': 'Incorrect!Password943'}
        now = timezone.now()
        with patch('reports.login_attempts.timezone.now', return_value=now):
            for _ in range(4):
                self.assertEqual(client.post(url, incorrect).status_code, 200)
            response = client.post(url, incorrect)
        self.assertContains(response, 'Try again in 30 seconds.', status_code=429)
        self.assertEqual(response['Retry-After'], '30')

        with patch('reports.login_attempts.timezone.now', return_value=now + timedelta(seconds=12)):
            with patch('reports.login_attempts.authenticate') as authenticate:
                response = Client().post(url, credentials)
            authenticate.assert_not_called()
        self.assertContains(response, 'Try again in 18 seconds.', status_code=429)
        self.assertEqual(response['Retry-After'], '18')

        with patch('reports.login_attempts.timezone.now', return_value=now + timedelta(seconds=30)):
            response = client.post(url, credentials)
        self.assertRedirects(response, reverse('citizen_dashboard'))
        self.assertFalse(LoginAttempt.objects.exists())

    def test_successful_login_clears_previous_failures(self):
        url = reverse('login')
        client = Client()
        incorrect = {'username': self.citizen.username, 'password': 'Incorrect!Password943'}
        for _ in range(4):
            self.assertEqual(client.post(url, incorrect).status_code, 200)
        self.assertRedirects(
            client.post(url, {**incorrect, 'password': self.password}),
            reverse('citizen_dashboard'),
        )
        for _ in range(4):
            self.assertEqual(Client().post(url, incorrect).status_code, 200)

    def test_login_failures_expire_and_each_username_has_its_own_counter(self):
        client = Client()
        url = reverse('login')
        now = timezone.now()
        incorrect = {'username': 'unknown-username', 'password': 'Incorrect!Password943'}
        with patch('reports.login_attempts.timezone.now', return_value=now):
            for _ in range(4):
                self.assertEqual(client.post(url, incorrect).status_code, 200)
            response = Client().post(url, {'username': self.citizen.username, 'password': self.password})
            self.assertRedirects(response, reverse('citizen_dashboard'))

        with patch('reports.login_attempts.timezone.now', return_value=now + timedelta(minutes=5)):
            self.assertEqual(client.post(url, incorrect).status_code, 200)
        self.assertEqual(LoginAttempt.objects.get().failures, 1)

    def test_registration_displays_phone_and_password_errors(self):
        self.client.logout()
        response = self.client.post(reverse('register'), self.account_data(
            phone='1' * 21, password2='Different!Password943',
        ))
        self.assertEqual(response.status_code, 200)
        self.assertIn('phone', response.context['form'].errors)
        self.assertIn('password2', response.context['form'].errors)
        self.assertContains(response, 'access-error')
        self.assertContains(response, 'Password requirements')
        self.assertFalse(User.objects.filter(username='new-account').exists())

    def test_activity_scopes_account_entries_and_keeps_report_history(self):
        LogEntry.objects.create(
            user=self.manager,
            content_type=ContentType.objects.get_for_model(self.citizen),
            object_id=str(self.citizen.pk),
            object_repr=str(self.citizen),
            action_flag=CHANGE,
            change_message='Restricted account administration detail.',
        )
        self.request_link()
        response = self.client.get(reverse('admin_activity'))
        self.assertContains(response, 'Sent password recovery email.')
        self.assertNotContains(response, 'Restricted account administration detail.')
        self.client.force_login(self.manager)
        self.assertContains(self.client.get(reverse('admin_activity')), 'Restricted account administration detail.')
        report = Report.objects.create(title='Road concern', description='Road damage.', category='infrastructure')
        AdminAction.objects.create(report=report, actor=self.admin, action_type='status_update', note='Work assigned.')
        self.assertContains(self.client.get(reverse('admin_activity'), {'kind': 'reports'}), 'Work assigned.')

    def test_pagination_preserves_filters(self):
        User.objects.bulk_create([User(username=f'list-{i}', role='admin') for i in range(30)])
        response = self.client.get(reverse('admin_users'), {'role': 'admin', 'page': 2})
        self.assertEqual(response.context['page_obj'].number, 2)
        self.assertContains(response, 'role=admin&amp;page=1')

    def test_state_changes_require_csrf_and_get_requests_are_safe(self):
        before = User.objects.count()
        self.client.force_login(self.manager)
        for name, args in [('admin_user_create', []), ('admin_user_edit', [self.official.pk]), ('admin_user_password', [self.citizen.pk]), ('admin_user_status', [self.citizen.pk])]:
            self.assertEqual(self.client.get(reverse(name, args=args)).status_code, 200)
        self.assertEqual(User.objects.count(), before)
        self.citizen.refresh_from_db()
        self.assertTrue(self.citizen.is_active)
        self.assertTrue(self.citizen.check_password(self.password))
        self.assertEqual(len(mail.outbox), 0)
        csrf_client = Client(enforce_csrf_checks=True)
        csrf_client.force_login(self.manager)
        for name, args in [('admin_user_create', []), ('admin_user_edit', [self.official.pk]), ('admin_user_password', [self.citizen.pk]), ('admin_user_status', [self.citizen.pk]), ('account_profile', []), ('password_change', []), ('password_reset', [])]:
            self.assertEqual(csrf_client.post(reverse(name, args=args), {}).status_code, 403)

    def test_public_registration_cannot_assign_administrative_privileges(self):
        self.client.logout()
        response = self.client.post(reverse('register'), self.account_data(role='admin', is_staff='on', is_superuser='on'))
        self.assertEqual(response.status_code, 302)
        account = User.objects.get(username='new-account')
        self.assertEqual(account.role, 'citizen')
        self.assertFalse(account.is_staff)
        self.assertFalse(account.is_superuser)

    def test_designation_command_grants_and_revokes_only_staff_management(self):
        output = StringIO()
        call_command('grant_account_management', username=self.admin.username, stdout=output)
        actor = User.objects.get(pk=self.admin.pk)
        self.assertTrue(actor.has_perm('reports.change_user'))
        self.assertFalse(actor.is_staff)
        self.assertFalse(actor.is_superuser)
        call_command('grant_account_management', username=self.admin.username, revoke=True, stdout=output)
        self.assertFalse(User.objects.get(pk=self.admin.pk).has_perm('reports.change_user'))
        with self.assertRaises(CommandError):
            call_command('grant_account_management', username=self.citizen.username)

    def test_initial_admin_command_does_not_implicitly_grant_staff_management(self):
        output = StringIO()
        with patch('reports.management.commands.create_lgu_admin.getpass', side_effect=[self.password, self.password]):
            call_command('create_lgu_admin', username='initial-desk', email='initial@example.com', stdout=output)
        account = User.objects.get(username='initial-desk')
        self.assertEqual(account.role, 'admin')
        self.assertTrue(account.check_password(self.password))
        self.assertFalse(account.has_perm('reports.change_user'))
        self.assertFalse(account.is_staff)
        with patch('reports.management.commands.create_lgu_admin.getpass', return_value=self.password):
            with self.assertRaises(CommandError):
                call_command('create_lgu_admin', username='initial-desk', email='replacement@example.com')

    def test_maintenance_interface_cannot_bypass_citizen_privacy_or_set_passwords(self):
        from django.core.exceptions import PermissionDenied
        user_admin = django_admin.site._registry[User]
        request = RequestFactory().get('/django-admin/')
        request.user = self.owner
        self.assertFalse(user_admin.has_change_permission(request, self.citizen))
        self.assertFalse(user_admin.has_view_permission(request, self.citizen))
        self.assertNotIn(self.citizen, user_admin.get_queryset(request))
        self.assertIn('is_active', user_admin.get_readonly_fields(request, self.official))
        with self.assertRaises(PermissionDenied):
            user_admin.user_change_password(request, str(self.official.pk))


class MaintenanceInterfaceRoutingTests(SimpleTestCase):
    def test_maintenance_url_can_be_disabled_without_breaking_custom_admin(self):
        from onedumangas import urls
        try:
            for enabled in (False, True):
                with override_settings(ENABLE_DJANGO_ADMIN=enabled):
                    reload(urls)
                    clear_url_caches()
                    self.assertEqual(resolve('/admin-lgu/users/').url_name, 'admin_users')
                    if enabled:
                        self.assertEqual(resolve('/django-admin/').view_name, 'admin:index')
                    else:
                        with self.assertRaises(Resolver404):
                            resolve('/django-admin/')
        finally:
            reload(urls)
            clear_url_caches()
