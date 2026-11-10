"""
Run this to see the confidence scores your model produces on all claim images.
This helps you decide what threshold to use.

Usage:
    .venv/bin/python check_confidence.py
"""
import os, sys, django

os.environ['DJANGO_SETTINGS_MODULE'] = 'fraud_detection_system.settings'
django.setup()

from claims.damage_detection import get_damage_model
from claims.models import ClaimImage

model = get_damage_model()
if not model:
    print("No model found.")
    sys.exit(1)

print(f"{'Image':<10} {'Claim':<20} {'Part':<25} {'Confidence':>10}")
print("-" * 70)

all_scores = []

for img in ClaimImage.objects.all().order_by('pk'):
    if not img.image:
        continue
    try:
        results = model(img.image.path, conf=0.01, verbose=False)
        for r in results:
            for b in r.boxes:
                name = r.names[int(b.cls[0])]
                conf = float(b.conf[0])
                all_scores.append(conf)
                bar = '█' * int(conf * 20)
                print(f"  Img {img.pk:<6} {img.claim.claim_number:<20} {name:<25} {conf:.2f}  {bar}")
    except Exception as e:
        print(f"  Img {img.pk}: ERROR - {e}")

print("-" * 70)
if all_scores:
    print(f"\nSummary across {len(all_scores)} detections:")
    print(f"  Highest confidence : {max(all_scores):.2f}")
    print(f"  Lowest confidence  : {min(all_scores):.2f}")
    print(f"  Average confidence : {sum(all_scores)/len(all_scores):.2f}")
    print()
    thresholds = [0.10, 0.15, 0.20, 0.25, 0.30, 0.40, 0.50]
    print("  Detections kept at each threshold:")
    for t in thresholds:
        kept = sum(1 for s in all_scores if s >= t)
        print(f"    conf >= {t:.2f}  →  {kept:>4} detection(s)  ({kept*100//len(all_scores)}%)")
