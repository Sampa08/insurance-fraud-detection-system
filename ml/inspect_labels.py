"""
Inspect current label indices in the dataset to understand the mapping needed.
"""
import os

DATASET_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "datasets", "car-damage")
LABELS_ROOT = os.path.join(DATASET_PATH, "labels")

counts = {}
for root, dirs, files in os.walk(LABELS_ROOT):
    for f in files:
        if f.endswith(".txt"):
            with open(os.path.join(root, f)) as fh:
                for line in fh:
                    parts = line.strip().split()
                    if parts:
                        cls = int(parts[0])
                        counts[cls] = counts.get(cls, 0) + 1

print("Class index : annotation count")
for k in sorted(counts):
    print(f"  {k} : {counts[k]}")
print(f"\nTotal classes found: {len(counts)}")
print(f"Max index: {max(counts) if counts else 'N/A'}")
