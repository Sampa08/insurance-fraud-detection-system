
import os
from ultralytics import YOLO

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
model_path = os.path.join(BASE_DIR, 'ml', 'models', 'car-damage-detector', 'weights', 'best.pt')
test_image = os.path.join(BASE_DIR, 'ml', 'datasets', 'car-damage', 'images', 'val', 'f67eb423-54.jpg')

print(f"Loading model from {model_path}")
model = YOLO(model_path)
print(f"Model loaded, class names: ", model.names)

print(f"\nTesting on {test_image}")
results = model(test_image, conf=0.1)

for result in results:
    print("\nPredictions:")
    for box in result.boxes:
        class_id = int(box.cls[0])
        class_name = result.names[class_id]
        confidence = float(box.conf[0])
        print(f"Class: {class_name}, Confidence: {confidence:.2f}")

print("\nDone!")
