"""
Label Studio → YOLOv8 Dataset Export Script
============================================

Connects to a Label Studio instance, exports annotated car-damage tasks,
downloads images, converts labels to your system's class indices, and
prepares a ready-to-train dataset directory.

Usage:
    python ml/label_studio_export.py --project-id 1
    python ml/label_studio_export.py --project-id 1 --output ml/datasets/car-damage
    python ml/label_studio_export.py --project-id 1 --dry-run
    python ml/label_studio_export.py --project-id 1 --train-after

Environment variables (or .env file):
    LABEL_STUDIO_URL        URL of your Label Studio instance
                            Default: http://localhost:8080
    LABEL_STUDIO_API_TOKEN  Your personal API token from Label Studio
                            (Account → Access Token)

Requirements:
    pip install label-studio-sdk python-decouple
"""

import argparse
import os
import random
import shutil
import sys
import urllib.request
from pathlib import Path

import yaml

# ─── Load .env if present ─────────────────────────────────────────────────────
# We try python-decouple first (already in requirements.txt), then os.environ.
try:
    from decouple import config as env_config

    def _env(key, default=None):
        return env_config(key, default=default)
except ImportError:
    def _env(key, default=None):
        return os.environ.get(key, default)

# ─── Resolve project root so we can import class_map ──────────────────────────
_SCRIPT_DIR = Path(__file__).resolve().parent          # ml/
_BASE_DIR    = _SCRIPT_DIR.parent                      # project root
sys.path.insert(0, str(_SCRIPT_DIR))

from class_map import SYSTEM_PARTS, LABELSTUDIO_TO_SYSTEM  # noqa: E402


# ─── Helpers ──────────────────────────────────────────────────────────────────

def _connect(url: str, token: str):
    """Return a connected Label Studio Client."""
    try:
        from label_studio_sdk.client import LabelStudio
    except ImportError:
        print("❌  label-studio-sdk is not installed.")
        print("    Run:  pip install label-studio-sdk>=1.0.0")
        sys.exit(1)

    print(f"🔗  Connecting to Label Studio at {url} …")
    client = LabelStudio(base_url=url, api_key=token)
    return client


def _get_project(client, project_id: int):
    """Fetch and return the Label Studio project."""
    try:
        project = client.projects.get(id=project_id)
        print(f"✅  Connected to project #{project_id}: \"{project.title}\"")
        return project
    except Exception as exc:
        print(f"❌  Could not fetch project #{project_id}: {exc}")
        print("    Make sure your LABEL_STUDIO_URL and LABEL_STUDIO_API_TOKEN are correct.")
        sys.exit(1)


def _download_image(url: str, dest_path: Path, token: str) -> bool:
    """Download a single image from Label Studio storage."""
    try:
        req = urllib.request.Request(url, headers={"Authorization": f"Token {token}"})
        with urllib.request.urlopen(req, timeout=30) as resp:
            dest_path.write_bytes(resp.read())
        return True
    except Exception as exc:
        print(f"    ⚠️  Failed to download {url}: {exc}")
        return False


def _bbox_to_yolo(x, y, width, height, img_w, img_h):
    """
    Convert Label Studio percentage-based bounding box to YOLO format.

    Label Studio stores x, y, width, height as percentages of image dimensions.
    YOLO expects: cx cy w h  (all normalised to 0–1, centre-based).
    """
    x_norm      = x / 100.0
    y_norm      = y / 100.0
    width_norm  = width / 100.0
    height_norm = height / 100.0

    cx = x_norm + width_norm / 2
    cy = y_norm + height_norm / 2
    return cx, cy, width_norm, height_norm


# ─── Main export logic ────────────────────────────────────────────────────────

