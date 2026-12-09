from django.utils.translation import gettext_lazy as _
from django.db import models
from django.db.models.functions import Lower, Trim
from django.contrib.auth.models import AbstractUser
from django.utils import timezone


ACCOUNT_EMAIL_IN_USE = _('This email address is already in use.')
ACCOUNT_EMAIL_CONSTRAINT = 'reports_user_unique_email'


class User(AbstractUser):
    ROLE_CHOICES = [
        ('citizen',  _('Citizen')),
        ('barangay', _('Barangay Official')),
        ('admin',    _('LGU Admin')),
        ('mayor',    _('Office of the Mayor')),
    ]
    role      = models.CharField(max_length=20, choices=ROLE_CHOICES, default='citizen')
    barangay  = models.CharField(max_length=100, blank=True, null=True)
    phone     = models.CharField(max_length=20, blank=True, null=True)
    receive_email_notifications = models.BooleanField(default=True)

    class Meta(AbstractUser.Meta):
        indexes = [models.Index(Lower(Trim('email')), name='reports_user_email_lookup')]

    def is_citizen(self):   return self.role == 'citizen'
    def is_barangay(self):  return self.role == 'barangay'
    def is_lgu_admin(self): return self.role == 'admin'
    def is_mayor(self):     return self.role == 'mayor'

    def __str__(self):
        return f'{self.username} ({self.role})'


class LoginAttempt(models.Model):
    key = models.CharField(max_length=64, primary_key=True)
    failures = models.PositiveSmallIntegerField(default=0)
    expires_at = models.DateTimeField(db_index=True)


class Announcement(models.Model):
    MUNICIPALITY_WIDE = 'Municipality-wide'
    PROJECT_STATUS_CHOICES = [
        ('Planned', _('Planned')),
        ('Ongoing', _('Ongoing')),
        ('Completed', _('Completed')),
    ]

    source_resolution = models.OneToOneField(
        'BarangayResolution', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='project_post', editable=False,
    )
    POST_TYPE_CHOICES = [
        ('program', _('Program')),
        ('event', _('Event')),
        ('project', _('Development Project')),
    ]

    title      = models.CharField(max_length=255)
    content    = models.TextField()
    image      = models.ImageField(upload_to='announcements/images/', blank=True, null=True)
    post_type  = models.CharField(max_length=30, choices=POST_TYPE_CHOICES, default='program')
    concerned_barangay = models.CharField(max_length=100, blank=True, null=True)
    location  = models.CharField(max_length=255, blank=True, null=True)
    schedule_date = models.DateField(blank=True, null=True)
    target_beneficiaries = models.TextField(blank=True, null=True)
    requirements = models.TextField(blank=True, null=True)
    contact_person = models.CharField(max_length=255, blank=True, null=True)
    start_time = models.TimeField(blank=True, null=True)
    end_time = models.TimeField(blank=True, null=True)
    organizer = models.CharField(max_length=255, blank=True, null=True)
    project_budget = models.DecimalField(max_digits=12, decimal_places=2, blank=True, null=True)
    target_completion_date = models.DateField(blank=True, null=True)
    municipal_status = models.CharField(max_length=100, blank=True, null=True)
    funding_status_remarks = models.TextField(blank=True, null=True)
    created_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, related_name='announcements')
    is_active  = models.BooleanField(default=True)
    is_published = models.BooleanField(default=True)
    email_notification_sent = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']

    @property
    def coverage_display(self):
        return _('Municipality-wide') if self.concerned_barangay == self.MUNICIPALITY_WIDE else self.concerned_barangay

    @property
    def project_status_display(self):
        return dict(self.PROJECT_STATUS_CHOICES).get(self.municipal_status, self.municipal_status)

    def __str__(self):
        return self.title


