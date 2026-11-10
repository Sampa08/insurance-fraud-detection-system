import os
from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand

from claims.damage_detection import detect_damages, generate_annotated_image, get_damage_model
from claims.models import ClaimImage


class Command(BaseCommand):
    help = 'Run damage detection on all existing claim images, save results and generate annotated images.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--force',
            action='store_true',
            help='Re-run detection even on images that already have results.',
        )
        parser.add_argument(
            '--confidence',
            type=float,
            default=0.25,
            help='Confidence threshold (default: 0.25).',
        )

    def handle(self, *args, **options):
        force = options['force']
        confidence = options['confidence']

        self.stdout.write('Loading damage detection model...')
        model = get_damage_model()
        if model is None:
            self.stderr.write(self.style.ERROR(
                'No damage detection model found. '
                'Place best.pt at ml/models/car-damage-detector/weights/best.pt'
            ))
            return
        self.stdout.write(self.style.SUCCESS(
            f'Model loaded. Classes: {list(model.names.values())}'
        ))

        qs = ClaimImage.objects.all()
        if not force:
            qs = qs.filter(detected_damages=[])

        total = qs.count()
        if total == 0:
            self.stdout.write('No images to process.')
            return

        self.stdout.write(
            f'Processing {total} image(s) with confidence threshold {confidence}...'
        )

        processed = 0
        skipped = 0
        detected = 0

        for image in qs.iterator():
            if not image.image:
                skipped += 1
                continue

            try:
                image_path = image.image.path

                # Run detection
                detections, vehicle_bbox = detect_damages(image_path, confidence_threshold=confidence)
                ClaimImage.objects.filter(pk=image.pk).update(detected_damages=detections)
                processed += 1

                if detections:
                    detected += 1
                    part_names = [d['part'] for d in detections]
                    self.stdout.write(
                        f'  [{processed}/{total}] Image {image.pk} '
                        f'(Claim {image.claim.claim_number}): '
                        f'{self.style.SUCCESS(str(len(detections)) + " damage(s) detected")} '
                        f'-> {", ".join(part_names)}'
                    )

                    # Generate annotated image
                    annotated_bytes = generate_annotated_image(image_path, detections)
                    if annotated_bytes:
                        orig_name = os.path.basename(image_path)
                        stem, _ = os.path.splitext(orig_name)
                        annotated_filename = f'{stem}_annotated.jpg'

                        live = ClaimImage.objects.get(pk=image.pk)
                        if live.annotated_image:
                            try:
                                live.annotated_image.delete(save=False)
                            except Exception:
                                pass
                        live.annotated_image.save(
                            annotated_filename,
                            ContentFile(annotated_bytes),
                            save=True,
                        )
                        
                    # Also generate cropped images (new side-by-side layout)
                    crop_result = generate_cropped_and_annotated(image_path, detections, vehicle_bbox=vehicle_bbox)
                    if crop_result:
                        orig_name = os.path.basename(image_path)
                        stem, _ = os.path.splitext(orig_name)
                        live = ClaimImage.objects.get(pk=image.pk)
                        if crop_result.get('cropped'):
                            live.cropped_image.save(f'{stem}_cropped.jpg', ContentFile(crop_result['cropped']), save=True)
                        if crop_result.get('cropped_annotated'):
                            live.cropped_annotated_image.save(f'{stem}_cropped_annotated.jpg', ContentFile(crop_result['cropped_annotated']), save=True)
                        
                        self.stdout.write(
                            f'           -> annotated + cropped images saved'
                        )
                else:
                    self.stdout.write(
                        f'  [{processed}/{total}] Image {image.pk} '
                        f'(Claim {image.claim.claim_number}): no damage detected'
                    )

            except Exception as e:
                skipped += 1
                self.stderr.write(f'  Image {image.pk}: ERROR - {e}')

        self.stdout.write('')
        self.stdout.write(self.style.SUCCESS(
            f'Done. {processed} processed, {detected} with detections, {skipped} skipped/errored.'
        ))
