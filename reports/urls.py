from django.urls import path
from django.contrib.auth import views as auth_views
from . import views
from .forms import OwnPasswordChangeForm

urlpatterns = [
    # Public / Auth
    path('',          views.home,          name='home'),        # NEW: C.I.T.I.S.E.N. landing page
    path('report/',   views.landing_page,  name='landing'),    # your Report page (name unchanged)
    path('report/guest/', views.guest_report, name='guest_report'),
    path('report/barangay-lookup/', views.report_barangay_lookup, name='report_barangay_lookup'),
    path('updates/<int:pk>/', views.municipal_update_detail, name='municipal_update_detail'),
    path('login/',  views.login_view,    name='login'),
    path('logout/', views.logout_view,   name='logout'),
    path('register/', views.register_view, name='register'),
    path('account/', views.account_profile, name='account_profile'),
    path('notifications/', views.staff_notifications, name='staff_notifications'),
    path('notifications/read/', views.read_staff_notifications, name='read_staff_notifications'),
    path('notifications/<int:pk>/open/', views.open_staff_notification, name='open_staff_notification'),
    path('account/password/', auth_views.PasswordChangeView.as_view(
        template_name='reports/account/password_change_form.html', success_url='/account/',
        form_class=OwnPasswordChangeForm,
    ), name='password_change'),
    path('password/reset/', views.password_reset_request, name='password_reset'),
    path('password/reset/sent/', auth_views.PasswordResetDoneView.as_view(
        template_name='reports/account/password_reset_done.html',
    ), name='password_reset_done'),
    path('password/reset/<uidb64>/<token>/', views.AccountPasswordResetConfirmView.as_view(
        template_name='reports/account/password_reset_confirm.html', success_url='/password/reset/complete/',
    ), name='password_reset_confirm'),
    path('password/reset/complete/', auth_views.PasswordResetCompleteView.as_view(
        template_name='reports/account/password_reset_complete.html',
    ), name='password_reset_complete'),

# Citizen
    path('citizen/',               views.citizen_dashboard,   name='citizen_dashboard'),
    path('citizen/submit/',        views.citizen_submit,       name='citizen_submit'),
    path('citizen/reports/',       views.citizen_my_reports, name='citizen_my_reports'),
    path('citizen/reports/<int:pk>/edit/', views.citizen_report_edit, name='citizen_report_edit'),
    path('citizen/reports/<int:pk>/delete/', views.citizen_report_delete, name='citizen_report_delete'),
    path('citizen/reports/<int:pk>/', views.citizen_report_detail, name='citizen_report_detail'),
    path('citizen/announcements/', views.citizen_announcements, name='citizen_announcements'),

# Barangay
    path('barangay/',                        views.brgy_dashboard,      name='brgy_dashboard'),
    path('barangay/announcements/',          views.brgy_announcements,  name='brgy_announcements'),
    path('barangay/validate/',               views.brgy_validate_list,  name='brgy_validate_list'),
    path('barangay/validate/<int:pk>/',      views.brgy_report_detail,  name='brgy_report_detail'),
    path('barangay/validate/<int:pk>/approve/', views.brgy_do_validate, name='brgy_do_validate'),
    path('barangay/validate/<int:pk>/reject/',  views.brgy_do_reject,   name='brgy_do_reject'),
    path('barangay/forwarded/',              views.brgy_forwarded,      name='brgy_forwarded'),
    path('barangay/rejected/',               views.brgy_rejected,       name='brgy_rejected'),
    path('barangay/resolutions/',            views.brgy_resolutions,    name='brgy_resolutions'),
    path('barangay/resolutions/<int:pk>/',    views.brgy_resolution_detail, name='brgy_resolution_detail'),
    path('barangay/log/',                    views.brgy_activity_log,   name='brgy_activity_log'),

# Office of the Mayor
    path('mayor/',                            views.mayor_dashboard,          name='mayor_dashboard'),
    path('mayor/resolutions/<int:pk>/',       views.mayor_resolution_detail,  name='mayor_resolution_detail'),

# Admin
    path('admin-lgu/',                              views.admin_dashboard,    name='admin_dashboard'),
    path('admin-lgu/users/',                        views.admin_users, name='admin_users'),
    path('admin-lgu/users/create/',                 views.admin_user_create, name='admin_user_create'),
    path('admin-lgu/users/<int:pk>/edit/',           views.admin_user_edit, name='admin_user_edit'),
    path('admin-lgu/users/<int:pk>/password/',       views.admin_user_password, name='admin_user_password'),
    path('admin-lgu/users/<int:pk>/status/',         views.admin_user_status, name='admin_user_status'),
    path('admin-lgu/activity/',                     views.admin_activity, name='admin_activity'),
    path('admin-lgu/reports/',                      views.admin_all_reports,  name='admin_all_reports'),
    path('admin-lgu/reports/<int:pk>/',             views.admin_report_detail, name='admin_report_detail'),
    path('admin-lgu/reports/<int:pk>/request-resolution/', views.admin_request_resolution, name='admin_request_resolution'),
    path('admin-lgu/reports/<int:pk>/status/',      views.admin_update_status, name='admin_update_status'),
    path('admin-lgu/map/',                          views.admin_map,           name='admin_map'),
    path('admin-lgu/announcements/',                views.admin_announcements, name='admin_announcements'),
    path('admin-lgu/announcements/create/',         views.admin_ann_create,    name='admin_ann_create'),
    path('admin-lgu/announcements/<int:pk>/edit/',  views.admin_ann_edit,      name='admin_ann_edit'),
    path('admin-lgu/announcements/<int:pk>/delete/', views.admin_ann_delete,   name='admin_ann_delete'),
    path('admin-lgu/analytics/',                    views.analytics_json,      name='analytics_json'),
]
