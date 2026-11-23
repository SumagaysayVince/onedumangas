from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('reports', '0006_alter_announcement_post_type'),
    ]

    operations = [
        migrations.AddField(
            model_name='report',
            name='brgy_validation_photo',
            field=models.ImageField(blank=True, null=True, upload_to='reports/barangay_validation/'),
        ),
    ]