def export_dataset(
    project_id: int,
    output_dir: Path,
    label_studio_url: str,
    api_token: str,
    val_ratio: float = 0.2,
    dry_run: bool = False,
) -> bool:
    """
    Export annotated tasks from Label Studio and build a YOLO dataset.

    Returns True if the export succeeded, False otherwise.
    """
    client  = _connect(label_studio_url, api_token)
    project = _get_project(client, project_id)

    # ── Fetch all tasks with annotations ──────────────────────────────────────
    print("📥  Fetching tasks …")
    tasks = list(client.tasks.list(project=project_id, fields="all"))
    annotated = [t for t in tasks if t.annotations]

    print(f"    Total tasks    : {len(tasks)}")
    print(f"    Annotated tasks: {len(annotated)}")

    if not annotated:
        print("❌  No annotated tasks found in this project.")
        return False

    if dry_run:
        print("\n✅  Dry-run complete — no files were written.")
        return True

    # ── Prepare output directory structure ────────────────────────────────────
    output_dir = output_dir.resolve()
    for split in ("train", "val"):
        (output_dir / "images" / split).mkdir(parents=True, exist_ok=True)
        (output_dir / "labels" / split).mkdir(parents=True, exist_ok=True)

    # ── Train / val split ─────────────────────────────────────────────────────
    random.shuffle(annotated)
    split_idx   = int(len(annotated) * (1 - val_ratio))
    split_tasks = {
        "train": annotated[:split_idx],
        "val"  : annotated[split_idx:],
    }
    print(f"\n📂  Split  →  train: {len(split_tasks['train'])}  |  val: {len(split_tasks['val'])}")

    skipped = 0
    exported = 0

    for split, task_list in split_tasks.items():
        print(f"\n⏳  Processing '{split}' tasks …")

        for task in task_list:
            # ── Image ──────────────────────────────────────────────────────────
            image_url = task.data.get("image") or task.data.get("Image")
            if not image_url:
                print(f"    ⚠️  Task {task.id}: no image URL found, skipping.")
                skipped += 1
                continue

            # Make URL absolute if Label Studio returns a relative path
            if image_url.startswith("/"):
                image_url = f"{label_studio_url.rstrip('/')}{image_url}"

            ext       = Path(image_url.split("?")[0]).suffix or ".jpg"
            img_name  = f"task_{task.id}{ext}"
            img_path  = output_dir / "images" / split / img_name

            ok = _download_image(image_url, img_path, api_token)
            if not ok:
                skipped += 1
                continue

            # ── Labels ─────────────────────────────────────────────────────────
            lbl_path = output_dir / "labels" / split / f"task_{task.id}.txt"
            lines    = []

            for annotation in task.annotations:
                for result in annotation.get("result", []):
                    if result.get("type") != "rectanglelabels":
                        continue

                    value       = result.get("value", {})
                    label_names = value.get("rectanglelabels", [])
                    if not label_names:
                        continue

                    label_name = label_names[0]
                    class_idx  = LABELSTUDIO_TO_SYSTEM.get(label_name)
                    if class_idx is None:
                        print(f"    ⚠️  Unknown label '{label_name}' — not in class map, skipping box.")
                        continue

                    x      = value.get("x", 0)
                    y      = value.get("y", 0)
                    width  = value.get("width", 0)
                    height = value.get("height", 0)
                    # img_w/img_h from LS are the original px dimensions
                    img_w  = result.get("original_width", 100)
                    img_h  = result.get("original_height", 100)

                    cx, cy, w, h = _bbox_to_yolo(x, y, width, height, img_w, img_h)
                    lines.append(f"{class_idx} {cx:.6f} {cy:.6f} {w:.6f} {h:.6f}\n")

            if not lines:
                print(f"    ⚠️  Task {task.id}: no valid bounding boxes after mapping, skipping.")
                img_path.unlink(missing_ok=True)
                skipped += 1
                continue

            lbl_path.write_text("".join(lines))
            exported += 1

    # ── Write data.yaml ───────────────────────────────────────────────────────
    data_yaml = {
        "path" : str(output_dir),
        "train": "images/train",
        "val"  : "images/val",
        "nc"   : len(SYSTEM_PARTS),
        "names": SYSTEM_PARTS,
    }
    yaml_path = output_dir / "data.yaml"
    with open(yaml_path, "w") as f:
        yaml.dump(data_yaml, f, sort_keys=False)

    # ── Summary ───────────────────────────────────────────────────────────────
    print(f"\n{'─'*55}")
    print(f"✅  Export complete!")
    print(f"    Exported  : {exported} images + label files")
    print(f"    Skipped   : {skipped}")
    print(f"    Dataset   : {output_dir}")
    print(f"    data.yaml : {yaml_path}")
    print(f"{'─'*55}")

    return exported > 0


