from django.conf import settings
from django.core.checks import Error, register


@register()
def check_report_notification_settings(app_configs, **kwargs):
    if not (0 < settings.REPORT_PENDING_REMINDER_HOURS < settings.REPORT_PENDING_ESCALATION_HOURS):
        return [Error('Report reminder hours must be positive and less than escalation hours.', id='reports.E001')]
    if settings.REPORT_NOTIFICATION_RETRY_MINUTES <= 0:
        return [Error('Report notification retry minutes must be positive.', id='reports.E002')]
    return []
