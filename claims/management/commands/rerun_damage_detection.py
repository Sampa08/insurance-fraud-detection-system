"""
Management command to re-run damage detection on all existing claim images
using the new two-stage pipeline (vehicle crop → damage detection).

Works with both local filesystem and S3/R2 storage backends.

Usage:
    python manage.py rerun_damage_detection
    python manage.py rerun_damage_detection --claim-id 42   # single claim
    python manage.py rerun_damage_detection --force          # overwrite all, even if already detected
"""
import os
import tempfile
from django.core.management.base import BaseCommand
from django.core.files.base import ContentFile


def _to_local_path(image_field):
    """Download image to a temp file if on S3/R2, otherwise return local path."""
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


class Command(BaseCommand):
    help = 'Re-run damage detection on existing claim images using the improved two-stage pipeline'

    def add_arguments(self, parser):
        parser.add_argument(
            '--claim-id', type=int, default=None,
            help='Only re-process images for a specific claim pk'
        )
        parser.add_argument(
            '--force', action='store_true', default=False,
            help='Re-process even images that already have detections'
        )
        parser.add_argument(
            '--batch', type=int, default=10,
            help='Process N images per memory-safe chunk (default: 10)'
        )
        parser.add_argument(
            '--offset', type=int, default=0,
            help='Skip the first N images'
        )

    def handle(self, *args, **options):
        from claims.models import ClaimImage
        from claims.damage_detection import detect_damages, generate_annotated_image, generate_cropped_and_annotated
        import gc

        claim_id = options['claim_id']
        force = options['force']
        batch_size = options['batch']
        start_offset = options['offset']

        qs = ClaimImage.objects.filter(image__isnull=False).select_related('claim').order_by('pk')
        if claim_id:
            qs = qs.filter(claim_id=claim_id)
        if not force:
            qs = qs.filter(detected_damages=[])

        total = qs.count()
        if total == 0:
            self.stdout.write(self.style.WARNING(
                'No images to process. Use --force to re-process images that already have detections.'
            ))
            return

        self.stdout.write(f'Processing {total} image(s) in chunks of {batch_size}...\n')

        done = 0
        errors = 0
        offset = start_offset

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

                    self.stdout.write(
                        f'  [{done+1}/{total}] Claim {img.claim.claim_number} | pk={img.pk}... ',
                        ending=''
                    )
                    self.stdout.flush()

                    detections, vehicle_bbox = detect_damages(image_path)
                    ClaimImage.objects.filter(pk=img.pk).update(detected_damages=detections)

                    if detections:
                        annotated_bytes = generate_annotated_image(image_path, detections)
                        if annotated_bytes:
                            orig_name = os.path.basename(img.image.name)
                            stem, _ = os.path.splitext(orig_name)
                            live = ClaimImage.objects.get(pk=img.pk)
                            live.annotated_image.save(
                                f'{stem}_annotated.jpg',
                                ContentFile(annotated_bytes),
                                save=True,
                            )

                        crop_result = generate_cropped_and_annotated(image_path, detections, vehicle_bbox=vehicle_bbox)
                        if crop_result:
                            live = ClaimImage.objects.get(pk=img.pk)
                            orig_name = os.path.basename(img.image.name)
                            stem, _ = os.path.splitext(orig_name)
                            if crop_result.get('cropped'):
                                live.cropped_image.save(
                                    f'{stem}_cropped.jpg',
                                    ContentFile(crop_result['cropped']),
                                    save=True,
                                )
                            if crop_result.get('cropped_annotated'):
                                live.cropped_annotated_image.save(
                                    f'{stem}_cropped_annotated.jpg',
                                    ContentFile(crop_result['cropped_annotated']),
                                    save=True,
                                )

                        self.stdout.write(self.style.SUCCESS(f'{len(detections)} detection(s)'))
                    else:
                        ClaimImage.objects.filter(pk=img.pk).update(annotated_image='')
                        self.stdout.write(self.style.WARNING('0 detections'))

                    done += 1

                except Exception as e:
                    errors += 1
                    self.stdout.write(self.style.ERROR(f'ERROR: {e}'))
                finally:
                    if tmp_path and os.path.exists(tmp_path):
                        os.unlink(tmp_path)
                    gc.collect()

            offset += batch_size
            self.stdout.write(f'  [chunk done — offset now {offset}/{total}]')
            gc.collect()

        self.stdout.write('')
        self.stdout.write(self.style.SUCCESS(
            f'Done. Processed {done}/{total} image(s). Errors: {errors}.'
        ))
