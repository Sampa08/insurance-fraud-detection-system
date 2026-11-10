from ultralytics import YOLO

model = YOLO("ml/models/car-damage-detector/weights/best.pt")
print("Classes in trained model:")
for i, name in model.names.items():
    print(f"  {i}: {name}")
