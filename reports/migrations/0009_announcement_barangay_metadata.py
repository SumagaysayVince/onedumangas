from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('reports', '0008_report_location_impact'),
    ]

    operations = [
        migrations.AlterField(
            model_name='announcement',
            name='post_type',
            field=models.CharField(
                choices=[
                    ('program', 'Program'),
                    ('event', 'Event'),
                    ('project', 'Development Project'),
                ],
                default='program',
                max_length=30,
            ),
        ),
        migrations.AddField(
            model_name='announcement',
            name='concerned_barangay',
            field=models.CharField(blank=True, max_length=100, null=True),
        ),
        migrations.AddField(
            model_name='announcement',
            name='location',
            field=models.CharField(blank=True, max_length=255, null=True),
        ),
        migrations.AddField(
            model_name='announcement',
            name='schedule_date',
            field=models.DateField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='announcement',
            name='project_budget',
            field=models.DecimalField(blank=True, decimal_places=2, max_digits=12, null=True),
        ),
        migrations.AddField(
            model_name='announcement',
            name='target_completion_date',
            field=models.DateField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='announcement',
            name='municipal_status',
            field=models.CharField(blank=True, max_length=100, null=True),
        ),
    ]
