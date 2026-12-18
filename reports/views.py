from datetime import timedelta
from hashlib import sha256
import logging

from django.utils.formats import date_format
from django.utils.translation import gettext as _, ngettext
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth import REDIRECT_FIELD_NAME, login, logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import PasswordResetForm
from django.contrib.auth.views import PasswordResetConfirmView, redirect_to_login
from django.contrib.admin.models import LogEntry
from django.contrib.contenttypes.models import ContentType
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.core.cache import cache
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, Q, Window
from django.db.models.functions import RowNumber
from django.db.utils import DatabaseError, OperationalError, ProgrammingError
from django.http import JsonResponse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from .barangay_boundaries import locate_barangay
from .login_attempts import authenticate_with_cooldown
from .models import User, Report, Announcement, AdminAction, BarangayResolution, BarangayNotification
from .report_notifications import barangay_recipients, visible_report_notifications
from .report_priorities import refresh_report_priorities
from .report_workflow import ADMIN_NEXT_STATUS, ReportChanged, check_report_version
from .resolution_workflow import (
    PROJECT_FIELDS, ResolutionChanged, check_resolution_version, record_resolution_activity,
)
from .forms import (RegisterForm, LoginForm, ReportForm, GuestReportForm, BarangayLookupForm,
                    BrgyValidateForm, BrgyRejectForm,
                    AdminStatusForm, AdminResolutionRequestForm, AnnouncementForm,
                    BarangayResolutionForm, MayorResolutionReviewForm,
                    MUNICIPALITY_WIDE, AdminUserCreateForm, AdminUserEditForm,
                    ProfileForm, AccountSupportForm, AccountStatusForm, RecoverySetPasswordForm)
from .notifications import send_municipal_update_email, create_barangay_mayor_decision_notification
from .user_management import (OFFICE_ACCOUNT_ROLES, can_manage_user, can_support_user, is_account_administrator,
                              log_user_change, masked_email, recovery_email_available, send_recovery_email,
                              save_account_changes, send_account_status_email)

logger = logging.getLogger(__name__)


# ─── HELPERS ──────────────────────────────────────────────────────────────────

def role_required(role, *, refresh_priorities=False):
    def decorator(view_func):
        def wrapper(request, *args, **kwargs):
            if not request.user.is_authenticated:
                return redirect_to_login(request.get_full_path())
            if request.user.role != role:
                messages.error(request, _('You do not have permission to access that page.'))
                return redirect_by_role(request.user)
            if refresh_priorities and request.method in ('GET', 'HEAD'):
                refresh_report_priorities()
            return view_func(request, *args, **kwargs)
        wrapper.__name__ = view_func.__name__
        return wrapper
    return decorator


def redirect_by_role(user):
    if user.role == 'admin':    return redirect('admin_dashboard')
    if user.role == 'barangay': return redirect('brgy_dashboard')
    if user.role == 'mayor':    return redirect('mayor_dashboard')
    return redirect('citizen_dashboard')


def log_action(report, actor, action_type, old_status=None, new_status=None, note=None):
    AdminAction.objects.create(
        report=report, actor=actor, action_type=action_type,
        old_status=old_status, new_status=new_status, note=note,
    )


def build_decision_support_data(report):
    category_weight = report.category_weight()
    similar_count = report.similar_report_count()
    frequency_factor = min(5, similar_count)
    time_factor = report.time_factor()
    location_impact = report.location_impact_value()
    computed_score = (2 * category_weight) + frequency_factor + time_factor + (2 * location_impact)

    if report.status == 'resolved':
        unresolved_label = _('Resolved')
    else:
        age_days = max(0, (timezone.now() - report.created_at).days)
        unresolved_label = (
            ngettext('%(count)s day', '%(count)s days', age_days) % {'count': age_days}
            if age_days else _('Less than 1 day')
        )

    if not report.barangay:
        risk_label = _('Not available')
        risk_note = _('No barangay was recorded for this report.')
    elif report.priority_level == 'critical' or similar_count >= 5:
        risk_label = _('High')
        risk_note = _('High priority or repeated similar reports in the same barangay/category.')
    elif report.priority_level == 'high' or similar_count >= 3:
        risk_label = _('Elevated')
        risk_note = _('The report has a high priority signal or several related reports.')
    elif report.priority_level == 'medium' or similar_count >= 1:
        risk_label = _('Moderate')
        risk_note = _('Some related risk signals are available for this barangay/category.')
    else:
        risk_label = _('Low')
        risk_note = _('No repeated related reports are currently recorded.')

    return {
        'category_weight': category_weight,
        'frequency_factor': frequency_factor,
        'time_factor': time_factor,
        'location_impact': location_impact,
        'computed_score': computed_score,
        'similar_count': similar_count,
        'unresolved_label': unresolved_label,
        'risk_label': risk_label,
        'risk_note': risk_note,
        'formula': f'(2 x {category_weight}) + {frequency_factor} + {time_factor} + (2 x {location_impact})',
    }


# ─── AUTH ─────────────────────────────────────────────────────────────────────

def home(request):
    # C.I.T.I.S.E.N. Portal landing page
    return render(request, 'reports/home.html')

def landing_page(request):
    return render(request, 'reports/landing.html', {'category_guide': Report.category_guide()})


@require_POST
def report_barangay_lookup(request):
    form = BarangayLookupForm(request.POST)
    if not form.is_valid() or form.cleaned_data['latitude'] is None:
        return JsonResponse({'status': 'invalid'}, status=400)
    match = locate_barangay(
        form.cleaned_data['latitude'],
        form.cleaned_data['longitude'],
        form.cleaned_data['location_accuracy'],
    )
    return JsonResponse({
        'status': match.status,
        'barangay': match.barangay,
        'boundaries': {'type': 'FeatureCollection', 'features': match.features},
    })


def guest_report(request):
    if request.method == 'POST':
        form = GuestReportForm(request.POST, request.FILES)
        if form.is_valid():
            report = form.save(commit=False)
            report.citizen = None
            report.area_type = 'normal'
            with transaction.atomic():
                report.save()
            messages.success(request, _('Guest report submitted successfully. Barangay staff will review it.'))
            return redirect('landing')
    else:
        form = GuestReportForm()
    return render(request, 'reports/guest_report.html', {'form': form})


@login_required
def municipal_update_detail(request, pk):
    updates = Announcement.objects.filter(pk=pk, is_published=True)
    if request.user.is_authenticated and request.user.role == 'barangay':
        brgy = (request.user.barangay or '').strip()
        updates = updates.filter(
            Q(concerned_barangay__iexact=brgy) |
            Q(concerned_barangay__iexact=MUNICIPALITY_WIDE)
        )
    update = get_object_or_404(updates)
    return render(request, 'reports/municipal_update_detail.html', {'update': update})


