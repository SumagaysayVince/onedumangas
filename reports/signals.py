from functools import partial

from django.db import transaction
from django.db.models.signals import post_delete, post_save, pre_delete, pre_save
from django.dispatch import receiver

from .models import Announcement, Report
from .report_notifications import deliver_report_notifications, queue_report_notifications
from .report_priorities import refresh_report_priorities
from .resolution_workflow import sync_project_publication


@receiver(post_save, sender=Announcement, dispatch_uid='sync_project_publication')
def project_publication_saved(sender, instance, raw=False, update_fields=None, **kwargs):
    if not raw and (update_fields is None or {'is_published', 'source_resolution'} & set(update_fields)):
        sync_project_publication(instance)


@receiver(pre_delete, sender=Announcement, dispatch_uid='sync_removed_project_publication')
def project_publication_removed(sender, instance, **kwargs):
    sync_project_publication(instance, removed=True)


@receiver(pre_save, sender=Report, dispatch_uid='remember_report_priority_group')
def remember_report_priority_group(sender, instance, raw=False, using='default', **kwargs):
    if raw:
        return
    instance._previous_priority_group = (
        sender.objects.using(using).filter(pk=instance.pk).values_list('category', 'barangay').first()
        if instance.pk else None
    )


@receiver(post_save, sender=Report, dispatch_uid='refresh_related_report_priorities')
def refresh_related_report_priorities(sender, instance, raw=False, using='default', **kwargs):
    if raw:
        return
    # Read persisted values because save(update_fields=...) may exclude a field
    # that has also been changed on the in-memory instance.
    current = sender.objects.using(using).filter(pk=instance.pk).values_list('category', 'barangay').first()
    groups = [
        group for group in (getattr(instance, '_previous_priority_group', None), current)
        if group is not None
    ]
    transaction.on_commit(
        partial(refresh_report_priorities, groups=groups, using=using), using=using, robust=True,
    )


@receiver(post_delete, sender=Report, dispatch_uid='refresh_priorities_after_report_deletion')
def refresh_priorities_after_report_deletion(sender, instance, using='default', **kwargs):
    transaction.on_commit(
        partial(refresh_report_priorities, groups=[(instance.category, instance.barangay)], using=using),
        using=using, robust=True,
    )


@receiver(post_save, sender=Report, dispatch_uid='queue_new_report_notifications')
def queue_new_report_notifications(sender, instance, created, raw=False, **kwargs):
    if raw or not created or instance.status != 'pending':
        return
    notification_ids = queue_report_notifications(instance)
    transaction.on_commit(lambda: deliver_report_notifications(notification_ids), robust=True)
