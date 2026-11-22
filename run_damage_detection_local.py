"""
Run damage detection locally against Railway's Postgres database.
Images are downloaded from R2, processed locally (plenty of RAM),
and results + annotated images are saved back to Railway's DB and R2.

Usage:
    cd "INSURANCE FRAUD DETECTION SYSTEM v2"
    DATABASE_URL="postgresql://postgres:sHLUeINbXSUUEyYkAeamUNeDSQwCkEVs@sakura.proxy.rlwy.net:55132/railway" \
    USE_S3=True \
    AWS_ACCESS_KEY_ID=12041a1c619475ea4cd73a4154fa499b \
    AWS_SECRET_ACCESS_KEY=c6a74cb5b831c6fbadfb3db15195deeb80a2477910e03c2677ac7842b7de50a5 \
    AWS_STORAGE_BUCKET_NAME=fraudguard-media \
    AWS_S3_REGION_NAME=auto \
    AWS_S3_ENDPOINT_URL=https://0183221ac41d6300a4d6893ba1422595.r2.cloudflarestorage.com \
    AWS_S3_PUBLIC_URL=https://pub-cdfb1ee6e97948a4b950ff4c94c5a0bc.r2.dev \
    python run_damage_detection_local.py
"""
import os
import sys
import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'fraud_detection_system.settings')
django.setup()

import gc
import tempfile
from django.core.files.base import ContentFile
from claims.models import ClaimImage
from claims.damage_detection import detect_damages, generate_annotated_image, generate_cropped_and_annotated


def _to_local_path(image_field):
    try:
        path = image_field.path
        return path, False
    except (NotImplementedError, AttributeError, ValueError):
        suffix = os.path.splitext(image_field.name)[1] or '.jpg'
        tmp = tempfile.NamedTemporaryFile(delete=False, suffix=suffix)
        try:
            image_field.open('rb')
            tmp.write(image_field.read())
            image_field.close()
        finally:
            tmp.close()
        return tmp.name, True


def main():
    qs = ClaimImage.objects.filter(image__isnull=False).select_related('claim').order_by('pk')
    total = qs.count()
    print(f'Processing {total} images...')

    done = 0
    errors = 0
    batch_size = 10
    offset = 0

    while offset < total:
        chunk = list(qs[offset: offset + batch_size])
        if not chunk:
            break

        for img in chunk:
            tmp_path = None
            try:
                image_path, is_tmp = _to_local_path(img.image)
                if is_tmp:
                    tmp_path = image_path

                print(f'  [{done+1}/{total}] {img.claim.claim_number} pk={img.pk}... ', end='', flush=True)

                detections, vehicle_bbox = detect_damages(image_path)
                ClaimImage.objects.filter(pk=img.pk).update(detected_damages=detections)

                if detections:
                    annotated_bytes = generate_annotated_image(image_path, detections)
                    if annotated_bytes:
                        orig_name = os.path.basename(img.image.name)
                        stem, _ = os.path.splitext(orig_name)
                        live = ClaimImage.objects.get(pk=img.pk)
                        live.annotated_image.save(f'{stem}_annotated.jpg', ContentFile(annotated_bytes), save=True)

                    crop_result = generate_cropped_and_annotated(image_path, detections, vehicle_bbox=vehicle_bbox)
                    if crop_result:
                        live = ClaimImage.objects.get(pk=img.pk)
                        orig_name = os.path.basename(img.image.name)
                        stem, _ = os.path.splitext(orig_name)
                        if crop_result.get('cropped'):
                            live.cropped_image.save(f'{stem}_cropped.jpg', ContentFile(crop_result['cropped']), save=True)
                        if crop_result.get('cropped_annotated'):
                            live.cropped_annotated_image.save(f'{stem}_cropped_annotated.jpg', ContentFile(crop_result['cropped_annotated']), save=True)

                    print(f'{len(detections)} detection(s)')
                else:
                    ClaimImage.objects.filter(pk=img.pk).update(annotated_image='')
                    print('0 detections')

                done += 1

            except Exception as e:
                errors += 1
                print(f'ERROR: {e}')
            finally:
                if tmp_path and os.path.exists(tmp_path):
                    os.unlink(tmp_path)
                gc.collect()

        offset += batch_size
        print(f'  [chunk done — {offset}/{total}]')
        gc.collect()

    print(f'\nDone. Processed {done}/{total}. Errors: {errors}.')


if __name__ == '__main__':
    main()
