"""
management command: regen_annotated_images

Re-draws bounding boxes on every ClaimImage that has detected_damages stored
but whose cropped_annotated_image was generated without any annotations
(the old bug where generate_cropped_and_annotated returned the plain crop
when it should have returned None for no-detection images, or where the
annotated image was generated before the drawing code was correct).

Does NOT re-run YOLO — uses the already-stored detected_damages JSON.

Usage:
    python manage.py regen_annotated_images               # all images with detections
    python manage.py regen_annotated_images --claim 42    # one claim only
    python manage.py regen_annotated_images --dry-run     # preview without writing
"""
import os
from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand

from claims.damage_detection import generate_cropped_and_annotated
from claims.models import ClaimImage


class Command(BaseCommand):
    help = (
        'Regenerate cropped_annotated_image for every ClaimImage that has '
        'detected_damages stored, using the cached detections (no YOLO re-run). '
        'Fixes images where the annotated panel was saved as a plain crop.'
    )

    def add_arguments(self, parser):
        parser.add_argument(
            '--claim',
            type=int,
            default=0,
            help='Only process images belonging to a specific Claim.pk.',
        )
        parser.add_argument(
            '--dry-run',
            action='store_true',
            help='Print what would be done without writing any files.',
        )

    def handle(self, *args, **options):
        claim_filter = options['claim']
        dry_run      = options['dry_run']

        qs = ClaimImage.objects.exclude(detected_damages__isnull=True) \
                               .exclude(detected_damages=[])
        if claim_filter:
            qs = qs.filter(claim__pk=claim_filter)

        total = qs.count()
        self.stdout.write(f'Found {total} image(s) with stored detections.')

        updated = skipped = failed = 0

        for ci in qs.iterator():
            detections = ci.detected_damages or []
            if not detections:
                skipped += 1
                continue

            if not ci.image:
                self.stderr.write(f'  [{ci.pk}] No source file — skipped.')
                skipped += 1
                continue

            if dry_run:
                self.stdout.write(
                    f'  [{ci.pk}] would regenerate with {len(detections)} detection(s)'
                )
                updated += 1
                continue

            try:
                result = generate_cropped_and_annotated(ci.image.path, detections)
            except Exception as e:
                self.stderr.write(f'  [{ci.pk}] generate_cropped_and_annotated failed: {e}')
                failed += 1
                continue

            ann_bytes = (result or {}).get('cropped_annotated')
            crop_bytes = (result or {}).get('cropped')

            if not ann_bytes:
                # generate_cropped_and_annotated returns None for annotated when
                # there are no detections — shouldn't happen here, but guard anyway.
                self.stdout.write(f'  [{ci.pk}] no annotated output produced — skipped.')
                skipped += 1
                continue

            stem, _ = os.path.splitext(os.path.basename(ci.image.name))
            update_fields = []

            try:
                # Always overwrite the annotated image
                ci.cropped_annotated_image.delete(save=False)
                ci.cropped_annotated_image.save(
                    f'{stem}_cropped_annotated.jpg',
                    ContentFile(ann_bytes),
                    save=False,
                )
                update_fields.append('cropped_annotated_image')

                # Only overwrite the clean crop if it doesn't exist yet
                if crop_bytes and not ci.cropped_image:
                    ci.cropped_image.save(
                        f'{stem}_cropped.jpg',
                        ContentFile(crop_bytes),
                        save=False,
                    )
                    update_fields.append('cropped_image')

                ClaimImage.objects.filter(pk=ci.pk).update(
                    **{f: getattr(ci, f) for f in update_fields}
                )
                self.stdout.write(
                    self.style.SUCCESS(
                        f'  [{ci.pk}] regenerated ({len(detections)} box(es))'
                    )
                )
                updated += 1

            except Exception as e:
                self.stderr.write(f'  [{ci.pk}] save failed: {e}')
                failed += 1

        self.stdout.write('')
        self.stdout.write(
            self.style.SUCCESS(f'Done. updated={updated}  skipped={skipped}  failed={failed}')
        )
        if dry_run:
            self.stdout.write('(dry-run — no files were written)')
