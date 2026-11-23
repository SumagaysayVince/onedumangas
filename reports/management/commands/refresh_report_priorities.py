import json
import time

from django.core.management.base import BaseCommand, CommandError
from django.db import DatabaseError, close_old_connections

from reports.report_priorities import refresh_report_priorities, stale_report_priorities


class Command(BaseCommand):
    help = 'Refresh active report priorities without changing statuses, timestamps, or sending email.'
    requires_migrations_checks = True

    def add_arguments(self, parser):
        parser.add_argument('--dry-run', action='store_true', help='Count priorities needing refresh without changing data.')
        parser.add_argument('--watch', action='store_true', help='Refresh every 15 minutes until Ctrl+C.')
        parser.add_argument('--interval', type=int, default=900, help='Seconds between runs in watch mode (default: 900).')

    def handle(self, *args, **options):
        if options['interval'] <= 0:
            raise CommandError('Interval must be positive.')
        try:
            while True:
                close_old_connections()
                try:
                    result = (
                        {'priorities_due': stale_report_priorities().count()}
                        if options['dry_run'] else {'priorities_updated': refresh_report_priorities()}
                    )
                except DatabaseError:
                    if not options['watch']:
                        raise CommandError('Database unavailable. Check the connection and apply migrations before retrying.') from None
                    self.stderr.write('Database unavailable; priorities will be refreshed on the next run.')
                else:
                    self.stdout.write(json.dumps(result))
                if not options['watch']:
                    break
                time.sleep(options['interval'])
        except KeyboardInterrupt:
            self.stdout.write('Report priority worker stopped.')
