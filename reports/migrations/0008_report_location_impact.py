from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('reports', '0007_report_brgy_validation_photo'),
    ]

    operations = [
        migrations.AddField(
            model_name='report',
            name='location_impact',
            field=models.PositiveSmallIntegerField(
                blank=True,
                choices=[
                    (1, 'Low Impact (1)'),
                    (2, 'Moderate Impact (2)'),
                    (3, 'High Impact (3)'),
                ],
                null=True,
            ),
        ),
    ]
