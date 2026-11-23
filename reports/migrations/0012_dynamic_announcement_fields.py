from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('reports', '0011_mayor_decision_support_notifications'),
    ]

    operations = [
        migrations.AddField(
            model_name='announcement',
            name='target_beneficiaries',
            field=models.TextField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='announcement',
            name='requirements',
            field=models.TextField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='announcement',
            name='contact_person',
            field=models.CharField(blank=True, max_length=255, null=True),
        ),
        migrations.AddField(
            model_name='announcement',
            name='start_time',
            field=models.TimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='announcement',
            name='end_time',
            field=models.TimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='announcement',
            name='organizer',
            field=models.CharField(blank=True, max_length=255, null=True),
        ),
        migrations.AddField(
            model_name='announcement',
            name='funding_status_remarks',
            field=models.TextField(blank=True, null=True),
        ),
    ]
