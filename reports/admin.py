from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin
from django.contrib.auth.forms import UserChangeForm
from django.core.exceptions import PermissionDenied
from .models import User, Report, Announcement, AdminAction, BarangayResolution, BarangayNotification
from .notifications import send_municipal_update_email
from .forms import AccountEmailFormMixin, ReportAdminForm


class MaintenanceUserChangeForm(AccountEmailFormMixin, UserChangeForm):
    class Meta(UserChangeForm.Meta):
        model = User


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    form = MaintenanceUserChangeForm
    list_display  = ['username', 'email', 'role', 'barangay', 'receive_email_notifications', 'is_active']
    list_filter   = ['role', 'receive_email_notifications', 'is_active']
    search_fields = ['username', 'email']
    fieldsets     = BaseUserAdmin.fieldsets + (
        ('One Dumangas', {'fields': ('role', 'barangay', 'phone', 'receive_email_notifications')}),
    )
    add_fieldsets = BaseUserAdmin.add_fieldsets + (
        ('One Dumangas', {'fields': ('role', 'barangay', 'phone', 'receive_email_notifications')}),
    )

    def get_queryset(self, request):
        return super().get_queryset(request).exclude(role='citizen')

    def has_module_permission(self, request):
        return request.user.is_superuser

    def has_view_permission(self, request, obj=None):
        return request.user.is_superuser and (obj is None or obj.role != 'citizen')

    def has_add_permission(self, request):
        return request.user.is_superuser

    def has_change_permission(self, request, obj=None):
        return request.user.is_superuser and (obj is None or obj.role != 'citizen')

    def has_delete_permission(self, request, obj=None):
        return False

    def get_readonly_fields(self, request, obj=None):
        return (*super().get_readonly_fields(request, obj), 'is_active', 'receive_email_notifications')

    def user_change_password(self, request, id, form_url=''):
        raise PermissionDenied('Use an emailed recovery link or change your own password in My account.')

    def get_form(self, request, obj=None, **kwargs):
        form = super().get_form(request, obj, **kwargs)
        if 'role' in form.base_fields:
            form.base_fields['role'].choices = [choice for choice in User.ROLE_CHOICES if choice[0] != 'citizen']
        return form


@admin.register(Report)
class ReportAdmin(admin.ModelAdmin):
    form = ReportAdminForm
    list_display    = ['title', 'anonymous_reporter', 'category', 'location_impact', 'priority_level', 'priority_score', 'status', 'barangay', 'photo', 'created_at']
    list_filter     = ['status', 'priority_level', 'category', 'location_impact']
    search_fields   = ['title']
    readonly_fields = ['priority_score', 'priority_level', 'validated_by_name']
    ordering        = ['-priority_score', '-created_at']

    @admin.display(description='Reporter')
    def anonymous_reporter(self, obj):
        return 'Anonymous'


@admin.register(Announcement)
class AnnouncementAdmin(admin.ModelAdmin):
    list_display = [
        'title', 'post_type', 'concerned_barangay', 'location',
        'municipal_status', 'image', 'created_by', 'is_published',
        'email_notification_sent', 'created_at',
    ]
    list_filter  = ['post_type', 'concerned_barangay', 'municipal_status', 'is_published', 'email_notification_sent']
    readonly_fields = ['email_notification_sent']
    fieldsets = (
        ('Announcement', {
            'fields': (
                'post_type', 'title', 'content', 'image', 'concerned_barangay',
                'location', 'schedule_date', 'is_published',
            )
        }),
        ('Program Details', {
            'fields': ('target_beneficiaries', 'requirements', 'contact_person'),
        }),
        ('Event Details', {
            'fields': ('start_time', 'end_time', 'organizer'),
        }),
        ('Development Project Details', {
            'fields': (
                'project_budget', 'target_completion_date',
                'municipal_status', 'funding_status_remarks',
            ),
        }),
        ('System', {
            'fields': ('created_by', 'email_notification_sent'),
        }),
    )

    def save_model(self, request, obj, form, change):
        obj._resolution_actor = request.user
        if not obj.created_by_id:
            obj.created_by = request.user
        obj.is_active = obj.is_published
        super().save_model(request, obj, form, change)
        send_municipal_update_email(obj, request)


@admin.register(BarangayResolution)
class BarangayResolutionAdmin(admin.ModelAdmin):
    list_display = ['report', 'status', 'submitted_by', 'reviewed_by', 'submitted_at', 'updated_at']
    list_filter = ['status', 'mayor_decision', 'submitted_at', 'updated_at']
    search_fields = ['report__title', 'report__barangay', 'resolution_title', 'resolution_number']
    readonly_fields = ['created_at', 'updated_at']


@admin.register(BarangayNotification)
class BarangayNotificationAdmin(admin.ModelAdmin):
    list_display = ['title', 'recipient_barangay', 'notification_type', 'is_read', 'created_at']
    list_filter = ['notification_type', 'recipient_barangay', 'is_read', 'created_at']
    search_fields = ['title', 'message', 'recipient_barangay', 'resolution__report__title']
    readonly_fields = ['created_at']


@admin.register(AdminAction)
class AdminActionAdmin(admin.ModelAdmin):
    list_display = ['report', 'actor', 'action_type', 'old_status', 'new_status', 'created_at']
    list_filter  = ['action_type']