def register_view(request):
    if request.user.is_authenticated:
        return redirect_by_role(request.user)
    if request.method == 'POST':
        form = RegisterForm(request.POST)
        if form.is_valid():
            with save_account_changes(form):
                user = form.save()
            if not form.errors:
                login(request, user)
                messages.success(request, _('Welcome, %(first_name)s! Account created.') % {'first_name': user.first_name})
                return redirect('citizen_dashboard')
    else:
        form = RegisterForm()
    return render(request, 'registration/register.html', {'form': form})


def login_view(request):
    next_url = request.POST.get(REDIRECT_FIELD_NAME, request.GET.get(REDIRECT_FIELD_NAME, ''))
    if not next_url.startswith('/') or not url_has_allowed_host_and_scheme(next_url, allowed_hosts=set()):
        next_url = ''

    if request.user.is_authenticated:
        return redirect(next_url) if next_url else redirect_by_role(request.user)
    form = LoginForm(request.POST or None)
    retry_after = 0
    if request.method == 'POST' and form.is_valid():
        user, retry_after = authenticate_with_cooldown(
            request, username=form.cleaned_data['username'], password=form.cleaned_data['password'],
        )
        if user:
            login(request, user)
            return redirect(next_url) if next_url else redirect_by_role(user)
        if retry_after:
            form.add_error(None, ngettext(
                'Too many sign-in attempts. Try again in %(seconds)d second.',
                'Too many sign-in attempts. Try again in %(seconds)d seconds.',
                retry_after,
            ) % {'seconds': retry_after})
        else:
            form.add_error(None, _('Invalid username or password.'))
    response = render(
        request, 'registration/login.html', {'form': form, 'next_url': next_url},
        status=429 if retry_after else 200,
    )
    if retry_after:
        response['Retry-After'] = str(retry_after)
    return response


@require_POST
def logout_view(request):
    logout(request)
    return redirect('landing')


@login_required
def account_profile(request):
    form = ProfileForm(request.POST if request.method == 'POST' else None, instance=request.user)
    if request.method == 'POST' and form.is_valid():
        with save_account_changes(form):
            account = form.save(commit=False)
            account.save(update_fields=ProfileForm.Meta.fields)
            changed = ', '.join(name for name in form.changed_data if name != 'current_password')
            if changed:
                log_user_change(account, account, f'Updated own profile fields: {changed}.')
        if not form.errors:
            messages.success(request, _('Your account details have been updated.'))
            return redirect('account_profile')
    return render(request, 'registration/account_profile.html', {'form': form})


def password_reset_request(request):
    if not recovery_email_available():
        return render(request, 'reports/account/password_reset_form.html', {'recovery_unavailable': True}, status=503)

    form = PasswordResetForm(request.POST if request.method == 'POST' else None)
    form.fields['email'].widget.attrs['class'] = 'form-control'
    if request.method == 'POST' and form.is_valid():
        # Bound anonymous requests as well as per-account email deliveries.
        address_hash = sha256(request.META.get('REMOTE_ADDR', '').encode()).hexdigest()
        rate_key = f'password-recovery-address:{address_hash}'
        cache.add(rate_key, 0, timeout=600)
        try:
            request_count = cache.incr(rate_key)
        except ValueError:
            request_count = 6
        if request_count <= 5:
            for account in form.get_users(form.cleaned_data['email']):
                try:
                    send_recovery_email(account)
                except Exception:
                    logger.warning('Account recovery email delivery failed for account %s.', account.pk)
        # Do not disclose whether an email address is registered or suspended.
        return redirect('password_reset_done')
    return render(request, 'reports/account/password_reset_form.html', {'form': form})


class AccountPasswordResetConfirmView(PasswordResetConfirmView):
    form_class = RecoverySetPasswordForm

    def get_user(self, uidb64):
        account = super().get_user(uidb64)
        if account and account.is_active and account.has_usable_password():
            return account
        return None


# ─── CITIZEN ──────────────────────────────────────────────────────────────────

@login_required
@role_required('citizen', refresh_priorities=True)
def citizen_dashboard(request):
    reports = Report.objects.filter(citizen=request.user).order_by('-updated_at', '-pk')
    recent = list(reports[:5])
    featured = recent[0] if recent else None
    ctx = {
        'featured': featured,
        'my_reports': recent[1:],
        'next_office': _next_office(featured) if featured else None,
        'report_filters': _citizen_filters(reports),
        'announcements': Announcement.objects.filter(is_published=True)[:3],
    }
    return render(request, 'reports/citizen_dashboard.html', ctx)


@login_required
@role_required('citizen')
def citizen_submit(request):
    if request.method == 'POST':
        form = ReportForm(request.POST, request.FILES)
        if form.is_valid():
            report = form.save(commit=False)
            report.citizen = request.user
            report.area_type = 'normal'
            with transaction.atomic():
                report.save()
            messages.success(request, _('Report submitted successfully.'))
            return redirect('citizen_my_reports')
    else:
        form = ReportForm()
    return render(request, 'reports/citizen_submit.html', {'form': form})


def citizen_can_edit_report(report):
    return report.status == 'pending'


def citizen_can_delete_report(report):
    return report.status in ('pending', 'rejected')


def _citizen_filters(reports):
    counts = dict(reports.order_by().values('status').annotate(total=Count('pk')).values_list('status', 'total'))
    return [('', _('All'), sum(counts.values()))] + [
        (value, label, counts[value]) for value, label in Report.STATUS_CHOICES if value in counts
    ]


@login_required
@role_required('citizen', refresh_priorities=True)
def citizen_my_reports(request):
    reports = Report.objects.filter(citizen=request.user).order_by('-updated_at', '-pk')
    filters = _citizen_filters(reports)
    status = request.GET.get('status', '')
    if status not in dict(Report.STATUS_CHOICES):
        status = ''
    return render(request, 'reports/citizen_my_reports.html', {
        'reports': reports.filter(status=status) if status else reports,
        'report_filters': filters, 'filter_status': status,
    })


def _next_office(report):
    if report.status == 'pending':
        if barangay_recipients(report).exists():
            return _('Barangay %(barangay)s office') % {'barangay': report.barangay.strip()}
        return _('LGU office for assignment')
    if report.status in ('forwarded', 'ongoing'):
        return _('LGU office')
    return _('No further action')


@login_required
@role_required('citizen', refresh_priorities=True)
def citizen_report_detail(request, pk):
    report = get_object_or_404(Report, pk=pk, citizen=request.user)
    return render(request, 'reports/citizen_report_detail.html', {
        'report': report,
        'actions': report.actions.select_related('actor'),
        'next_office': _next_office(report),
        'can_edit': citizen_can_edit_report(report),
        'can_delete': citizen_can_delete_report(report),
    })


