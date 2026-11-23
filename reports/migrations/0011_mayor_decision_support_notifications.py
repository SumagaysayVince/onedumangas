from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ('reports', '0010_mayor_resolution_module'),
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
                    ('mayor', 'Office of the Mayor'),
                ],
                default='citizen',
                max_length=20,
            ),
        ),
        migrations.AddField(
            model_name='barangayresolution',
            name='mpdo_remarks',
            field=models.TextField(blank=True, null=True),
        ),
        migrations.CreateModel(
            name='BarangayNotification',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('recipient_barangay', models.CharField(max_length=100)),
                ('notification_type', models.CharField(choices=[('mayor_decision', 'Office of the Mayor Decision')], default='mayor_decision', max_length=30)),
                ('title', models.CharField(max_length=255)),
                ('message', models.TextField()),
                ('is_read', models.BooleanField(default=False)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('resolution', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE, related_name='notifications', to='reports.barangayresolution')),
            ],
            options={
                'ordering': ['-created_at'],
            },
        ),
    ]