class Report(models.Model):
    CATEGORY_CHOICES = [
        ('flooding',        _('Flood Control & Drainage Development')),
        ('infrastructure',  _('Roads, Bridges & Transport Infrastructure')),
        ('environmental',   _('Environmental Management & Coastal Protection')),
        ('public_facility', _('Public Buildings & Service Facilities Development')),
        ('development',     _('Municipal Development Project Implementation')),
    ]
    # Retain retired values for existing reports; submission forms use only active choices.
    LEGACY_CATEGORY_CHOICES = [
        ('safety', _('Public Safety Structural Concerns (previous category)')),
    ]
    ALL_CATEGORY_CHOICES = CATEGORY_CHOICES + LEGACY_CATEGORY_CHOICES
    CATEGORY_DESCRIPTIONS = {
        'flooding': _(
            'Long-term flooding problems requiring municipal drainage improvements, '
            'flood-control structures, or major rehabilitation.'
        ),
        'infrastructure': _(
            'Deterioration or structural problems involving roads, bridges, and '
            'transportation infrastructure requiring municipal intervention.'
        ),
        'environmental': _(
            'Significant environmental concerns involving coastal erosion, damaged '
            'seawalls, waterways, and environmental protection infrastructure.'
        ),
        'public_facility': _(
            'Major structural deterioration, rehabilitation, or development needs '
            'involving municipal public buildings and essential service facilities.'
        ),
        'development': _(
            'Concerns involving delayed, incomplete, abandoned, or improperly '
            'implemented municipal development projects.'
        ),
    }

    @classmethod
    def category_guide(cls):
        icons = {
            'flooding': 'ti-ripple',
            'infrastructure': 'ti-road',
            'environmental': 'ti-leaf',
            'public_facility': 'ti-building',
            'development': 'ti-clipboard-check',
        }
        return [
            {'code': code, 'label': label, 'description': cls.CATEGORY_DESCRIPTIONS[code],
             'icon': icons[code]}
            for code, label in cls.CATEGORY_CHOICES
        ]
    STATUS_CHOICES = [
        ('pending',   _('Pending')),
        ('forwarded', _('Forwarded to LGU')),
        ('ongoing',   _('Ongoing')),
        ('resolved',  _('Resolved')),
        ('rejected',  _('Rejected')),
    ]
    PRIORITY_CHOICES = [
        ('low',      _('Low')),
        ('medium',   _('Medium')),
        ('high',     _('High')),
        ('critical', _('Critical')),
    ]
    AREA_CHOICES = [
        ('normal',   'Normal Area'),
        ('critical', 'High-density / Critical Area'),
    ]
    LOCATION_IMPACT_CHOICES = [
        (1, _('Low Impact (1)')),
        (2, _('Moderate Impact (2)')),
        (3, _('High Impact (3)')),
    ]

    # ── Relations ────────────────────────────────────────────────────────────
    citizen      = models.ForeignKey(User, on_delete=models.CASCADE, related_name='reports',
                                     null=True, blank=True)
    validated_by = models.ForeignKey(User, on_delete=models.SET_NULL,
                                     null=True, blank=True, related_name='validated_reports')
    validated_by_name = models.CharField('validator name', max_length=150, blank=True)

    # ── Core fields ──────────────────────────────────────────────────────────
    title       = models.CharField(max_length=255)
    description = models.TextField()
    category    = models.CharField(max_length=30, choices=ALL_CATEGORY_CHOICES)
    status      = models.CharField(max_length=20, choices=STATUS_CHOICES, default='pending')
    area_type   = models.CharField(max_length=20, choices=AREA_CHOICES, default='normal')
    photo       = models.ImageField(upload_to='reports/photos/', blank=True, null=True)

    # ── Location ─────────────────────────────────────────────────────────────
    latitude      = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    longitude     = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    location_name = models.CharField(max_length=255, blank=True, null=True)
    barangay      = models.CharField(max_length=100, blank=True, null=True)

    # ── Priority (also refreshed automatically for active reports) ──────────
    priority_score = models.IntegerField(default=0)
    priority_level = models.CharField(max_length=10, choices=PRIORITY_CHOICES, default='low')
    location_impact = models.PositiveSmallIntegerField(
        choices=LOCATION_IMPACT_CHOICES,
        blank=True,
        null=True,
    )

    # ── Notes ────────────────────────────────────────────────────────────────
    brgy_note        = models.TextField(blank=True, null=True)
    brgy_validation_photo = models.ImageField(
        upload_to='reports/barangay_validation/',
        blank=True,
        null=True,
    )
    rejection_reason = models.TextField(blank=True, null=True)
    admin_note       = models.TextField(blank=True, null=True)

    # ── Timestamps ────────────────────────────────────────────────────────────
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-priority_score', '-created_at']

    # ── Priority engine ───────────────────────────────────────────────────────
    CATEGORY_WEIGHTS = {
        'flooding':        5,
        'safety':          5,
        'infrastructure':  4,
        'environmental':   4,
        'public_facility': 3,
        'development':     2,
    }

    def category_weight(self):
        return self.CATEGORY_WEIGHTS.get(self.category, 2)

    def similar_report_count(self):
        if not self.category or not self.barangay:
            return 0
        qs = Report.objects.filter(
            category=self.category,
            barangay__iexact=self.barangay,
        ).exclude(status='rejected')
        if self.pk:
            qs = qs.exclude(pk=self.pk)
        return qs.count()

    def frequency_factor(self):
        return min(5, self.similar_report_count())

    def time_factor(self, now=None):
        if self.status not in ('resolved',) and self.pk:
            age_days = ((now or timezone.now()) - self.created_at).days
            return max(0, min(5, age_days // 3))
        return 0

    def location_impact_value(self):
        return self.location_impact or 0

    def compute_priority(self):
        score = (
            (2 * self.category_weight())
            + self.frequency_factor()
            + self.time_factor()
            + (2 * self.location_impact_value())
        )
        self.priority_score = score
        if score >= 15:   self.priority_level = 'critical'
        elif score >= 11: self.priority_level = 'high'
        elif score >= 7:  self.priority_level = 'medium'
        else:             self.priority_level = 'low'

    def save(self, *args, **kwargs):
        self.compute_priority()
        if kwargs.get('update_fields'):
            kwargs['update_fields'] = set(kwargs['update_fields']) | {'priority_score', 'priority_level'}
        super().save(*args, **kwargs)

    def short_category(self):
        return self.get_category_display()

    def priority_color(self):
        return {
            'critical': '#c62828', 'high': '#e65100',
            'medium':   '#1565c0', 'low':  '#2e7d32',
        }.get(self.priority_level, '#888')

    def priority_score_percent(self):
        return min(100, round((self.priority_score / 21) * 100))

    def is_guest_report(self):
        return self.citizen_id is None

    def reporter_name(self):
        if self.citizen_id:
            return self.citizen.get_full_name() or self.citizen.username
        return _('Guest reporter')

    @property
    def validator_display_name(self):
        if self.validated_by_name:
            return self.validated_by_name
        return self.validated_by.username if self.validated_by_id else ''

    def reporter_email(self):
        if self.citizen_id:
            return self.citizen.email
        return ''

    def __str__(self):
        return f'[{self.priority_level.upper()}] {self.title}'


class BarangayResolution(models.Model):
    STATUS_CHOICES = [
        ('requested', _('Resolution Requested from Barangay')),
        ('pending_mayor', _('Pending Mayor Review')),
        ('approved', _('Approved: Project Posted')),
        ('denied', _('Denied')),
        ('returned', _('Returned for Revision')),
        ('forwarded_mpdo', _('Approved: Awaiting Project Posting')),
    ]
    DECISION_CHOICES = [
        ('approved', _('Approved')),
        ('denied', _('Denied')),
        ('returned', _('Returned for Revision')),
    ]

    report = models.OneToOneField(Report, on_delete=models.CASCADE, related_name='resolution')
    requested_by = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True, related_name='requested_resolutions'
    )
    submitted_by = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True, related_name='submitted_resolutions'
    )
    reviewed_by = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True, related_name='reviewed_resolutions'
    )

    status = models.CharField(max_length=30, choices=STATUS_CHOICES, default='requested')
    revision = models.PositiveIntegerField(default=0)
    resolution_title = models.CharField(max_length=255, blank=True, null=True)
    resolution_number = models.CharField(max_length=100, blank=True, null=True)
    resolution_details = models.TextField(blank=True, null=True)
    resolution_document = models.FileField(upload_to='resolutions/', blank=True, null=True)
    mpdo_remarks = models.TextField(blank=True, null=True)
    submitted_at = models.DateTimeField(blank=True, null=True)

    mayor_decision = models.CharField(max_length=20, choices=DECISION_CHOICES, blank=True, null=True)
    mayor_remarks = models.TextField(blank=True, null=True)
    decided_at = models.DateTimeField(blank=True, null=True)

    project_name = models.CharField(max_length=255, blank=True, null=True)
    project_barangay = models.CharField(max_length=100, blank=True, null=True)
    project_location = models.CharField(max_length=255, blank=True, null=True)
    project_description = models.TextField(blank=True, null=True)
    estimated_budget = models.DecimalField(max_digits=12, decimal_places=2, blank=True, null=True)
    target_start_date = models.DateField(blank=True, null=True)
    target_completion_date = models.DateField(blank=True, null=True)
    funding_status_remarks = models.TextField(blank=True, null=True)
    forwarded_to_mpdo_at = models.DateTimeField(blank=True, null=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-updated_at']

    def is_submitted_for_mayor(self):
        return self.status == 'pending_mayor'

    def __str__(self):
        return f'{self.report.title} - {self.get_status_display()}'


class ResolutionActivity(models.Model):
    EVENT_CHOICES = [
        ('imported', _('Existing saved record')),
        ('requested', _('Resolution requested')),
        ('request_updated', _('LGU request updated')),
        ('submitted', _('Submitted for Mayor review')),
        ('approved', _('Approved by the Mayor’s Office')),
        ('denied', _('Denied by the Mayor’s Office')),
        ('returned', _('Returned for revision')),
        ('project_posted', _('Project information published')),
        ('project_unpublished', _('Project information withdrawn')),
    ]
    resolution = models.ForeignKey(BarangayResolution, on_delete=models.CASCADE, related_name='history')
    actor = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True)
    actor_name = models.CharField(max_length=150)
    event_type = models.CharField(max_length=30, choices=EVENT_CHOICES)
    previous_status = models.CharField(max_length=30, blank=True)
    new_status = models.CharField(max_length=30)
    revision = models.PositiveIntegerField(default=0)
    remarks = models.TextField(blank=True)
    snapshot = models.JSONField(default=dict)
    created_at = models.DateTimeField(default=timezone.now)
    imported = models.BooleanField(default=False)

    class Meta:
        ordering = ['created_at', 'pk']

    @property
    def mayor_decision_label(self):
        value = self.snapshot.get('mayor_decision', '')
        return dict(BarangayResolution.DECISION_CHOICES).get(value, value)

    @property
    def document_url(self):
        from django.core.files.storage import default_storage
        name = self.snapshot.get('resolution_document')
        return default_storage.url(name) if name else ''


