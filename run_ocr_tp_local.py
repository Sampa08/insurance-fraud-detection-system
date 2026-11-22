"""
Backfill OCR for third party driver's licence fields on Railway.
Run locally against Railway's Postgres so OCR.space API calls work
without Railway's firewall restrictions.

Usage:
    DATABASE_URL="postgresql://postgres:sHLUeINbXSUUEyYkAeamUNeDSQwCkEVs@sakura.proxy.rlwy.net:55132/railway" \
    USE_S3=True \
    AWS_ACCESS_KEY_ID=12041a1c619475ea4cd73a4154fa499b \
    AWS_SECRET_ACCESS_KEY=c6a74cb5b831c6fbadfb3db15195deeb80a2477910e03c2677ac7842b7de50a5 \
    AWS_STORAGE_BUCKET_NAME=fraudguard-media \
    AWS_S3_REGION_NAME=auto \
    AWS_S3_ENDPOINT_URL=https://0183221ac41d6300a4d6893ba1422595.r2.cloudflarestorage.com \
    AWS_S3_PUBLIC_URL=https://pub-cdfb1ee6e97948a4b950ff4c94c5a0bc.r2.dev \
    python run_ocr_tp_local.py
"""
import os
import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'fraud_detection_system.settings')
django.setup()

from claims.models import Claim
from claims.ocr_utils import validate_license_expiry

TP_FIELDS = [
    ('third_party_drivers_license_front', "Third Party Driver's License Front"),
    ('third_party_drivers_license_back',  "Third Party Driver's License Back"),
]

claims = Claim.objects.exclude(
    third_party_drivers_license_front=None
).exclude(
    third_party_drivers_license_front=''
)

total = claims.count()
print(f'Processing {total} claims with third party licence images...')

done = 0
for claim in claims:
    cache = dict(claim.ocr_cache or {})
    updated = False

    for field, label in TP_FIELDS:
        image_field = getattr(claim, field, None)
        if not image_field:
            continue

        # Skip if already cached
        if cache.get(field) and isinstance(cache[field], dict) and cache[field].get('status'):
            print(f'  [{done+1}/{total}] {claim.claim_number} {field}: already cached ({cache[field]["status"]})')
            continue

        try:
            print(f'  [{done+1}/{total}] {claim.claim_number} {field}... ', end='', flush=True)
            result = validate_license_expiry(image_field)
            if result:
                expiry = result.get('expiry_date')
                expiry_str = expiry.strftime('%Y-%m-%d') if expiry else None
                cache[field] = {
                    'label':       label,
                    'status':      result.get('status', 'inconclusive'),
                    'expiry_date': expiry_str,
                    'ocr_source':  result.get('ocr_source', 'ocrspace'),
                    'message':     result.get('message', ''),
                }
                updated = True
                print(f"{result.get('status')} expiry={expiry_str}")
            else:
                print('no result')
        except Exception as e:
            print(f'ERROR: {e}')

    if updated:
        Claim.objects.filter(pk=claim.pk).update(ocr_cache=cache)

    done += 1

print(f'\nDone. Processed {done}/{total} claims.')
