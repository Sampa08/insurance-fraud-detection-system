from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('claims', '0049_claim_driver_nrc_claim_driver_relationship_and_more'),
    ]

    operations = [
        # ClaimImage OCR fields
        migrations.AddField(
            model_name='claimimage',
            name='ocr_expiry_date',
            field=models.DateField(
                blank=True,
                null=True,
                help_text='Expiry date extracted from this licence image by OCR',
            ),
        ),
        migrations.AddField(
            model_name='claimimage',
            name='ocr_status',
            field=models.CharField(
                blank=True,
                default='',
                max_length=20,
                help_text='OCR result status: passed, failed, inconclusive, or empty if not scanned',
            ),
        ),
        migrations.AddField(
            model_name='claimimage',
            name='ocr_source',
            field=models.CharField(
                blank=True,
                default='',
                max_length=20,
                help_text="Which OCR engine produced the result: 'colab' or 'local'",
            ),
        ),
        # Claim OCR cache
        migrations.AddField(
            model_name='claim',
            name='ocr_cache',
            field=models.JSONField(
                blank=True,
                null=True,
                help_text='Cached OCR results per licence field (keyed by field name).',
            ),
        ),
    ]
