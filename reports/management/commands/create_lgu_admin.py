from getpass import getpass

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from reports.forms import AdminUserCreateForm
from reports.user_management import log_user_change


class Command(BaseCommand):
    help = 'Create an LGU Admin for the custom dashboard without using the maintenance interface.'

    def add_arguments(self, parser):
        parser.add_argument('--username', required=True)
        parser.add_argument('--email', required=True)

    def handle(self, *args, **options):
        try:
            password1 = getpass('Password: ')
            password2 = getpass('Password (again): ')
        except (EOFError, KeyboardInterrupt):
            raise CommandError('Account creation cancelled.')
        form = AdminUserCreateForm(data={
            'username': options['username'],
            'email': options['email'],
            'role': 'admin',
            'is_active': True,
            'receive_email_notifications': True,
            'password1': password1,
            'password2': password2,
        })
        if not form.is_valid():
            errors = '; '.join(f'{field}: {", ".join(messages)}' for field, messages in form.errors.items())
            raise CommandError(errors)
        with transaction.atomic():
            account = form.save()
            log_user_change(account, account, 'Created initial LGU Admin account.', created=True)
        self.stdout.write(self.style.SUCCESS(f'LGU Admin "{account.username}" created. Sign in at /login/.'))
