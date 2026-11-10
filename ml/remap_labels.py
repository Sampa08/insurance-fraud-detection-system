"""
Remap existing label file indices from the old 23-class SYSTEM_PARTS scheme
to the new 11-class Label Studio scheme.

Old index → New index mapping:
  2  (Bonnet)          → 0  (Damaged bonnet)
  0  (Front Bumper)    → 1  (Damaged Front Bumper)
  1  (Rear Bumper)     → 2  (Damaged Rear Bumper)
  3  (Boot)            → 3  (Damaged Boot)
  4  (Roof)            → 4  (Damaged Roof)
  5  (Windscreen)      → 5  (Broken Windscreen)
  6  (Rear Windscreen) → 6  (Broken Rear Windscreen)
  7,8,9,10 (Doors)    → 7  (Damaged Door)
  11,12 (Wings)        → 8  (Damaged wing)
  15,16,17,18 (Glass)  → 9  (Broken window)
  19,20,21,22 (Wheels) → 10 (Damaged Wheel)
  Anything else        → dropped
"""
import os
import shutil
import yaml

DATASET_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "datasets", "car-damage")
LABELS_ROOT  = os.path.join(DATASET_PATH, "labels")
DATA_YAML    = os.path.join(DATASET_PATH, "data.yaml")

# New 11-class names (Label Studio order)
NEW_NAMES = [
    "Damaged bonnet",           # 0
    "Damaged Front Bumper",     # 1
    "Damaged Rear Bumper",      # 2
    "Damaged Boot",             # 3
    "Damaged Roof",             # 4
    "Broken Windscreen",        # 5
    "Broken Rear Windscreen",   # 6
    "Damaged Door",             # 7
    "Damaged wing",             # 8
    "Broken window",            # 9
    "Damaged Wheel",            # 10
]

# Old index → new index  (indices not listed here are dropped)
OLD_TO_NEW = {
    2:  0,   # Bonnet            → Damaged bonnet
    0:  1,   # Front Bumper      → Damaged Front Bumper
    1:  2,   # Rear Bumper       → Damaged Rear Bumper
    3:  3,   # Boot              → Damaged Boot
    4:  4,   # Roof              → Damaged Roof
    5:  5,   # Windscreen        → Broken Windscreen
    6:  6,   # Rear Windscreen   → Broken Rear Windscreen
    7:  7,   # Front Left Door   → Damaged Door
    8:  7,   # Front Right Door  → Damaged Door
    9:  7,   # Rear Left Door    → Damaged Door
    10: 7,   # Rear Right Door   → Damaged Door
    11: 8,   # Front Left Wing   → Damaged wing
    12: 8,   # Front Right Wing  → Damaged wing
    15: 9,   # Rear Left Glass   → Broken window
    16: 9,   # Front Left Glass  → Broken window
    17: 9,   # Rear Right Glass  → Broken window
    18: 9,   # Front Right Glass → Broken window
    19: 10,  # Front Left Wheel  → Damaged Wheel
    20: 10,  # Front Right Wheel → Damaged Wheel
    21: 10,  # Rear Left Wheel   → Damaged Wheel
    22: 10,  # Rear Right Wheel  → Damaged Wheel
}


def remap_label_file(path: str) -> int:
    """Remap indices in a single .txt label file. Returns number of kept lines."""
    with open(path, "r") as f:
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

    with open(path, "w") as f:
        f.writelines(new_lines)

    return len(new_lines)


def main():
    # --- 1. Backup data.yaml ---
    backup_yaml = DATA_YAML + ".bak"
    shutil.copy2(DATA_YAML, backup_yaml)
    print(f"Backed up data.yaml → {backup_yaml}")

    # --- 2. Remap all label files ---
    total_files = 0
    total_annotations = 0
    for root, dirs, files in os.walk(LABELS_ROOT):
        for fname in files:
            if fname.endswith(".txt"):
                kept = remap_label_file(os.path.join(root, fname))
                total_files += 1
                total_annotations += kept

    print(f"Remapped {total_files} label files  ({total_annotations} annotations kept)")

    # --- 3. Update data.yaml ---
    with open(DATA_YAML, "r") as f:
        data = yaml.safe_load(f)

    data["nc"]    = len(NEW_NAMES)
    data["names"] = NEW_NAMES

    with open(DATA_YAML, "w") as f:
        yaml.dump(data, f, sort_keys=False, allow_unicode=True)

    print(f"Updated data.yaml  →  nc={len(NEW_NAMES)}, names={NEW_NAMES}")
    print("\nDone! You can now retrain.")


if __name__ == "__main__":
    main()
