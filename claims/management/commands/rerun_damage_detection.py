"""
Management command to re-run damage detection on all existing claim images
using the new two-stage pipeline (vehicle crop → damage detection).

Usage:
    python manage.py rerun_damage_detection
    python manage.py rerun_damage_detection --claim-id 42   # single claim
    python manage.py rerun_damage_detection --force          # overwrite all, even if already detected
"""
import os
from django.core.management.base import BaseCommand
from django.core.files.base import ContentFile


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

    def handle(self, *args, **options):
        from claims.models import ClaimImage
        from claims.damage_detection import detect_damages, generate_annotated_image

        claim_id = options['claim_id']
        force = options['force']

        qs = ClaimImage.objects.filter(image__isnull=False).select_related('claim')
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

        self.stdout.write(f'Processing {total} image(s)...\n')

        done = 0
        errors = 0

        for img in qs.iterator():
            try:
                image_path = img.image.path
                if not os.path.exists(image_path):
                    self.stdout.write(self.style.WARNING(f'  [SKIP] pk={img.pk} — file not found'))
                    continue

                self.stdout.write(f'  [{done+1}/{total}] Claim {img.claim.claim_number} | image pk={img.pk}... ', ending='')
                self.stdout.flush()

                detections, vehicle_bbox = detect_damages(image_path)
                ClaimImage.objects.filter(pk=img.pk).update(detected_damages=detections)

                # Regenerate annotated image
                if detections:
                    annotated_bytes = generate_annotated_image(image_path, detections)
                    if annotated_bytes:
                        orig_name = os.path.basename(image_path)
                        stem, _ = os.path.splitext(orig_name)
                        annotated_filename = f'{stem}_annotated.jpg'
                        live = ClaimImage.objects.get(pk=img.pk)
                        live.annotated_image.save(
                            annotated_filename,
                            ContentFile(annotated_bytes),
                            save=True,
                        )

                    # Also regenerate cropped images
                    crop_result = generate_cropped_and_annotated(image_path, detections, vehicle_bbox=vehicle_bbox)
                    if crop_result:
                        live = ClaimImage.objects.get(pk=img.pk)
                        orig_name = os.path.basename(image_path)
                        stem, _ = os.path.splitext(orig_name)
                        if crop_result.get('cropped'):
                            live.cropped_image.save(f'{stem}_cropped.jpg', ContentFile(crop_result['cropped']), save=True)
                        if crop_result.get('cropped_annotated'):
                            live.cropped_annotated_image.save(f'{stem}_cropped_annotated.jpg', ContentFile(crop_result['cropped_annotated']), save=True)

                    self.stdout.write(self.style.SUCCESS(f'{len(detections)} detection(s)'))
                else:
                    # Clear old annotated image if no detections found
                    ClaimImage.objects.filter(pk=img.pk).update(annotated_image='')
                    self.stdout.write(self.style.WARNING('0 detections'))

                done += 1

            except Exception as e:
                errors += 1
                self.stdout.write(self.style.ERROR(f'ERROR: {e}'))

        self.stdout.write('')
        self.stdout.write(self.style.SUCCESS(
            f'Done. Processed {done}/{total} image(s). Errors: {errors}.'
        ))