@login_required
@role_required('citizen', refresh_priorities=True)
@transaction.atomic
def citizen_report_edit(request, pk):
    reports = Report.objects.filter(citizen=request.user)
    if request.method == 'POST':
        reports = reports.select_for_update()
    report = get_object_or_404(reports, pk=pk)
    if not citizen_can_edit_report(report):
        messages.error(request, _('Only pending reports can be edited. Reports already under review keep their official record.'))
        return redirect('citizen_report_detail', pk=pk)

    if request.method == 'POST':
        form = ReportForm(request.POST, request.FILES, instance=report)
        if form.is_valid():
            updated_report = form.save(commit=False)
            updated_report.citizen = request.user
            updated_report.area_type = report.area_type or 'normal'
            updated_report.status = report.status
            updated_report.save(update_fields=[
                'title', 'description', 'category', 'photo', 'location_name',
                'latitude', 'longitude', 'barangay', 'updated_at',
            ])
            messages.success(request, _('Report updated. Barangay and LGU views now show the latest details.'))
            return redirect('citizen_report_detail', pk=updated_report.pk)
    else:
        form = ReportForm(instance=report)

    return render(request, 'reports/citizen_submit.html', {
        'form': form,
        'report': report,
        'is_edit': True,
    })


@login_required
@role_required('citizen')
@require_POST
@transaction.atomic
def citizen_report_delete(request, pk):
    report = get_object_or_404(Report.objects.select_for_update(), pk=pk, citizen=request.user)
    if not citizen_can_delete_report(report):
        messages.error(request, _('Reports already under review or resolved cannot be deleted by the citizen.'))
        return redirect('citizen_report_detail', pk=pk)

    report_title = report.title
    report.delete()
    messages.success(request, _('"%(title)s" was deleted. Office dashboards and queues have been updated.') % {'title': report_title})
    return redirect('citizen_my_reports')


@login_required
@role_required('citizen')
def citizen_announcements(request):
    anns = Announcement.objects.filter(is_published=True)
    return render(request, 'reports/citizen_announcements.html', {'announcements': anns})


# ─── BARANGAY ─────────────────────────────────────────────────────────────────
#
# Reports and resolutions are restricted to the official's assigned barangay.
# Unassigned reports remain available to LGU staff for routing.

def _brgy_base_qs(user):
    """Match the assigned barangay exactly, ignoring case; deny unassigned staff."""
    brgy = (user.barangay or '').strip()
    if not brgy:
        return Report.objects.none()
    return Report.objects.filter(barangay__iexact=brgy)


def _brgy_announcements_qs(user):
    brgy = (user.barangay or '').strip()
    if not brgy:
        return Announcement.objects.none()
    return Announcement.objects.filter(
        Q(concerned_barangay__iexact=brgy) |
        Q(concerned_barangay__iexact=MUNICIPALITY_WIDE),
        is_published=True,
    ).order_by('-created_at')


def _brgy_resolutions_qs(user):
    return BarangayResolution.objects.filter(report__in=_brgy_base_qs(user)).select_related(
        'report', 'requested_by', 'submitted_by', 'reviewed_by'
    )


def _brgy_notifications_qs(user):
    brgy = (user.barangay or '').strip()
    if not brgy:
        return BarangayNotification.objects.none()
    return BarangayNotification.objects.filter(
        recipient_barangay__iexact=brgy,
    ).select_related('resolution', 'resolution__report')


def _dashboard_notices(user):
    return _notice_groups(visible_report_notifications(user))[:5]


def _notice_groups(notices):
    # Surface one alert per report, preferring the most recent unread alert.
    return notices.annotate(
        notice_count=Window(Count('pk'), partition_by='report_id'),
        position=Window(RowNumber(), partition_by='report_id', order_by=['is_read', '-created_at', '-pk']),
    ).filter(position=1).order_by('is_read', '-created_at', '-pk')


@login_required
@role_required('barangay', refresh_priorities=True)
def brgy_dashboard(request):
    base_qs = _brgy_base_qs(request.user)
    notifications = _brgy_notifications_qs(request.user)
    ctx = {
        'total':     base_qs.count(),
        'pending':   base_qs.filter(status='pending').count(),
        'waiting_reports': base_qs.filter(status='pending').order_by('-priority_score', 'created_at', 'pk')[:5],
        'forwarded': base_qs.filter(status__in=['forwarded', 'ongoing', 'resolved']).count(),
        'rejected':  base_qs.filter(status='rejected').count(),
        'barangay_announcements': _brgy_announcements_qs(request.user)[:5],
        'resolution_updates': _brgy_resolutions_qs(request.user)[:5],
        'resolution_requests': _brgy_resolutions_qs(request.user).filter(status__in=['requested', 'returned']).count(),
        'decision_notifications': notifications[:5],
        'unread_decision_notifications': notifications.filter(is_read=False).count(),
        'report_notices': _dashboard_notices(request.user),
    }
    return render(request, 'reports/brgy_dashboard.html', ctx)


@login_required
def staff_notifications(request):
    if request.user.role not in ('admin', 'barangay'):
        raise PermissionDenied('Report notifications are available to the responsible staff only.')
    notices = visible_report_notifications(request.user)
    unread_only = request.GET.get('unread') == '1'
    if unread_only:
        notices = notices.filter(is_read=False)
    page = Paginator(_notice_groups(notices), 25).get_page(request.GET.get('page'))
    groups = {notice.report_id: notice for notice in page if notice.notice_count > 1}
    for group in groups.values():
        group.other_notices = []
    if groups:
        for notice in notices.filter(report_id__in=groups.keys()):
            group = groups[notice.report_id]
            if notice.pk != group.pk:
                group.other_notices.append(notice)
    return render(request, 'reports/staff_notifications.html', {
        'page_obj': page,
        'unread_only': unread_only,
    })


@login_required
@require_POST
def open_staff_notification(request, pk):
    notice = get_object_or_404(visible_report_notifications(request.user), pk=pk)
    if not notice.is_read:
        visible_report_notifications(request.user).filter(pk=pk).update(is_read=True)
    return redirect(notice.report_url)


@login_required
@require_POST
def read_staff_notifications(request):
    if request.user.role not in ('admin', 'barangay'):
        raise PermissionDenied('Report notifications are available to the responsible staff only.')
    visible_report_notifications(request.user).filter(is_read=False).update(is_read=True)
    return redirect('staff_notifications')


@login_required
@role_required('barangay')
def brgy_announcements(request):
    announcements = _brgy_announcements_qs(request.user)
    return render(request, 'reports/brgy_announcements.html', {'announcements': announcements})


@login_required
@role_required('barangay')
def brgy_resolutions(request):
    resolutions = _brgy_resolutions_qs(request.user)
    needs_action = request.GET.get('action') == 'required'
    if needs_action:
        resolutions = resolutions.filter(status__in=['requested', 'returned'])
    return render(request, 'reports/brgy_resolutions.html', {
        'resolutions': resolutions, 'needs_action': needs_action,
    })


