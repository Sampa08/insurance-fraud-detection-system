"""Check what class indices are actually used in the label files."""
import os

labels_root = '/home/m-sampa/INSURANCE FRAUD DETECTION SYSTEM v2/ml/datasets/car-damage/labels'
counts = {}

for root, dirs, files in os.walk(labels_root):
    for f in files:
        if f.endswith('.txt'):
            with open(os.path.join(root, f)) as fh:
                for line in fh:
                    parts = line.strip().split()
                    if parts:
                        cls = int(parts[0])
                        counts[cls] = counts.get(cls, 0) + 1

print("Class index : annotation count")
for k in sorted(counts):
    print(f"  {k}: {counts[k]}")

print(f"\nTotal unique classes used: {len(counts)}")
print(f"Max class index: {max(counts.keys()) if counts else 'N/A'}")