# ─── CLI ─────────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(
        description="Export Label Studio annotations to a YOLO training dataset.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # Basic export using .env settings
  python ml/label_studio_export.py --project-id 1

  # Export to a custom output folder
  python ml/label_studio_export.py --project-id 1 --output ml/datasets/my-dataset

  # Test the connection without writing any files
  python ml/label_studio_export.py --project-id 1 --dry-run

  # Export and immediately start training
  python ml/label_studio_export.py --project-id 1 --train-after

Environment variables (set in .env):
  LABEL_STUDIO_URL        Default: http://localhost:8080
  LABEL_STUDIO_API_TOKEN  Your Label Studio access token
        """,
    )
    parser.add_argument(
        "--project-id", type=int, required=True,
        help="Label Studio project ID (visible in the project URL)",
    )
    parser.add_argument(
        "--output", type=Path,
        default=_BASE_DIR / "ml" / "datasets" / "car-damage",
        help="Output directory for the YOLO dataset (default: ml/datasets/car-damage)",
    )
    parser.add_argument(
        "--val-ratio", type=float, default=0.2,
        help="Fraction of images to use for validation (default: 0.2)",
    )
    parser.add_argument(
        "--dry-run", action="store_true",
        help="Test connection and count tasks without downloading anything",
    )
    parser.add_argument(
        "--train-after", action="store_true",
        help="Automatically run train_damage_model.py after export succeeds",
    )
    parser.add_argument(
        "--url", default=None,
        help="Label Studio URL (overrides LABEL_STUDIO_URL env var)",
    )
    parser.add_argument(
        "--token", default=None,
        help="API token (overrides LABEL_STUDIO_API_TOKEN env var)",
    )

    args = parser.parse_args()

    # Resolve credentials
    ls_url   = args.url   or _env("LABEL_STUDIO_URL",        "http://localhost:8080")
    ls_token = args.token or _env("LABEL_STUDIO_API_TOKEN",  "")

    if not ls_token:
        print("❌  No API token found.")
        print("    Set LABEL_STUDIO_API_TOKEN in your .env file, or pass --token <token>")
        print("    You can find your token at: Label Studio → Account → Access Token")
        sys.exit(1)

    print(f"\n{'═'*55}")
    print(f"  Label Studio → YOLO Dataset Export")
    print(f"{'═'*55}")
    print(f"  Project ID : {args.project_id}")
    print(f"  Server     : {ls_url}")
    print(f"  Output     : {args.output}")
    print(f"  Val ratio  : {args.val_ratio:.0%}")
    print(f"  Dry run    : {'Yes' if args.dry_run else 'No'}")
    print(f"{'═'*55}\n")

    success = export_dataset(
        project_id=args.project_id,
        output_dir=args.output,
        label_studio_url=ls_url,
        api_token=ls_token,
        val_ratio=args.val_ratio,
        dry_run=args.dry_run,
    )

    if success and args.train_after and not args.dry_run:
        print("\n🚀  Starting training …\n")
        train_script = _BASE_DIR / "ml" / "train_damage_model.py"
        os.execv(sys.executable, [sys.executable, str(train_script)])
    elif not success:
        sys.exit(1)


if __name__ == "__main__":
    main()
