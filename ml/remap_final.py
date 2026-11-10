"""
Final definitive remap — reads every label file in train/ and val/,
looks up the corresponding original file, and remaps from the original
notes.json indices to the correct 12-class XML order.

Original notes.json indices (alphabetical):
  0: Broken Rear Windscreen
  1: Broken Windscreen
  2: Broken window
  3: Damaged Back Door
  4: Damaged Boot
  5: Damaged Front Bumper
  6: Damaged Front Door
  7: Damaged Rear Bumper
  8: Damaged Roof
  9: Damaged Wheel
  10: Damaged bonnet
  11: Damaged wing

Target XML order:
  0: Damaged bonnet
  1: Damaged Front Bumper
  2: Damaged Rear Bumper
  3: Damaged Boot
  4: Damaged Roof
  5: Broken Windscreen
  6: Broken Rear Windscreen
  7: Damaged Front Door
  8: Damaged Back Door
  9: Damaged wing
  10: Broken window
  11: Damaged Wheel
"""
import os

BASE     = os.path.dirname(os.path.abspath(__file__))
DATASET  = os.path.join(BASE, "datasets", "car-damage")
ORIG_DIR = os.path.join(DATASET, "original_export", "labels")
TRAIN    = os.path.join(DATASET, "labels", "train")
VAL      = os.path.join(DATASET, "labels", "val")

OLD_TO_NEW = {
    10: 0,   # Damaged bonnet
    5:  1,   # Damaged Front Bumper
    7:  2,   # Damaged Rear Bumper
    4:  3,   # Damaged Boot
    8:  4,   # Damaged Roof
    1:  5,   # Broken Windscreen
    0:  6,   # Broken Rear Windscreen
    6:  7,   # Damaged Front Door
    3:  8,   # Damaged Back Door
    11: 9,   # Damaged wing
    2:  10,  # Broken window
    9:  11,  # Damaged Wheel
}

# Build lookup of original files by filename
orig_files = {f: os.path.join(ORIG_DIR, f) for f in os.listdir(ORIG_DIR) if f.endswith(".txt")}

total_files = 0
total_annotations = 0
skipped = 0

for split_dir in [TRAIN, VAL]:
    for fname in os.listdir(split_dir):
        if not fname.endswith(".txt"):
            continue
        dst = os.path.join(split_dir, fname)

        if fname not in orig_files:
            # No original — zero it out
            open(dst, "w").close()
            skipped += 1
            continue

        with open(orig_files[fname]) as f:
            lines = f.readlines()

        new_lines = []
        for line in lines:
            parts = line.strip().split()
            if len(parts) < 5:
                continue
            old_idx = int(parts[0])
            new_idx = OLD_TO_NEW.get(old_idx)
            if new_idx is not None:
                new_lines.append(f"{new_idx} {' '.join(parts[1:])}\n")

        with open(dst, "w") as f:
            f.writelines(new_lines)

        total_files += 1
        total_annotations += len(new_lines)

print(f"Remapped {total_files} files, {total_annotations} annotations kept, {skipped} files had no original (zeroed)")
print("Verifying indices...")

counts = {}
for split_dir in [TRAIN, VAL]:
    for fname in os.listdir(split_dir):
        if fname.endswith(".txt"):
            for line in open(os.path.join(split_dir, fname)):
                p = line.strip().split()
                if p:
                    c = int(p[0])
                    counts[c] = counts.get(c, 0) + 1

print("Final index distribution:", sorted(counts.items()))
print(f"Max index: {max(counts) if counts else 'N/A'} (must be <= 11)")