class BarangayNotification(models.Model):
    TYPE_CHOICES = [
        ('mayor_decision', _('Office of the Mayor Decision')),
    ]

    recipient_barangay = models.CharField(max_length=100)
    resolution = models.ForeignKey(
        BarangayResolution,
        on_delete=models.CASCADE,
        related_name='notifications',
        blank=True,
        null=True,
    )
    notification_type = models.CharField(
        max_length=30,
        choices=TYPE_CHOICES,
        default='mayor_decision',
    )
    title = models.CharField(max_length=255)
    message = models.TextField()
    is_read = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f'{self.recipient_barangay}: {self.title}'


class ReportNotification(models.Model):
    TYPE_CHOICES = [
        ('new_report', _('New report awaiting review')),
        ('pending_reminder', _('Pending report reminder')),
        ('pending_escalation', _('LGU follow-up needed')),
        ('unassigned_report', _('Report needs barangay assignment')),
    ]
    EMAIL_STATUS_CHOICES = [
        ('pending', 'Pending delivery'),
        ('sent', 'Sent'),
        ('skipped', 'No eligible email recipient'),
        ('cancelled', 'No longer needed'),
    ]

    report = models.ForeignKey(Report, on_delete=models.CASCADE, related_name='staff_notifications')
    recipient = models.ForeignKey(User, on_delete=models.CASCADE, related_name='report_notifications')
    notification_type = models.CharField(max_length=30, choices=TYPE_CHOICES)
    is_read = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    email_status = models.CharField(max_length=12, choices=EMAIL_STATUS_CHOICES, default='pending', db_index=True)
    email_attempts = models.PositiveIntegerField(default=0)
    email_last_attempt_at = models.DateTimeField(blank=True, null=True)
    email_sent_at = models.DateTimeField(blank=True, null=True)

    class Meta:
        ordering = ['-created_at', '-pk']
        constraints = [
            models.UniqueConstraint(
                fields=['report', 'recipient', 'notification_type'], name='unique_report_staff_notice'
            ),
        ]

    @property
    def title(self):
        return f'{self.get_notification_type_display()} — Report #{self.report_id}'

    @property
    def report_url(self):
        from django.urls import reverse
        route = 'admin_report_detail' if self.recipient.role == 'admin' else 'brgy_report_detail'
        return reverse(route, args=[self.report_id])

    def __str__(self):
        return self.title


class AdminAction(models.Model):
    ACTION_CHOICES = [
        ('forwarded',     _('Forwarded to LGU')),
        ('rejected',      _('Rejected by Barangay')),
        ('status_update', _('Status Updated')),
    ]
    report      = models.ForeignKey(Report, on_delete=models.CASCADE, related_name='actions')
    actor       = models.ForeignKey(User, on_delete=models.SET_NULL, null=True)
    action_type = models.CharField(max_length=30, choices=ACTION_CHOICES)
    old_status  = models.CharField(max_length=20, blank=True, null=True)
    new_status  = models.CharField(max_length=20, blank=True, null=True)
    note        = models.TextField(blank=True, null=True)
    created_at  = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f'{self.actor} → {self.action_type} on "{self.report.title}"'
