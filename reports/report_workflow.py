"""Report workflow rules and signed versions for staff review forms."""
from hashlib import sha256
import json

from django.core import signing


ADMIN_NEXT_STATUS = {'forwarded': 'ongoing', 'ongoing': 'resolved'}
REPORT_VERSION_SALT = 'reports.staff-report-version'


class ReportChanged(Exception):
    pass


def _report_version_state(report):
    # Timestamps can repeat during rapid saves. Compare persisted content too,
    # excluding automatic priority refreshes that do not change review details.
    content = {
        field.attname: field.value_to_string(report)
        for field in report._meta.concrete_fields
        if field.name not in ('priority_score', 'priority_level')
    }
    return {
        'report': report.pk,
        'status': report.status,
        'updated_at': report.updated_at.isoformat(),
        'content_hash': sha256(json.dumps(content, sort_keys=True).encode('utf-8')).hexdigest(),
    }


def report_version(report):
    return signing.dumps(_report_version_state(report), salt=REPORT_VERSION_SALT)


def check_report_version(report, token):
    try:
        previous = signing.loads(token or '', salt=REPORT_VERSION_SALT)
    except signing.BadSignature:
        raise ReportChanged from None
    if previous != _report_version_state(report):
        raise ReportChanged
