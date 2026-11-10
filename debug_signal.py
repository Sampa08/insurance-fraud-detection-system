import os, django
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'fraud_detection_system.settings')
django.setup()

# Check what the signal does step by step on a recent image
from claims.models import ClaimImage
from claims.damage_detection import detect_damages
import traceback

img = ClaimImage.objects.order_by('-uploaded_at').first()
print(f"Most recent image: pk={img.pk}, uploaded={img.uploaded_at}")
print(f"Current detections: {img.detected_damages}")
print(f"Image path: {img.image.path}")
print(f"File exists: {os.path.exists(img.image.path)}")

# Simulate what the signal does
print("\nRunning detect_damages directly...")
try:
    results, _ = detect_damages(img.image.path)
    print(f"Results: {len(results)} detections")
    for r in results:
        print(f"  {r['part']} conf={r['confidence']:.2f}")
except Exception:
    traceback.print_exc()

# Check if the signal thread is saving correctly
print("\nChecking ClaimImage.objects.filter(pk=...).update() path...")
try:
    from claims.models import ClaimImage as CI
    CI.objects.filter(pk=img.pk).update(detected_damages=results if results else [])
    img.refresh_from_db()
    print(f"After update: {len(img.detected_damages)} detections saved")
except Exception:
    traceback.print_exc()