@login_required
@role_required('barangay', refresh_priorities=True)
def brgy_resolution_detail(request, pk):
    resolutions = _brgy_base_qs(request.user)
    resolution = get_object_or_404(BarangayResolution.objects.select_related('report').filter(report__in=resolutions), pk=pk)
    _brgy_notifications_qs(request.user).filter(resolution=resolution, is_read=False).update(is_read=True)
    can_submit = resolution.status in ('requested', 'returned')
    if request.method == 'POST':
        try:
            with transaction.atomic():
                resolution = get_object_or_404(
                    BarangayResolution.objects.select_for_update().select_related('report').filter(report__in=resolutions), pk=pk,
                )
                check_resolution_version(resolution, request.POST.get('resolution_version'))
                if resolution.status not in ('requested', 'returned'):
                    messages.error(request, _('This resolution is already submitted for Mayor review.'))
                    return redirect('brgy_resolution_detail', pk=pk)
                previous = resolution.status
                form = BarangayResolutionForm(request.POST, request.FILES, instance=resolution)
                if form.is_valid():
                    obj = form.save(commit=False)
                    obj.status = 'pending_mayor'
                    obj.revision += 1
                    obj.submitted_by = request.user
                    obj.submitted_at = timezone.now()
                    obj.reviewed_by = None
                    obj.mayor_decision = None
                    obj.mayor_remarks = None
                    obj.decided_at = None
                    for name in PROJECT_FIELDS:
                        setattr(obj, name, None)
                    obj.save()
                    record_resolution_activity(obj, request.user, 'submitted', previous, obj.resolution_details)
                    messages.success(request, _('Barangay resolution submitted to the Office of the Mayor.'))
                    return redirect('brgy_resolutions')
                resolution.refresh_from_db()
        except ResolutionChanged:
            messages.error(request, _('This resolution has changed or the form is outdated. Review the latest version and submit again.'))
            return redirect('brgy_resolution_detail', pk=pk)
    else:
        form = BarangayResolutionForm(instance=resolution)
    return render(request, 'reports/brgy_resolution_detail.html', {
        'resolution': resolution,
        'form': form,
        'can_submit': can_submit,
        'resolution_history': resolution.history.all(),
    })


@login_required
@role_required('barangay', refresh_priorities=True)
def brgy_validate_list(request):
    reports = _brgy_base_qs(request.user).filter(
        status='pending'
    ).order_by('-priority_score', 'created_at', 'pk')
    return render(request, 'reports/brgy_validate.html', {'reports': reports})


@login_required
@role_required('barangay', refresh_priorities=True)
def brgy_report_detail(request, pk):
    report = get_object_or_404(_brgy_base_qs(request.user), pk=pk)
    return render(request, 'reports/brgy_report_detail.html', {
        'report':        report,
        'validate_form': BrgyValidateForm(instance=report),
        'reject_form':   BrgyRejectForm(instance=report),
    })


@login_required
@role_required('barangay')
@require_POST
def brgy_do_validate(request, pk):
    return review_barangay_report(request, pk, 'forwarded')


@login_required
@role_required('barangay')
@require_POST
def brgy_do_reject(request, pk):
    return review_barangay_report(request, pk, 'rejected')


def review_barangay_report(request, pk, target):
    try:
        with transaction.atomic():
            report = get_object_or_404(_brgy_base_qs(request.user).select_for_update(), pk=pk)
            check_report_version(report, request.POST.get('report_version'))
            if report.status != 'pending':
                messages.error(request, _('This report has already been validated or processed.'))
                return redirect('brgy_report_detail', pk=pk)
            form_class = BrgyValidateForm if target == 'forwarded' else BrgyRejectForm
            form = form_class(request.POST, request.FILES, instance=report)
            if not form.is_valid():
                # ModelForm validation can mutate its instance; keep the report
                # summary current while the bound form retains the entered values.
                report.refresh_from_db()
                return render(request, 'reports/brgy_report_detail.html', {
                    'report': report,
                    'validate_form': form if target == 'forwarded' else BrgyValidateForm(instance=report),
                    'reject_form': form if target == 'rejected' else BrgyRejectForm(instance=report),
                })
            report = form.save(commit=False)
            report.status = target
            report.validated_by = request.user
            if not report.barangay and request.user.barangay:
                report.barangay = request.user.barangay
            fields = ['status', 'validated_by', 'barangay', 'updated_at']
            if target == 'forwarded':
                fields += ['validated_by_name', 'brgy_note', 'location_impact', 'brgy_validation_photo']
                note = report.brgy_note
            else:
                fields += ['rejection_reason']
                note = report.rejection_reason
            report.save(update_fields=fields)
            log_action(report, request.user, target, 'pending', target, note)
    except ReportChanged:
        messages.error(request, _('This report has changed or the form is outdated. Reload the report and review the latest details before submitting again.'))
        return redirect('brgy_report_detail', pk=pk)
    if target == 'forwarded':
        messages.success(
            request,
            _('"%(title)s" validated and forwarded to LGU. The LGU Admin can now act on it.') % {'title': report.title},
        )
    else:
        messages.warning(request, _('"%(title)s" was rejected.') % {'title': report.title})
    return redirect('brgy_validate_list')


@login_required
@role_required('barangay', refresh_priorities=True)
def brgy_forwarded(request):
    reports = _brgy_base_qs(request.user).filter(
        status__in=['forwarded', 'ongoing', 'resolved']
    ).select_related('validated_by').order_by('-updated_at')
    return render(request, 'reports/brgy_forwarded.html', {'reports': reports})


@login_required
@role_required('barangay')
def brgy_rejected(request):
    reports = _brgy_base_qs(request.user).filter(
        status='rejected'
    ).select_related('validated_by').order_by('-updated_at')
    return render(request, 'reports/brgy_rejected.html', {'reports': reports})


@login_required
@role_required('barangay')
def brgy_activity_log(request):
    actions = AdminAction.objects.filter(
        actor=request.user
    ).select_related('report')[:50]
    return render(request, 'reports/brgy_log.html', {'actions': actions})


# ─── ADMIN / LGU ──────────────────────────────────────────────────────────────

# Office of the Mayor

@login_required
@role_required('mayor', refresh_priorities=True)
def mayor_dashboard(request):
    resolutions = BarangayResolution.objects.exclude(status='requested').select_related('report', 'submitted_by', 'reviewed_by')
    stages = [
        ('pending_mayor', _('Awaiting Mayor Review')),
        ('returned', _('Returned for Revision')),
        ('denied', _('Denied')),
        ('forwarded_mpdo', _('Approved: Awaiting Project Posting')),
        ('approved', _('Approved: Project Posted')),
    ]
    counts = dict(resolutions.values('status').annotate(total=Count('pk')).values_list('status', 'total'))
    stage = request.GET.get('status', 'pending_mayor')
    if stage not in dict(stages) and stage != 'all':
        stage = 'pending_mayor'
    search = request.GET.get('search', '').strip()
    barangay = request.GET.get('barangay', '').strip()
    barangay_choices = list(resolutions.exclude(report__barangay__isnull=True).exclude(
        report__barangay='',
    ).order_by('report__barangay').values_list('report__barangay', flat=True).distinct())
    if stage != 'all':
        resolutions = resolutions.filter(status=stage)
    if search:
        resolutions = resolutions.filter(
            Q(resolution_title__icontains=search) | Q(resolution_number__icontains=search)
            | Q(report__title__icontains=search) | Q(report__barangay__icontains=search)
        )
    if barangay:
        resolutions = resolutions.filter(report__barangay__iexact=barangay)
    ordering = ('-report__priority_score', 'submitted_at', 'pk') if stage == 'pending_mayor' else ('-updated_at', '-pk')
    page = Paginator(resolutions.order_by(*ordering), 25).get_page(request.GET.get('page'))
    query = request.GET.copy()
    query.pop('page', None)
    ctx = {
        'stage_cards': [{'value': value, 'label': label, 'count': counts.get(value, 0)} for value, label in stages],
        'stage_choices': stages, 'filter_status': stage, 'search': search,
        'filter_barangay': barangay, 'barangay_choices': barangay_choices,
        'page_obj': page, 'pagination_query': query.urlencode(),
        'mayor_section': 'dashboard' if stage == 'pending_mayor' else 'history',
    }
    return render(request, 'reports/mayor_dashboard.html', ctx)


