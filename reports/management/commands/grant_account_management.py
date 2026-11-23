from django.contrib.auth.models import Permission
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from reports.models import User
from reports.user_management import log_user_change


class Command(BaseCommand):
    help = 'Grant or revoke staff account support and full account audit access for an existing LGU Admin.'

    def add_arguments(self, parser):
        parser.add_argument('--username', required=True)
        parser.add_argument('--revoke', action='store_true')

    def handle(self, *args, **options):
        try:
            account = User.objects.get(username=options['username'], role='admin', is_active=True)
        except User.DoesNotExist:
            raise CommandError('Choose an existing active LGU Admin account.')
        permission = Permission.objects.get(content_type__app_label='reports', content_type__model='user', codename='change_user')
        with transaction.atomic():
            if options['revoke']:
                account.user_permissions.remove(permission)
                action = 'Revoked'
            else:
                account.user_permissions.add(permission)
                action = 'Granted'
            log_user_change(account, account, f'{action} staff account support and audit permission through the local management command.')
        self.stdout.write(self.style.SUCCESS(f'{action} staff account support and audit access for "{account.username}".'))
        if options['revoke'] and (account.is_superuser or account.groups.filter(permissions=permission).exists()):
            self.stdout.write(self.style.WARNING('This account still has access through superuser status or a group permission.'))
