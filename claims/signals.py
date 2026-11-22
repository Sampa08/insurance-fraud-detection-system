from django.core.files.base import ContentFile
from django.core.files.base import ContentFile
from django.db.models.signals import post_save
from django.dispatch import receiver

from .exif_utils import apply_metadata_to_claim_image
from .damage_detection import detect_damages, generate_annotated_image, generate_cropped_and_annotated
from .models import ClaimImage, Claim
import os
import tempfile


def _image_field_to_local_path(image_field):
    """Return (path, is_tmp). Downloads from S3/R2 to a temp file if needed."""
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

        tmp_path = None
        try:
            from .models import ClaimImage as CI
            img = CI.objects.get(pk=pk)
            image_path, is_tmp = _image_field_to_local_path(img.image)
            if is_tmp:
                tmp_path = image_path

            detections, vehicle_bbox = detect_damages(image_path)
            CI.objects.filter(pk=pk).update(detected_damages=detections)

            # 1) Full image annotation
            if detections:
                annotated_bytes = generate_annotated_image(image_path, detections)
                if annotated_bytes:
                    orig_name = os.path.basename(img.image.name)
                    stem, _ = os.path.splitext(orig_name)
                    live = CI.objects.get(pk=pk)
                    live.annotated_image.save(
                        f'{stem}_annotated.jpg',
                        ContentFile(annotated_bytes),
                        save=True,
                    )

            # 2) Vehicle crop + crop+annotation
            crop_result = generate_cropped_and_annotated(image_path, detections, vehicle_bbox=vehicle_bbox)
            if crop_result:
                orig_name = os.path.basename(img.image.name)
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
        finally:
            if tmp_path and os.path.exists(tmp_path):
                os.unlink(tmp_path)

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


