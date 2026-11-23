"""Version checks, saved review history, and project publication stages."""
from hashlib import sha256
import json

from django.core import signing
from django.db import transaction

from .models import BarangayResolution, ResolutionActivity


VERSION_SALT = 'reports.resolution-review-version'
PROJECT_FIELDS = (
    'project_name', 'project_barangay', 'project_location', 'project_description',
    'estimated_budget', 'target_start_date', 'target_completion_date',
    'funding_status_remarks', 'forwarded_to_mpdo_at',
)


class ResolutionChanged(Exception):
    pass


def resolution_snapshot(resolution):
    return {
        field.name: None if field.value_from_object(resolution) is None else field.value_to_string(resolution)
        for field in resolution._meta.concrete_fields
    }


def _version_state(resolution):
    state = resolution_snapshot(resolution)
    state['report'] = {
        field.name: None if field.value_from_object(resolution.report) is None else field.value_to_string(resolution.report)
        for field in resolution.report._meta.concrete_fields
        if field.name not in ('priority_score', 'priority_level')
    }
    return sha256(json.dumps(state, sort_keys=True).encode('utf-8')).hexdigest()


def resolution_version(resolution):
    return signing.dumps({'resolution': resolution.pk, 'state': _version_state(resolution)}, salt=VERSION_SALT)


def check_resolution_version(resolution, token):
    try:
        previous = signing.loads(token or '', salt=VERSION_SALT)
    except signing.BadSignature:
        raise ResolutionChanged from None
    if previous != {'resolution': resolution.pk, 'state': _version_state(resolution)}:
        raise ResolutionChanged


def record_resolution_activity(resolution, actor, event_type, previous_status='', remarks='', publication=None):
    snapshot = resolution_snapshot(resolution)
    if publication:
        snapshot['publication'] = {'id': publication.pk, 'title': publication.title}
    return ResolutionActivity.objects.create(
        resolution=resolution, actor=actor, actor_name=actor.username if actor else 'System',
        event_type=event_type, previous_status=previous_status, new_status=resolution.status,
        revision=resolution.revision, remarks=remarks or '', snapshot=snapshot,
    )


def sync_project_publication(announcement, *, removed=False):
    """Keep a linked resolution's posting stage and history in the same transaction."""
    if not announcement.source_resolution_id:
        return
    with transaction.atomic():
        resolution = BarangayResolution.objects.select_for_update().get(pk=announcement.source_resolution_id)
        if resolution.status not in ('forwarded_mpdo', 'approved'):
            return
        published = announcement.is_published and not removed
        target = 'approved' if published else 'forwarded_mpdo'
        if resolution.status == target:
            return
        previous = resolution.status
        resolution.status = target
        resolution.save(update_fields=['status', 'updated_at'])
        record_resolution_activity(
            resolution, getattr(announcement, '_resolution_actor', None),
            'project_posted' if published else 'project_unpublished', previous,
            'Project post removed.' if removed else '', publication=announcement,
        )
