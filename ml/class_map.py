"""
Shared vehicle damage class definitions and Label Studio → system index mapping.

This module is the single source of truth for class names and mappings.
Both setup_dataset.py and label_studio_export.py import from here.
"""

# ─── System Parts List ────────────────────────────────────────────────────────
# These are the 23 vehicle parts your YOLOv8 model is trained to detect.
# The list index is the class ID used in YOLO .txt label files.

SYSTEM_PARTS = [
    "Front Bumper",        # 0
    "Rear Bumper",         # 1
    "Bonnet",              # 2
    "Boot",                # 3
    "Roof",                # 4
    "Windscreen",          # 5
    "Rear Windscreen",     # 6
    "Front Left Door",     # 7
    "Front Right Door",    # 8
    "Rear Left Door",      # 9
    "Rear Right Door",     # 10
    "Front Left Wing",     # 11
    "Front Right Wing",    # 12
    "Front Left Mirror",   # 13
    "Front Right Mirror",  # 14
    "Rear Left Glass",     # 15
    "Front Left Glass",    # 16
    "Rear Right Glass",    # 17
    "Front Right Glass",   # 18
    "Front Left Wheel",    # 19
    "Front Right Wheel",   # 20
    "Rear Left Wheel",     # 21
    "Rear Right Wheel",    # 22
]

# ─── Label Studio → System Index Mapping ─────────────────────────────────────
# Maps the label names used in your Label Studio project to the system class IDs
# above. Add or update entries here if you rename labels in Label Studio.

LABELSTUDIO_TO_SYSTEM = {
    # Label Studio label name       → System class index
    "Damaged bonnet":               2,   # → Bonnet
    "Damaged Front Bumper":         0,   # → Front Bumper
    "Damaged Rear Bumper":          1,   # → Rear Bumper
    "Damaged Boot":                 3,   # → Boot
    "Damaged Roof":                 4,   # → Roof
    "Broken Windscreen":            5,   # → Windscreen
    "Broken Rear Windscreen":       6,   # → Rear Windscreen
    "Damaged Front Door":           7,   # → Front Left Door
    "Damaged Back Door":            9,   # → Rear Left Door
    "Damaged wing":                 11,  # → Front Left Wing
    "Broken window":                16,  # → Front Left Glass
    "Damaged Wheel":                19,  # → Front Left Wheel
}
