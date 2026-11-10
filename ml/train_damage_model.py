
from ultralytics import YOLO
import os

# Configuration - use absolute paths
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_YAML_PATH = os.path.join(BASE_DIR, "ml", "datasets", "car-damage", "data.yaml")
MODEL_SAVE_DIR = os.path.join(BASE_DIR, "ml", "models")
PRETRAINED_MODEL = "yolov8n.pt"  # Nano model (smallest, fastest)
EPOCHS = 100  # More epochs for small dataset with augmentation
IMG_SIZE = 640
BATCH_SIZE = 4  # Even smaller batch size for 30 images


def main():
    print("--- Starting Training ---")
    print(f"Base dir: {BASE_DIR}")
    print(f"Data yaml: {DATA_YAML_PATH}")
    print(f"Model save dir: {MODEL_SAVE_DIR}")
    
    # Create save directory if it doesn't exist
    os.makedirs(MODEL_SAVE_DIR, exist_ok=True)
    
    # Load a pre-trained YOLOv8 model (transfer learning)
    print("Loading pre-trained model...")
    model = YOLO(PRETRAINED_MODEL)
    
    # Train the model with heavy data augmentation
    print("Starting training...")
    results = model.train(
        data=DATA_YAML_PATH,
        epochs=EPOCHS,
        imgsz=IMG_SIZE,
        batch=BATCH_SIZE,
        project=MODEL_SAVE_DIR,
        name="car-damage-detector",
        exist_ok=True,
        # Heavy augmentation for small dataset
        hsv_h=0.015,  # Image HSV-Hue augmentation
        hsv_s=0.7,    # Image HSV-Saturation augmentation
        hsv_v=0.4,    # Image HSV-Value augmentation
        degrees=15.0, # Image rotation (+/- deg)
        translate=0.1, # Image translation (+/- fraction)
        scale=0.5,    # Image scale (+/- gain)
        shear=5.0,    # Image shear (+/- deg)
        perspective=0.0,  # Image perspective (+/- fraction), keep off if not needed
        flipud=0.2,   # Image flip up-down (probability)
        fliplr=0.5,   # Image flip left-right (probability)
        mosaic=1.0,   # Image mosaic (probability)
        mixup=0.2,    # Image mixup (probability)
        copy_paste=0.2,  # Segment copy-paste (probability)
    )
    
    # Print final results
    print(f"\n✅ Training complete!")
    print(f"Best model saved at: {MODEL_SAVE_DIR}/car-damage-detector/weights/best.pt")


if __name__ == "__main__":
    main()
