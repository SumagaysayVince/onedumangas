from datetime import timedelta
import json
import time

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import DatabaseError, close_old_connections
from django.utils import timezone

from reports.models import Report, ReportNotification
from reports.report_notifications import process_report_notifications
from reports.report_priorities import refresh_report_priorities


class Command(BaseCommand):
    help = 'Refresh active report priorities, queue staff reminders, and deliver queued staff emails.'
    requires_migrations_checks = True

    def add_arguments(self, parser):
        parser.add_argument('--dry-run', action='store_true', help='Show counts without creating alerts or sending email.')
        parser.add_argument('--batch-size', type=int, default=500, help='Maximum queued emails processed per run.')
        parser.add_argument('--watch', action='store_true', help='Keep running locally until Ctrl+C.')
        parser.add_argument('--interval', type=int, default=900, help='Seconds between runs in watch mode (default: 900).')

    def handle(self, *args, **options):
        if options['batch_size'] <= 0 or options['interval'] <= 0:
            raise CommandError('Batch size and interval must be positive.')
        if options['dry_run']:
            now = timezone.now()
            pending = Report.objects.filter(status='pending')
            self.stdout.write(json.dumps({
                'pending_reports': pending.count(),
                'at_reminder_age': pending.filter(created_at__lte=now - timedelta(
                    hours=settings.REPORT_PENDING_REMINDER_HOURS)).count(),
                'at_escalation_age': pending.filter(created_at__lte=now - timedelta(
                    hours=settings.REPORT_PENDING_ESCALATION_HOURS)).count(),
                'queued_emails': ReportNotification.objects.filter(email_status='pending').count(),
            }))
            return
        try:
            while True:
                close_old_connections()
                try:
                    priorities_updated = refresh_report_priorities()
                    result = process_report_notifications(batch_size=options['batch_size'])
                    result['priorities_updated'] = priorities_updated
                except DatabaseError:
                    if not options['watch']:
                        raise CommandError('Database unavailable. Check the connection and apply migrations before retrying.') from None
                    self.stderr.write('Database unavailable; queued notifications will be retried on the next run.')
                else:
                    self.stdout.write(json.dumps(result))
                if not options['watch']:
                    break
                time.sleep(options['interval'])
        except KeyboardInterrupt:
            self.stdout.write('Report notification worker stopped.')