@login_required
@role_required('mayor', refresh_priorities=True)
def mayor_resolution_detail(request, pk):
    resolution = get_object_or_404(
        BarangayResolution.objects.select_related('report', 'submitted_by', 'reviewed_by'),
        pk=pk,
    )
    support_data = build_decision_support_data(resolution.report)
    can_review = resolution.status == 'pending_mayor'
    if request.method == 'POST':
        try:
            with transaction.atomic():
                resolution = get_object_or_404(
                    BarangayResolution.objects.select_for_update().select_related('report'), pk=pk,
                )
                check_resolution_version(resolution, request.POST.get('resolution_version'))
                if resolution.status != 'pending_mayor':
                    messages.error(request, _('This resolution has already been reviewed.'))
                    return redirect('mayor_resolution_detail', pk=pk)
                form = MayorResolutionReviewForm(request.POST, instance=resolution)
                if form.is_valid():
                    previous = resolution.status
                    obj = form.save(commit=False)
                    obj.reviewed_by = request.user
                    obj.decided_at = timezone.now()
                    obj.status = {'approved': 'forwarded_mpdo', 'denied': 'denied', 'returned': 'returned'}[obj.mayor_decision]
                    if obj.mayor_decision == 'approved':
                        obj.forwarded_to_mpdo_at = timezone.now()
                    else:
                        for name in PROJECT_FIELDS:
                            setattr(obj, name, None)
                    obj.save()
                    record_resolution_activity(obj, request.user, obj.mayor_decision, previous, obj.mayor_remarks)
                    create_barangay_mayor_decision_notification(obj)
                    messages.success(request, _('Mayor decision saved and the concerned barangay can now view the status.'))
                    return redirect('mayor_dashboard')
                resolution.refresh_from_db()
        except ResolutionChanged:
            messages.error(request, _('This resolution has changed or the form is outdated. Review the latest version before deciding.'))
            return redirect('mayor_resolution_detail', pk=pk)
    else:
        form = MayorResolutionReviewForm(instance=resolution)
    return render(request, 'reports/mayor_resolution_detail.html', {
        'resolution': resolution,
        'form': form,
        'can_review': can_review,
        'support_data': support_data,
        'resolution_history': resolution.history.all(),
        'mayor_section': 'dashboard' if can_review else 'history',
        'has_coordinates': resolution.report.latitude is not None and resolution.report.longitude is not None,
    })


def _admin_work_queue(request, all_r, category_counts):
    projects = BarangayResolution.objects.filter(status='forwarded_mpdo').select_related('report')
    active = all_r.filter(status__in=['pending', 'forwarded', 'ongoing']).select_related('validated_by')
    counts = active.aggregate(
        active=Count('id'), forwarded=Count('id', filter=Q(status='forwarded')),
        ongoing=Count('id', filter=Q(status='ongoing')),
    )
    queues = [
        ('active', _('Active'), counts['active']),
        ('forwarded', _('Forwarded'), counts['forwarded']),
        ('ongoing', _('Ongoing'), counts['ongoing']),
        ('posting', _('For posting'), projects.count()),
    ]
    queue = request.GET.get('queue', 'active')
    if queue not in {item[0] for item in queues}:
        queue = 'active'
    if queue == 'posting':
        items = projects.order_by('forwarded_to_mpdo_at', 'pk')
    else:
        items = active.order_by('-priority_score', 'created_at', 'pk')
        if queue != 'active':
            items = items.filter(status=queue)
    return render(request, 'reports/admin_dashboard.html', {
        'queue': queue, 'queues': queues, 'category_counts': category_counts,
        'page_obj': Paginator(items, 10).get_page(request.GET.get('page')),
        'pagination_query': f'queue={queue}', 'report_notices': _dashboard_notices(request.user),
    })


