"""
Label Studio → Export + Train (convenience wrapper)
====================================================

Runs the full pipeline in one command:
  1. Exports annotated images from Label Studio
  2. Converts labels to your system's class indices
  3. Kicks off YOLOv8 training

Usage:
    python ml/label_studio_train.py --project-id 1
    python ml/label_studio_train.py --project-id 1 --epochs 50

All --export-* flags are forwarded to label_studio_export.py.
All other flags are forwarded to train_damage_model.py.

Environment variables (set in .env):
    LABEL_STUDIO_URL        Default: http://localhost:8080
    LABEL_STUDIO_API_TOKEN  Your Label Studio access token
"""

import argparse
import os
import sys
from pathlib import Path

# Resolve paths
_SCRIPT_DIR = Path(__file__).resolve().parent   # ml/
_BASE_DIR   = _SCRIPT_DIR.parent               # project root

sys.path.insert(0, str(_SCRIPT_DIR))

# ─── Try to load .env ─────────────────────────────────────────────────────────
try:
    from decouple import config as env_config
    def _env(key, default=None):
        return env_config(key, default=default)
except ImportError:
    def _env(key, default=None):
        return os.environ.get(key, default)


def main():
    parser = argparse.ArgumentParser(
        description="Export from Label Studio and train YOLOv8 in one command.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # Full pipeline with defaults
  python ml/label_studio_train.py --project-id 1

  # Custom epochs and output folder
  python ml/label_studio_train.py --project-id 1 --epochs 150 --output ml/datasets/my-dataset

  # Test connection only, no training
  python ml/label_studio_train.py --project-id 1 --dry-run
        """,
    )

    # ── Export options ─────────────────────────────────────────────────────────
    exp = parser.add_argument_group("Export options")
    exp.add_argument("--project-id", type=int, required=True,
                     help="Label Studio project ID")
    exp.add_argument("--output", type=Path,
                     default=_BASE_DIR / "ml" / "datasets" / "car-damage",
                     help="Dataset output directory (default: ml/datasets/car-damage)")
    exp.add_argument("--val-ratio", type=float, default=0.2,
                     help="Validation split ratio (default: 0.2)")
    exp.add_argument("--url", default=None,
                     help="Label Studio URL (overrides LABEL_STUDIO_URL env var)")
    exp.add_argument("--token", default=None,
                     help="API token (overrides LABEL_STUDIO_API_TOKEN env var)")
    exp.add_argument("--dry-run", action="store_true",
                     help="Test connection only — do not download or train")

    # ── Training options ───────────────────────────────────────────────────────
    trn = parser.add_argument_group("Training options")
    trn.add_argument("--epochs",     type=int,   default=100, help="Training epochs (default: 100)")
    trn.add_argument("--imgsz",      type=int,   default=640, help="Image size (default: 640)")
    trn.add_argument("--batch",      type=int,   default=4,   help="Batch size (default: 4)")
    trn.add_argument("--model",      type=str,   default="yolov8n.pt",
                     help="Pre-trained model weights (default: yolov8n.pt)")
    trn.add_argument("--no-train",   action="store_true",
                     help="Export only — skip training step")

    args = parser.parse_args()

    # ── Step 1: Export ─────────────────────────────────────────────────────────
    from label_studio_export import export_dataset  # noqa: E402

    ls_url   = args.url   or _env("LABEL_STUDIO_URL",       "http://localhost:8080")
    ls_token = args.token or _env("LABEL_STUDIO_API_TOKEN", "")

    if not ls_token:
        print("❌  No API token found.")
        print("    Set LABEL_STUDIO_API_TOKEN in your .env file, or pass --token <token>")
        print("    You can find your token at: Label Studio → Account → Access Token")
        sys.exit(1)

    print(f"\n{'═'*60}")
    print(f"  Label Studio → Export + Train Pipeline")
    print(f"{'═'*60}")

    success = export_dataset(
        project_id=args.project_id,
        output_dir=args.output,
        label_studio_url=ls_url,
        api_token=ls_token,
        val_ratio=args.val_ratio,
        dry_run=args.dry_run,
    )

    if not success or args.dry_run or args.no_train:
        if not success:
            sys.exit(1)
        return

    # ── Step 2: Train ──────────────────────────────────────────────────────────
    print(f"\n{'─'*60}")
    print(f"🚀  Starting YOLOv8 training …")
    print(f"{'─'*60}\n")

    from ultralytics import YOLO  # noqa: E402

    data_yaml = args.output.resolve() / "data.yaml"
    model_save_dir = _BASE_DIR / "ml" / "models"
    model_save_dir.mkdir(parents=True, exist_ok=True)

    model = YOLO(args.model)
    results = model.train(
        data=str(data_yaml),
        epochs=args.epochs,
        imgsz=args.imgsz,
        batch=args.batch,
        project=str(model_save_dir),
        name="car-damage-detector",
        exist_ok=True,
        # Data augmentation (mirrors train_damage_model.py settings)
        hsv_h=0.015,
        hsv_s=0.7,
        hsv_v=0.4,
        degrees=15.0,
        translate=0.1,
        scale=0.5,
        shear=5.0,
        perspective=0.0,
        flipud=0.2,
        fliplr=0.5,
        mosaic=1.0,
        mixup=0.2,
        copy_paste=0.2,
    )

    print(f"\n{'═'*60}")
    print(f"✅  Pipeline complete!")
    print(f"    Best model: {model_save_dir}/car-damage-detector/weights/best.pt")
    print(f"{'═'*60}\n")


if __name__ == "__main__":
    main()
