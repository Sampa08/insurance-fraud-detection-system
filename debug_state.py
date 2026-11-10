import os, django
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'fraud_detection_system.settings')
django.setup()

from claims.models import ClaimImage
from claims.damage_detection import detect_damages

print("=== DB state of recent images ===")
for img in ClaimImage.objects.order_by('-uploaded_at')[:8]:
    fname = os.path.basename(img.image.name) if img.image else 'N/A'
    exists = os.path.exists(img.image.path) if img.image else False
    print(f"pk={img.pk} | db_detections={len(img.detected_damages or [])} | annotated={bool(img.annotated_image)} | exists={exists} | {fname}")

print("\n=== Running detect_damages live on most recent image ===")
img = ClaimImage.objects.filter(image__isnull=False).order_by('-uploaded_at').first()
if img and os.path.exists(img.image.path):
    results, _ = detect_damages(img.image.path)
    print(f"Live detections: {len(results)}")
    for r in results:
        print(f"  {r['part']} conf={r['confidence']:.2f}")
    
    # Check if template is showing annotated_image or original
    print(f"\nAnnotated image in DB: {img.annotated_image or 'NONE'}")
    print(f"detected_damages in DB: {img.detected_damages}")
