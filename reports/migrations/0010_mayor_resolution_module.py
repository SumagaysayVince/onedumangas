from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ('reports', '0009_announcement_barangay_metadata'),
    ]

    operations = [
        migrations.AlterField(
            model_name='user',
            name='role',
            field=models.CharField(
                choices=[
                    ('citizen', 'Citizen'),
                    ('barangay', 'Barangay Official'),
                    ('admin', 'LGU Admin'),
                    ('mayor', "Mayor's Office"),
                ],
                default='citizen',
                max_length=20,
            ),
        ),
        migrations.CreateModel(
            name='BarangayResolution',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('status', models.CharField(
                    choices=[
                        ('requested', 'Resolution Requested from Barangay'),
                        ('pending_mayor', 'Pending Mayor Review'),
                        ('approved', 'Approved'),
                        ('denied', 'Denied'),
                        ('returned', 'Returned for Revision'),
                        ('forwarded_mpdo', 'Forwarded to MPDO for Project Posting'),
                    ],
                    default='requested',
                    max_length=30,
                )),
                ('resolution_title', models.CharField(blank=True, max_length=255, null=True)),
                ('resolution_number', models.CharField(blank=True, max_length=100, null=True)),
                ('resolution_details', models.TextField(blank=True, null=True)),
                ('resolution_document', models.FileField(blank=True, null=True, upload_to='resolutions/')),
                ('submitted_at', models.DateTimeField(blank=True, null=True)),
                ('mayor_decision', models.CharField(
                    blank=True,
                    choices=[
                        ('approved', 'Approved'),
                        ('denied', 'Denied'),
                        ('returned', 'Returned for Revision'),
                    ],
                    max_length=20,
                    null=True,
                )),
                ('mayor_remarks', models.TextField(blank=True, null=True)),
                ('decided_at', models.DateTimeField(blank=True, null=True)),
                ('project_name', models.CharField(blank=True, max_length=255, null=True)),
                ('project_barangay', models.CharField(blank=True, max_length=100, null=True)),
                ('project_location', models.CharField(blank=True, max_length=255, null=True)),
                ('project_description', models.TextField(blank=True, null=True)),
                ('estimated_budget', models.DecimalField(blank=True, decimal_places=2, max_digits=12, null=True)),
                ('target_start_date', models.DateField(blank=True, null=True)),
                ('target_completion_date', models.DateField(blank=True, null=True)),
                ('funding_status_remarks', models.TextField(blank=True, null=True)),
                ('forwarded_to_mpdo_at', models.DateTimeField(blank=True, null=True)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('report', models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, related_name='resolution', to='reports.report')),
                ('requested_by', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='requested_resolutions', to=settings.AUTH_USER_MODEL)),
                ('reviewed_by', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='reviewed_resolutions', to=settings.AUTH_USER_MODEL)),
                ('submitted_by', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='submitted_resolutions', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'ordering': ['-updated_at'],
            },
        ),
    ]