@login_required
@role_required('admin', refresh_priorities=True)
def admin_dashboard(request):
    all_r = Report.objects.all()
    now = timezone.now()
    current_month = timezone.localtime(now).date().replace(day=1)
    category_labels = dict(Report.ALL_CATEGORY_CHOICES)
    category_colors = {
        'flooding': '#1a56a0',
        'infrastructure': '#6a1b9a',
        'environmental': '#2e7d32',
        'public_facility': '#c77b00',
        'development': '#1a237e',
        'safety': '#c62828',
    }
    total_reports = all_r.count()
    category_counts = [
        {
            'category': item['category'],
            'label': category_labels.get(item['category'], item['category'].title()),
            'count': item['count'],
            'percent': round((item['count'] / total_reports) * 100) if total_reports else 0,
            'color': category_colors.get(item['category'], '#5a6475'),
        }
        for item in all_r.values('category').annotate(count=Count('id')).order_by('-count')
    ]
    if request.GET.get('view') != 'analytics':
        return _admin_work_queue(request, all_r, category_counts)

    status_labels = dict(Report.STATUS_CHOICES)
    status_colors = {
        'pending': '#e65100',
        'forwarded': '#4a148c',
        'ongoing': '#1a237e',
        'resolved': '#2e7d32',
        'rejected': '#c62828',
    }
    resolved_reports = all_r.filter(status='resolved')
    resolved_count = resolved_reports.count()
    active_reports = all_r.exclude(status__in=['resolved', 'rejected'])
    active_count = active_reports.count()
    high_risk_count = active_reports.filter(priority_level__in=['high', 'critical']).count()
    critical_count = active_reports.filter(priority_level='critical').count()
    stale_cutoff = now - timedelta(days=7)
    stale_count = active_reports.filter(created_at__lt=stale_cutoff).count()
    geotagged_count = all_r.exclude(latitude__isnull=True).exclude(longitude__isnull=True).count()
    resolution_rate = round((resolved_count / total_reports) * 100) if total_reports else 0
    resolved_durations = [
        (report.updated_at - report.created_at).total_seconds() / 86400
        for report in resolved_reports.only('created_at', 'updated_at')
        if report.created_at and report.updated_at
    ]
    avg_resolution_days = (
        round(sum(resolved_durations) / len(resolved_durations), 1)
        if resolved_durations else None
    )

    raw_status_counts = list(all_r.values('status').annotate(count=Count('id')))
    status_summary = [
        {
            'status': item['status'],
            'label': status_labels.get(item['status'], item['status'].title()),
            'count': item['count'],
            'percent': round((item['count'] / total_reports) * 100) if total_reports else 0,
            'color': status_colors.get(item['status'], '#5a6475'),
        }
        for item in raw_status_counts
    ]
    priority_colors = {
        'low': '#2e7d32',
        'medium': '#1565c0',
        'high': '#e65100',
        'critical': '#c62828',
    }
    priority_counts = [
        {
            'priority': value,
            'label': label,
            'count': all_r.filter(priority_level=value).count(),
            'color': priority_colors.get(value, '#5a6475'),
        }
        for value, label in Report.PRIORITY_CHOICES
    ]

    def add_months(day, offset):
        month_index = day.month - 1 + offset
        year = day.year + (month_index // 12)
        month = (month_index % 12) + 1
        return day.replace(year=year, month=month, day=1)

    trend_months = [add_months(current_month, offset) for offset in range(-5, 1)]
    trend_rows = []
    for month_start in trend_months:
        month_end = add_months(month_start, 1)
        trend_rows.append({
            'label': date_format(month_start, 'M'),
            'submitted': all_r.filter(
                created_at__date__gte=month_start,
                created_at__date__lt=month_end,
            ).count(),
            'resolved': resolved_reports.filter(
                updated_at__date__gte=month_start,
                updated_at__date__lt=month_end,
            ).count(),
        })

    risk_weights = {'critical': 5, 'high': 3, 'medium': 1, 'low': 0}
    risk_map = {}
    for report in active_reports.only('barangay', 'priority_level', 'location_impact', 'created_at'):
        barangay = (report.barangay or '').strip()
        row = risk_map.setdefault(barangay, {
            'barangay': barangay or _('Unassigned'),
            'reports': 0,
            'high_priority': 0,
            'critical': 0,
            'stale': 0,
            'score': 0,
        })
        row['reports'] += 1
        row['score'] += risk_weights.get(report.priority_level, 0)
        row['score'] += report.location_impact_value()
        if report.priority_level in ('high', 'critical'):
            row['high_priority'] += 1
        if report.priority_level == 'critical':
            row['critical'] += 1
        if report.created_at and report.created_at < stale_cutoff:
            row['stale'] += 1
            row['score'] += 2
    risk_barangays = sorted(
        risk_map.values(),
        key=lambda item: (item['score'], item['critical'], item['high_priority'], item['reports']),
        reverse=True,
    )[:5]
    for row in risk_barangays:
        if row['score'] >= 12:
            row['level'] = _('High')
            row['badge'] = 'critical'
        elif row['score'] >= 6:
            row['level'] = _('Elevated')
            row['badge'] = 'high'
        else:
            row['level'] = _('Monitor')
            row['badge'] = 'medium'

    performance = {
        'active_count': active_count,
        'high_risk_count': high_risk_count,
        'critical_count': critical_count,
        'stale_count': stale_count,
        'resolution_rate': resolution_rate,
        'resolution_rate_label': f'{resolution_rate}%',
        'avg_resolution_label': (
            _('%(days)s days') % {'days': f'{avg_resolution_days:g}'} if avg_resolution_days is not None else '-'
        ),
        'geotagged_label': f'{geotagged_count}/{total_reports}' if total_reports else '0/0',
        'this_month_count': all_r.filter(created_at__date__gte=current_month).count(),
    }
    ctx = {
        'total':             total_reports,
        # Reports validated by barangay and now waiting for LGU action
        'forwarded_count':   all_r.filter(status='forwarded').count(),
        'ongoing':           all_r.filter(status='ongoing').count(),
        'resolved':          resolved_count,
        'analytics': True,
        'category_counts':   category_counts,
        'status_counts':     raw_status_counts,
        'status_summary':    status_summary,
        'priority_counts':   priority_counts,
        'trend_rows':        trend_rows,
        'risk_barangays':    risk_barangays,
        'performance':       performance,
        'dashboard_chart_data': {
            'trend': trend_rows,
            'priority': priority_counts,
        },
    }
    return render(request, 'reports/admin_dashboard.html', ctx)


@login_required
@role_required('admin')
def admin_users(request):
    accounts = User.objects.filter(role__in=OFFICE_ACCOUNT_ROLES).only(
        'pk', 'username', 'role', 'barangay', 'email', 'is_active', 'is_staff', 'is_superuser',
    ).order_by('username', 'pk')
    search = request.GET.get('search', '').strip()
    role = request.GET.get('role', '')
    status = request.GET.get('status', '')
    if search:
        accounts = accounts.filter(
            Q(username__icontains=search)
        )
    if role:
        accounts = accounts.filter(role=role)
    if status in ('active', 'inactive'):
        accounts = accounts.filter(is_active=(status == 'active'))
    page = Paginator(accounts, 25).get_page(request.GET.get('page'))
    for account in page:
        account.can_manage = can_manage_user(request.user, account)
        account.can_support = can_support_user(request.user, account)
        account.can_change_status = account.can_support and account.pk != request.user.pk
        account.recovery_email_hint = masked_email(account.email)
    query = request.GET.copy()
    query.pop('page', None)
    return render(request, 'reports/admin_users.html', {
        'page_obj': page, 'pagination_query': query.urlencode(),
        'search': search, 'filter_role': role, 'filter_status': status,
        'role_choices': [choice for choice in User.ROLE_CHOICES if choice[0] in OFFICE_ACCOUNT_ROLES],
    })


@login_required
@role_required('admin')
def admin_user_create(request):
    form = AdminUserCreateForm(request.POST if request.method == 'POST' else None, actor=request.user)
    if request.method == 'POST' and form.is_valid():
        with save_account_changes(form):
            account = form.save()
            log_user_change(request.user, account, f'Created account with role: {account.get_role_display()}.', created=True)
        if not form.errors:
            messages.success(request, _('Account "%(username)s" created.') % {'username': account.username})
            return redirect('admin_users')
    return render(request, 'reports/admin_user_form.html', {'form': form})


def managed_account(request, pk):
    account = get_object_or_404(User, pk=pk)
    if not can_manage_user(request.user, account):
        raise PermissionDenied('LGU Admins can edit office accounts. Citizen and protected system accounts are restricted.')
    return account


@login_required
@role_required('admin')
def admin_user_edit(request, pk):
    account = managed_account(request, pk)
    form = AdminUserEditForm(
        request.POST if request.method == 'POST' else None,
        instance=account, actor=request.user,
    )
    if request.method == 'POST' and form.is_valid():
        with save_account_changes(form):
            account = form.save(commit=False)
            account.save(update_fields=AdminUserEditForm.Meta.fields)
            if form.changed_data:
                changed = ', '.join(str(form.fields[name].label or name) for name in form.changed_data)
                log_user_change(request.user, account, f'Updated account fields: {changed}.')
        if not form.errors:
            messages.success(request, _('Account "%(username)s" updated.') % {'username': account.username})
            return redirect('admin_users')
    return render(request, 'reports/admin_user_form.html', {
        'form': form, 'account': account,
        'can_support_account': can_support_user(request.user, account),
    })


def supported_account(request, pk):
    account = get_object_or_404(User, pk=pk)
    if not can_support_user(request.user, account):
        raise PermissionDenied('You do not have permission to support this account.')
    return account


@login_required
@role_required('admin')
def admin_user_password(request, pk):
    account = supported_account(request, pk)
    form = AccountSupportForm(request.POST if request.method == 'POST' else None)
    if request.method == 'POST' and form.is_valid():
        if not account.email or not account.is_active or not account.has_usable_password():
            messages.error(request, _('This account is not eligible for email recovery. Contact the support office.'))
            return redirect('admin_users')
        try:
            sent = send_recovery_email(account)
        except Exception:
            logger.warning('Account recovery email delivery failed for account %s.', account.pk)
            messages.error(request, _('The recovery email could not be sent. Please try again later.'))
        else:
            if sent:
                log_user_change(request.user, account, f'Sent password recovery email. Reason: {form.cleaned_data["reason"]}')
                messages.success(request, _('A password recovery link was emailed to the account holder.'))
            else:
                messages.info(request, _('A recovery email was requested recently. Please wait before trying again.'))
        return redirect('admin_users')
    return render(request, 'reports/admin_user_password.html', {'form': form, 'account': account})


@login_required
@role_required('admin')
def admin_user_status(request, pk):
    account = supported_account(request, pk)
    if account.pk == request.user.pk:
        raise PermissionDenied('You cannot suspend your own account.')
    form = AccountStatusForm(
        request.POST if request.method == 'POST' else None,
        initial={'expected_active': 'true' if account.is_active else 'false'},
    )
    if request.method == 'POST' and form.is_valid():
        with transaction.atomic():
            account = User.objects.select_for_update().get(pk=pk)
            if not can_support_user(request.user, account):
                raise PermissionDenied('You do not have permission to support this account.')
            if account.is_active != form.cleaned_data['expected_active']:
                form.add_error(None, _('This account status changed. Reload the page before trying again.'))
            else:
                account.is_active = not account.is_active
                account.save(update_fields=['is_active'])
                action = 'Reactivated' if account.is_active else 'Suspended'
                log_user_change(request.user, account, f'{action} account. Reason: {form.cleaned_data["reason"]}')

                def notify():
                    try:
                        send_account_status_email(account, account.is_active)
                    except Exception:
                        logger.warning('Account status email delivery failed for account %s.', account.pk)
                        messages.warning(request, _('Status saved, but the notification email could not be delivered.'))
                transaction.on_commit(notify)
        if not form.errors:
            messages.success(request, _('Account reactivated.') if account.is_active else _('Account suspended.'))
            return redirect('admin_users')
    return render(request, 'reports/admin_user_status.html', {'form': form, 'account': account})


@login_required
@role_required('admin')
def admin_activity(request):
    kind = 'reports' if request.GET.get('kind') == 'reports' else 'accounts'
    if kind == 'reports':
        entries = AdminAction.objects.select_related('actor', 'report').order_by('-created_at', '-pk')
    else:
        entries = LogEntry.objects.filter(
            content_type=ContentType.objects.get_for_model(User),
        ).select_related('user').order_by('-action_time', '-pk')
        if not is_account_administrator(request.user):
            entries = entries.filter(user=request.user)
    page = Paginator(entries, 25).get_page(request.GET.get('page'))
    return render(request, 'reports/admin_activity.html', {
        'page_obj': page, 'kind': kind, 'pagination_query': f'kind={kind}',
    })


@login_required
@role_required('admin', refresh_priorities=True)
def admin_all_reports(request):
    reports  = Report.objects.all()
    f_status = request.GET.get('status', '')
    f_prio   = request.GET.get('priority', '')
    f_cat    = request.GET.get('category', '')
    f_search = request.GET.get('search', '')
    if f_status:  reports = reports.filter(status=f_status)
    if f_prio:    reports = reports.filter(priority_level=f_prio)
    if f_cat:     reports = reports.filter(category=f_cat)
    if f_search:  reports = reports.filter(title__icontains=f_search)
    reports = reports.select_related('validated_by').order_by('-priority_score', '-created_at')
    ctx = {
        'reports':          reports,
        'filter_status':    f_status,
        'filter_priority':  f_prio,
        'filter_category':  f_cat,
        'search':           f_search,
        'status_choices':   Report.STATUS_CHOICES,
        'priority_choices': Report.PRIORITY_CHOICES,
        'category_choices': Report.CATEGORY_CHOICES,
        'legacy_category_choices': [
            choice for choice in Report.LEGACY_CATEGORY_CHOICES
            if Report.objects.filter(category=choice[0]).exists()
        ],
    }
    return render(request, 'reports/admin_reports.html', ctx)


@login_required
@role_required('admin', refresh_priorities=True)
def admin_report_detail(request, pk):
    report  = get_object_or_404(Report, pk=pk)
    form    = AdminStatusForm(instance=report)
    actions = report.actions.all()
    resolution = getattr(report, 'resolution', None)
    resolution_request_form = AdminResolutionRequestForm(
        initial={'mpdo_remarks': resolution.mpdo_remarks if resolution else report.admin_note}
    )
    return render(request, 'reports/admin_report_detail.html',
                  {
                      'report': report,
                      'form': form,
                      'actions': actions,
                      'resolution': resolution,
                      'resolution_request_form': resolution_request_form,
                  })


@login_required
@role_required('admin')
@require_POST
def admin_request_resolution(request, pk):
    report = get_object_or_404(Report, pk=pk)
    if report.status not in ('forwarded', 'ongoing'):
        messages.error(request, _('A barangay resolution can only be requested for validated reports needing formal action.'))
        return redirect('admin_report_detail', pk=pk)
    form = AdminResolutionRequestForm(request.POST)
    if not form.is_valid():
        messages.error(request, _('Please state the MPDO remarks or reason for requesting the barangay resolution.'))
        return redirect('admin_report_detail', pk=pk)
    mpdo_remarks = form.cleaned_data['mpdo_remarks']
    with transaction.atomic():
        resolution, created = BarangayResolution.objects.get_or_create(
            report=report,
            defaults={'requested_by': request.user, 'status': 'requested', 'mpdo_remarks': mpdo_remarks},
        )
        if created:
            record_resolution_activity(resolution, request.user, 'requested', remarks=mpdo_remarks)
        else:
            resolution = BarangayResolution.objects.select_for_update().get(pk=resolution.pk)
            if resolution.mpdo_remarks != mpdo_remarks or not resolution.requested_by_id:
                resolution.mpdo_remarks = mpdo_remarks
                if not resolution.requested_by_id:
                    resolution.requested_by = request.user
                resolution.save(update_fields=['mpdo_remarks', 'requested_by', 'updated_at'])
                record_resolution_activity(resolution, request.user, 'request_updated', resolution.status, mpdo_remarks)
    if created:
        messages.success(request, _('Barangay resolution request sent to the concerned barangay.'))
    else:
        messages.info(request, _('The existing barangay resolution request was updated with the latest MPDO remarks.'))
    return redirect('admin_report_detail', pk=pk)


@login_required
@role_required('admin')
@require_POST
def admin_update_status(request, pk):
    try:
        with transaction.atomic():
            report = get_object_or_404(Report.objects.select_for_update(), pk=pk)
            check_report_version(report, request.POST.get('report_version'))
            if report.status not in ADMIN_NEXT_STATUS:
                messages.error(request, _('Only reports forwarded by the barangay or already ongoing can be updated. Resolved and rejected reports are closed.'))
                return redirect('admin_report_detail', pk=pk)
            old_status, old_note = report.status, report.admin_note or ''
            form = AdminStatusForm(request.POST, instance=report)
            if not form.is_valid():
                messages.error(request, _('Choose an allowed status from the current workflow step.'))
                return redirect('admin_report_detail', pk=pk)
            report = form.save(commit=False)
            if report.status == old_status and (report.admin_note or '') == old_note:
                messages.info(request, _('No changes to save.'))
                return redirect('admin_report_detail', pk=pk)
            report.save(update_fields=['status', 'admin_note', 'updated_at'])
            log_action(report, request.user, 'status_update', old_status, report.status, report.admin_note)
    except ReportChanged:
        messages.error(request, _('This report has changed or the form is outdated. Reload the report and review the latest details before saving again.'))
        return redirect('admin_report_detail', pk=pk)
    messages.success(request, _('Report saved with status "%(status)s".') % {'status': report.get_status_display()})
    return redirect('admin_report_detail', pk=pk)


@login_required
@role_required('admin', refresh_priorities=True)
def admin_map(request):
    reports = Report.objects.filter(latitude__isnull=False, longitude__isnull=False)
    pins = [{
        'id':       r.pk,
        'title':    r.title,
        'category': r.short_category(),
        'priority': r.priority_level,
        'priority_label': r.get_priority_level_display(),
        'status':   r.status,
        'lat':      float(r.latitude),
        'lng':      float(r.longitude),
        'color':    r.priority_color(),
    } for r in reports]
    return render(request, 'reports/admin_map.html', {
        'pins': pins,
        'priority_choices': Report.PRIORITY_CHOICES[::-1],
    })


# ─── ANNOUNCEMENTS (ADMIN CRUD) ───────────────────────────────────────────────

@login_required
@role_required('admin')
def admin_announcements(request):
    return render(request, 'reports/admin_announcements.html',
                  {'announcements': Announcement.objects.all()})


@login_required
@role_required('admin')
def admin_ann_create(request):
    resolution = None
    initial = {}
    resolution_id = request.GET.get('resolution')
    if resolution_id:
        resolution = get_object_or_404(BarangayResolution, pk=resolution_id, status__in=['forwarded_mpdo', 'approved'])
        existing_post = Announcement.objects.filter(source_resolution=resolution).first()
        if existing_post:
            return redirect('admin_ann_edit', pk=existing_post.pk)
        initial = {
            'post_type': 'project',
            'title': resolution.project_name or resolution.report.title,
            'concerned_barangay': resolution.project_barangay or resolution.report.barangay,
            'location': resolution.project_location,
            'schedule_date': resolution.target_start_date,
            'project_budget': resolution.estimated_budget,
            'target_completion_date': resolution.target_completion_date,
            'municipal_status': 'Planned',
            'funding_status_remarks': resolution.funding_status_remarks,
            'content': resolution.project_description or resolution.report.description,
        }
    form = AnnouncementForm(request.POST or None, request.FILES or None, initial=initial)
    if resolution:
        form.fields['post_type'].disabled = True
    if request.method == 'POST' and form.is_valid():
        with transaction.atomic():
            if resolution:
                resolution = get_object_or_404(BarangayResolution.objects.select_for_update(), pk=resolution.pk)
                existing_post = Announcement.objects.filter(source_resolution=resolution).first()
                if existing_post:
                    return redirect('admin_ann_edit', pk=existing_post.pk)
                if resolution.status != 'forwarded_mpdo':
                    messages.error(request, _('This project is no longer waiting for publication. Review the report again.'))
                    return redirect('admin_report_detail', pk=resolution.report_id)
            ann = form.save(commit=False)
            ann.source_resolution = resolution
            ann.created_by = request.user
            ann._resolution_actor = request.user
            ann.is_active = ann.is_published
            ann.save()
        result = send_municipal_update_email(ann, request)
        if result['error']:
            messages.warning(request, _('Municipal information saved, but email notification failed: %(error)s') % {'error': result['error']})
        elif ann.is_published:
            messages.success(request, _('Municipal information published. Email notifications sent to %(count)s user(s).') % {'count': result['sent_count']})
        else:
            messages.success(request, _('Municipal information saved as draft.'))
        return redirect('admin_announcements')
    return render(request, 'reports/admin_ann_form.html', {'form': form, 'action': 'Create', 'resolution': resolution})


@login_required
@role_required('admin')
def admin_ann_edit(request, pk):
    ann  = get_object_or_404(Announcement, pk=pk)
    form = AnnouncementForm(request.POST or None, request.FILES or None, instance=ann)
    if ann.source_resolution_id:
        form.fields['post_type'].disabled = True
    if request.method == 'POST' and form.is_valid():
        with transaction.atomic():
            ann = form.save(commit=False)
            # Use the same lock order as project creation and Mayor decisions.
            if ann.source_resolution_id:
                BarangayResolution.objects.select_for_update().get(pk=ann.source_resolution_id)
            ann._resolution_actor = request.user
            ann.is_active = ann.is_published
            ann.save()
        result = send_municipal_update_email(ann, request)
        if result['error']:
            messages.warning(request, _('Municipal information updated, but email notification failed: %(error)s') % {'error': result['error']})
        elif ann.is_published and result['sent_count']:
            messages.success(request, _('Municipal information updated. Email notifications sent to %(count)s user(s).') % {'count': result['sent_count']})
        else:
            messages.success(request, _('Municipal information updated.'))
        return redirect('admin_announcements')
    return render(request, 'reports/admin_ann_form.html', {'form': form, 'action': 'Edit', 'ann': ann})


@login_required
@role_required('admin')
@require_POST
def admin_ann_delete(request, pk):
    with transaction.atomic():
        ann = get_object_or_404(Announcement, pk=pk)
        if ann.source_resolution_id:
            BarangayResolution.objects.select_for_update().get(pk=ann.source_resolution_id)
        ann._resolution_actor = request.user
        ann.delete()
    messages.success(request, _('Announcement deleted.'))
    return redirect('admin_announcements')


# ─── JSON API (analytics for Chart.js) ───────────────────────────────────────

@login_required
@role_required('admin', refresh_priorities=True)
def analytics_json(request):
    return JsonResponse({
        'categories': list(Report.objects.values('category').annotate(count=Count('id'))),
        'statuses':   list(Report.objects.values('status').annotate(count=Count('id'))),
        'priorities': list(Report.objects.values('priority_level').annotate(count=Count('id'))),
    })
