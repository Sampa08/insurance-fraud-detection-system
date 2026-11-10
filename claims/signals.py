from django.core.files.base import ContentFile
from django.core.files.base import ContentFile
from django.db.models.signals import post_save
from django.dispatch import receiver

from .exif_utils import apply_metadata_to_claim_image
from .damage_detection import detect_damages, generate_annotated_image, generate_cropped_and_annotated
from .models import ClaimImage, Claim


@receiver(post_save, sender=ClaimImage)
def extract_claim_image_metadata(sender, instance, created, **kwargs):
    """Run EXIF extraction, tampering detection, and damage detection on new images only.
    Runs in a background thread so the claim submission redirects immediately."""
    if not created or not instance.image:
        return

    import threading

    def _process(pk):
        try:
            from .models import ClaimImage as CI
            img = CI.objects.get(pk=pk)
            apply_metadata_to_claim_image(img)
        except Exception:
            pass

        try:
            import os
            from .models import ClaimImage as CI
            img = CI.objects.get(pk=pk)
            image_path = img.image.path
            # Use the default threshold (0.15) — do NOT hardcode a higher value
            detections, vehicle_bbox = detect_damages(image_path)
            CI.objects.filter(pk=pk).update(detected_damages=detections)

            # 1) Full image annotation (the legacy one used by fallback template path)
            if detections:
                annotated_bytes = generate_annotated_image(image_path, detections)
                if annotated_bytes:
                    orig_name = os.path.basename(image_path)
                    stem, _ = os.path.splitext(orig_name)
                    annotated_filename = f'{stem}_annotated.jpg'
                    live = CI.objects.get(pk=pk)
                    live.annotated_image.save(
                        annotated_filename,
                        ContentFile(annotated_bytes),
                        save=True,
                    )

            # 2) Vehicle crop + crop+annotation (the new side-by-side layout)
            # Always generate these, even when no YOLO detections (produces a
            # clean side-by-side "Original vs Vehicle Crop" view for review).
            crop_result = generate_cropped_and_annotated(image_path, detections, vehicle_bbox=vehicle_bbox)
            if crop_result:
                orig_name = os.path.basename(image_path)
                stem, _ = os.path.splitext(orig_name)
                live = CI.objects.get(pk=pk)
                cropped_bytes = crop_result.get('cropped')
                if cropped_bytes:
                    live.cropped_image.save(
                        f'{stem}_cropped.jpg',
                        ContentFile(cropped_bytes),
                        save=True,
                    )
                cropped_ann_bytes = crop_result.get('cropped_annotated')
                if cropped_ann_bytes:
                    live.cropped_annotated_image.save(
                        f'{stem}_cropped_annotated.jpg',
                        ContentFile(cropped_ann_bytes),
                        save=True,
                    )
        except Exception:
            pass

    t = threading.Thread(target=_process, args=(instance.pk,), daemon=True)
    t.start()


@receiver(post_save, sender=Claim)
def auto_populate_claim_province(sender, instance, created, **kwargs):
    """Automatically populate province on every Claim save when it is blank."""
    if instance.province:
        return

    location = instance.incident_location or ''
    known_provinces = [
        'central province', 'copperbelt province', 'eastern province',
        'luapula province', 'lusaka province', 'muchinga province',
        'northern province', 'north-western province', 'southern province',
        'western province',
    ]
    text = location.lower().strip()
    for province in known_provinces:
        if province in text:
            Claim.objects.filter(pk=instance.pk).update(province=province.title())
            return


