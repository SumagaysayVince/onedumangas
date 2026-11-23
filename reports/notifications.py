from smtplib import SMTPException

from django.conf import settings
from django.core.mail import EmailMultiAlternatives, get_connection
from django.template.defaultfilters import truncatewords
from django.urls import reverse
from django.utils import timezone
from django.utils.html import escape
from django.utils.translation import override

from .models import User, BarangayNotification


def _absolute_update_url(post, request=None):
    path = reverse('municipal_update_detail', args=[post.pk])
    if request is not None:
        return request.build_absolute_uri(path)
    return f"{settings.SITE_URL.rstrip('/')}{path}"


def _absolute_media_url(url, request=None):
    if request is not None:
        return request.build_absolute_uri(url)
    return f"{settings.SITE_URL.rstrip('/')}{url}"


def send_municipal_update_email(post, request=None):
    """
    Send municipal information email notifications once per published post.
    Report status changes intentionally do not use this function.
    """
    if not post.is_published:
        return {'sent_count': 0, 'skipped': 'not_published', 'error': None}
    if post.email_notification_sent:
        return {'sent_count': 0, 'skipped': 'already_sent', 'error': None}

    recipients = User.objects.filter(
        is_active=True,
        receive_email_notifications=True,
    ).exclude(email__isnull=True).exclude(email='')

    update_url = _absolute_update_url(post, request)
    image_url = _absolute_media_url(post.image.url, request) if post.image else ''
    image_html = (
        f'<img src="{escape(image_url)}" alt="" '
        'style="display:block;width:100%;max-height:260px;object-fit:cover;border-bottom:1px solid #dbe3ef">'
        if image_url else ''
    )
    subject = f'New Municipal Update: {post.title}'
    excerpt = truncatewords(post.content, 35)
    date_posted = timezone.localtime(post.created_at).strftime('%B %d, %Y')
    post_type = post.get_post_type_display()

    messages = []
    from_email = settings.DEFAULT_FROM_EMAIL

    for user in recipients:
        name = user.get_full_name() or user.username
        text_body = (
            f'Dear {name},\n\n'
            f'The Municipality of Dumangas has published a new {post_type.lower()}.\n\n'
            f'Title: {post.title}\n'
            f'Date posted: {date_posted}\n\n'
            f'{excerpt}\n\n'
            f'View the full update here: {update_url}\n\n'
            'Thank you,\n'
            'LGU Dumangas'
        )
        html_body = f"""
        <div style="font-family:Arial,sans-serif;background:#f4f6f8;padding:24px;color:#2d3442">
          <div style="max-width:640px;margin:0 auto;background:#ffffff;border:1px solid #dbe3ef;border-radius:8px;overflow:hidden">
            <div style="background:#1a237e;color:#ffffff;padding:18px 22px">
              <div style="font-size:18px;font-weight:700">Municipality of Dumangas</div>
              <div style="font-size:12px;opacity:.85">Official Municipal Information Update</div>
            </div>
            {image_html}
            <div style="padding:22px">
              <p style="margin:0 0 14px">Dear {escape(name)},</p>
              <p style="margin:0 0 14px">A new <strong>{escape(post_type)}</strong> has been published in the One Dumangas system.</p>
              <h1 style="font-size:20px;line-height:1.3;margin:0 0 8px;color:#1a237e">{escape(post.title)}</h1>
              <div style="font-size:12px;color:#5a6475;margin-bottom:14px">Date posted: {escape(date_posted)}</div>
              <p style="font-size:14px;line-height:1.6;margin:0 0 18px;color:#2d3442">{escape(excerpt)}</p>
              <a href="{escape(update_url)}" style="display:inline-block;background:#1a56a0;color:#ffffff;text-decoration:none;padding:10px 16px;border-radius:6px;font-weight:700">
                View Full Update
              </a>
              <p style="margin:22px 0 0;font-size:13px;color:#5a6475">Thank you,<br>LGU Dumangas</p>
            </div>
          </div>
        </div>
        """
        message = EmailMultiAlternatives(subject, text_body, from_email, [user.email])
        message.attach_alternative(html_body, 'text/html')
        messages.append(message)

    try:
        sent_count = 0
        if messages:
            connection = get_connection()
            sent_count = connection.send_messages(messages) or 0
        post.email_notification_sent = True
        post.save(update_fields=['email_notification_sent'])
        return {'sent_count': sent_count, 'skipped': None, 'error': None}
    except (SMTPException, OSError, Exception) as exc:
        return {'sent_count': 0, 'skipped': None, 'error': str(exc)}


def create_barangay_mayor_decision_notification(resolution):
    """
    Create an in-app notification for the concerned barangay only.
    Mayor decision updates intentionally do not send email.
    """
    barangay = (
        resolution.report.barangay
        or resolution.project_barangay
        or ''
    ).strip()
    if not barangay or not resolution.mayor_decision:
        return None

    with override(settings.LANGUAGE_CODE):
        decision = resolution.get_mayor_decision_display()
        status = resolution.get_status_display()
    title = f"Mayor decision: {decision}"
    message = (
        f'The Office of the Mayor marked the barangay resolution for '
        f'"{resolution.report.title}" as {decision}. '
        f'Current status: {status}.'
    )
    if resolution.mayor_remarks:
        message = f'{message} Remarks: {resolution.mayor_remarks}'

    return BarangayNotification.objects.create(
        recipient_barangay=barangay,
        resolution=resolution,
        notification_type='mayor_decision',
        title=title,
        message=message,
    )
