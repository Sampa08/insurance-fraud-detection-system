"""
Remap label files from the original Label Studio export indices
to the correct 12-class order matching the XML config.

Original export (notes.json, alphabetical):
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

Target (XML config order):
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
import shutil
import yaml

BASE = os.path.dirname(os.path.abspath(__file__))
DATASET = os.path.join(BASE, "datasets", "car-damage")
ORIGINAL_LABELS = os.path.join(DATASET, "original_export", "labels")
TARGET_TRAIN    = os.path.join(DATASET, "labels", "train")
TARGET_VAL      = os.path.join(DATASET, "labels", "val")
DATA_YAML       = os.path.join(DATASET, "data.yaml")

NEW_NAMES = [
    "Damaged bonnet",           # 0
    "Damaged Front Bumper",     # 1
    "Damaged Rear Bumper",      # 2
    "Damaged Boot",             # 3
    "Damaged Roof",             # 4
    "Broken Windscreen",        # 5
    "Broken Rear Windscreen",   # 6
    "Damaged Front Door",       # 7
    "Damaged Back Door",        # 8
    "Damaged wing",             # 9
    "Broken window",            # 10
    "Damaged Wheel",            # 11
]

# old index → new index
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


def remap_file(src_path, dst_path):
    with open(src_path) as f:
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
    with open(dst_path, "w") as f:
        f.writelines(new_lines)
    return len(new_lines)


def main():
    # Collect all original label files
    original_files = {}
    for root, dirs, files in os.walk(ORIGINAL_LABELS):
        for fname in files:
            if fname.endswith(".txt"):
                original_files[fname] = os.path.join(root, fname)

    print(f"Found {len(original_files)} original label files")

    # Remap into train/val (preserving existing split)
    total = 0
    for dst_dir in [TARGET_TRAIN, TARGET_VAL]:
        for fname in os.listdir(dst_dir):
            if not fname.endswith(".txt"):
                continue
            if fname in original_files:
                kept = remap_file(original_files[fname], os.path.join(dst_dir, fname))
                total += kept
            else:
                # file not in original export — zero it out safely
                open(os.path.join(dst_dir, fname), "w").close()

    print(f"Remapped label files — {total} annotations kept")

    # Update data.yaml
    with open(DATA_YAML) as f:
        data = yaml.safe_load(f)
    data["nc"] = len(NEW_NAMES)
    data["names"] = NEW_NAMES
    with open(DATA_YAML, "w") as f:
        yaml.dump(data, f, sort_keys=False, allow_unicode=True)

    print(f"Updated data.yaml — nc={len(NEW_NAMES)}")
    print("Names:")
    for i, n in enumerate(NEW_NAMES):
        print(f"  {i}: {n}")


if __name__ == "__main__":
    main()
