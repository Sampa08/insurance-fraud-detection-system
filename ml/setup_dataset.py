"""
Complete dataset setup script:
1. Splits images/labels into train/val
2. Creates proper data.yaml
3. Converts labels to our system's class indices

(Class definitions live in class_map.py — edit them there.)
"""
import os
import sys
import random
import shutil
import yaml

# Import shared class definitions
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from class_map import SYSTEM_PARTS, LABELSTUDIO_TO_SYSTEM  # noqa: E402


def split_train_val(dataset_path: str, val_ratio: float = 0.2):
    """
    Split images and labels into train/val folders.
    
    Args:
        dataset_path: Path to dataset folder with images/ and labels/
        val_ratio: Ratio of images to use for validation
    """
    images_dir = os.path.join(dataset_path, 'images')
    labels_dir = os.path.join(dataset_path, 'labels')
    
    # Create train/val folders
    for split in ['train', 'val']:
        os.makedirs(os.path.join(images_dir, split), exist_ok=True)
        os.makedirs(os.path.join(labels_dir, split), exist_ok=True)
    
    # Get all image files
    image_files = [f for f in os.listdir(images_dir) 
                   if os.path.isfile(os.path.join(images_dir, f))
                   and f.lower().endswith(('.jpg', '.jpeg', '.png', '.bmp'))]
    
    # Shuffle and split
    random.shuffle(image_files)
    split_idx = int(len(image_files) * (1 - val_ratio))
    train_files = image_files[:split_idx]
    val_files = image_files[split_idx:]
    
    print(f"Total images: {len(image_files)}")
    print(f"Train images: {len(train_files)}")
    print(f"Val images: {len(val_files)}")
    
    # Move files
    for split, files in [('train', train_files), ('val', val_files)]:
        for filename in files:
            # Move image
            src_img = os.path.join(images_dir, filename)
            dst_img = os.path.join(images_dir, split, filename)
            shutil.move(src_img, dst_img)
            
            # Move corresponding label
            label_filename = os.path.splitext(filename)[0] + '.txt'
            src_lbl = os.path.join(labels_dir, label_filename)
            dst_lbl = os.path.join(labels_dir, split, label_filename)
            if os.path.exists(src_lbl):
                shutil.move(src_lbl, dst_lbl)


def convert_labels(dataset_path: str, original_names: list):
    """
    Convert labels from LabelStudio indices to our system's indices.
    """
    for split in ['train', 'val']:
        labels_dir = os.path.join(dataset_path, 'labels', split)
        if not os.path.exists(labels_dir):
            continue
        
        print(f"\nConverting {split} labels...")
        for filename in os.listdir(labels_dir):
            if not filename.endswith('.txt'):
                continue
            
            label_path = os.path.join(labels_dir, filename)
            
            with open(label_path, 'r') as f:
                lines = f.readlines()
            
            new_lines = []
            for line in lines:
                parts = line.strip().split()
                if len(parts) < 5:
                    continue
                
                original_class_idx = int(parts[0])
                if original_class_idx >= len(original_names):
                    continue
                
                original_name = original_names[original_class_idx]
                system_class_idx = LABELSTUDIO_TO_SYSTEM.get(original_name)
                
                if system_class_idx is not None:
                    new_line = f"{system_class_idx} {' '.join(parts[1:])}\n"
                    new_lines.append(new_line)
            
            with open(label_path, 'w') as f:
                f.writelines(new_lines)
            
            print(f"  Converted: {filename}")


def create_data_yaml(dataset_path: str):
    """
    Create proper data.yaml for YOLO training.
    """
    data = {
        'path': dataset_path,
        'train': 'images/train',
        'val': 'images/val',
        'nc': len(SYSTEM_PARTS),
        'names': SYSTEM_PARTS
    }
    
    yaml_path = os.path.join(dataset_path, 'data.yaml')
    with open(yaml_path, 'w') as f:
        yaml.dump(data, f, sort_keys=False)
    
    print(f"\nCreated data.yaml at {yaml_path}")


def main(dataset_path: str):
    # Load original class names
    classes_txt_path = os.path.join(dataset_path, 'classes.txt')
    if not os.path.exists(classes_txt_path):
        print("Error: classes.txt not found!")
        return
    
    with open(classes_txt_path, 'r') as f:
        original_names = [line.strip() for line in f if line.strip()]
    
    print(f"Original LabelStudio class names: {original_names}")
    
    # Step 1: Split into train/val
    print("\n--- Splitting into train/val ---")
    split_train_val(dataset_path)
    
    # Step 2: Convert labels
    print("\n--- Converting labels ---")
    convert_labels(dataset_path, original_names)
    
    # Step 3: Create data.yaml
    print("\n--- Creating data.yaml ---")
    create_data_yaml(dataset_path)
    
    print("\n✅ Dataset setup complete!")


if __name__ == "__main__":
    import sys
    
    if len(sys.argv) != 2:
        print("Usage: python setup_dataset.py <dataset_path>")
        print("Example: python setup_dataset.py /home/m-sampa/INSURANCE FRAUD DETECTION SYSTEM v2/ml/datasets/car-damage")
        sys.exit(1)
    
    dataset_path = sys.argv[1]
    main(dataset_path)
