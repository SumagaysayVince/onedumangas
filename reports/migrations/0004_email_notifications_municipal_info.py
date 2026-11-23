# Generated manually for municipal information email notifications.

from django.db import migrations, models


def copy_active_to_published(apps, schema_editor):
    Announcement = apps.get_model('reports', 'Announcement')
    for post in Announcement.objects.all():
        post.is_published = post.is_active
        post.save(update_fields=['is_published'])


def noop_reverse(apps, schema_editor):
    pass


class Migration(migrations.Migration):

    dependencies = [
        ('reports', '0003_alter_report_citizen'),
    ]

    operations = [
        migrations.AddField(
            model_name='user',
            name='receive_email_notifications',
            field=models.BooleanField(default=True),
        ),
        migrations.AddField(
            model_name='announcement',
            name='post_type',
            field=models.CharField(
                choices=[
                    ('program', 'Municipal Program'),
                    ('event', 'Municipal Event'),
                    ('project_update', 'Development Project Update'),
                    ('announcement', 'Official Announcement'),
                    ('advisory', 'Urgent LGU Advisory'),
                ],
                default='announcement',
                max_length=30,
            ),
        ),
        migrations.AddField(
            model_name='announcement',
            name='is_published',
            field=models.BooleanField(default=True),
        ),
        migrations.AddField(
            model_name='announcement',
            name='email_notification_sent',
            field=models.BooleanField(default=False),
        ),
        migrations.RunPython(copy_active_to_published, noop_reverse),
    ]
