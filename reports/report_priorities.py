"""Refresh derived priorities without saving reports or changing their history."""
from datetime import timedelta

from django.db.models import Case, CharField, Count, F, IntegerField, OuterRef, Q, Subquery, Value, When
from django.db.models.functions import Coalesce, Least
from django.utils import timezone

from .models import Report


ACTIVE_STATUSES = ('pending', 'forwarded', 'ongoing')


def stale_report_priorities(*, now=None, groups=None, using='default'):
    """Return active reports whose stored priority differs from the current formula."""
    now = now or timezone.now()
    reports = Report.objects.using(using).filter(status__in=ACTIVE_STATUSES).order_by()
    if groups is not None:
        group_filter = Q(pk__in=[])
        for category, barangay in set(groups):
            if barangay:
                group_filter |= Q(category=category, barangay__iexact=barangay)
            else:
                group_filter |= Q(
                    Q(barangay__isnull=True) | Q(barangay=''), category=category,
                )
        reports = reports.filter(group_filter)

    # Match Report.similar_report_count(): same category and case-insensitive
    # barangay, excluding this report and rejected reports. Resolved peers count.
    similar = (
        Report.objects.using(using)
        .filter(category=OuterRef('category'), barangay__iexact=OuterRef('barangay'))
        .exclude(status='rejected').exclude(pk=OuterRef('pk')).order_by()
        .values('category').annotate(total=Count('pk')).values('total')
    )
    frequency = Case(
        When(Q(barangay__isnull=True) | Q(barangay=''), then=Value(0)),
        default=Least(Value(5), Coalesce(Subquery(similar, output_field=IntegerField()), Value(0))),
        output_field=IntegerField(),
    )
    category_weight = Case(
        *[When(category=category, then=Value(weight)) for category, weight in Report.CATEGORY_WEIGHTS.items()],
        default=Value(2), output_field=IntegerField(),
    )
    time_factor = Case(
        *[When(created_at__lte=now - timedelta(days=3 * factor), then=Value(factor))
          for factor in range(5, 0, -1)],
        default=Value(0), output_field=IntegerField(),
    )
    reports = reports.alias(
        current_priority_score=(2 * category_weight) + frequency + time_factor
        + (2 * Coalesce('location_impact', Value(0), output_field=IntegerField())),
    ).alias(
        current_priority_level=Case(
            When(current_priority_score__gte=15, then=Value('critical')),
            When(current_priority_score__gte=11, then=Value('high')),
            When(current_priority_score__gte=7, then=Value('medium')),
            default=Value('low'), output_field=CharField(),
        ),
    )
    return reports.exclude(
        priority_score=F('current_priority_score'), priority_level=F('current_priority_level'),
    )


def refresh_report_priorities(*, now=None, groups=None, using='default'):
    # A database expression evaluates current inputs in the update itself. It
    # never writes a stale Python copy of a report, or calls notification signals.
    return stale_report_priorities(now=now, groups=groups, using=using).update(
        priority_score=F('current_priority_score'), priority_level=F('current_priority_level'),
    )
