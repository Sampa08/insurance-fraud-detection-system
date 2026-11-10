
"""
Convert LabelStudio YOLO labels to our system's class indices.
Use this if your LabelStudio labels are in a different order than our system's parts list.
"""
import os
import yaml

# Map from LabelStudio class name to our system's index
# Order matches the XML config: indices 0-11
LABELSTUDIO_TO_SYSTEM = {
    "Damaged bonnet": 2,          # XML index 0  → Bonnet
    "Damaged Front Bumper": 0,    # XML index 1  → Front Bumper
    "Damaged Rear Bumper": 1,     # XML index 2  → Rear Bumper
    "Damaged Boot": 3,            # XML index 3  → Boot
    "Damaged Roof": 4,            # XML index 4  → Roof
    "Broken Windscreen": 5,       # XML index 5  → Windscreen
    "Broken Rear Windscreen": 6,  # XML index 6  → Rear Windscreen
    "Damaged Front Door": 7,      # XML index 7  → Front Left Door
    "Damaged Back Door": 9,       # XML index 8  → Rear Left Door
    "Damaged wing": 11,           # XML index 9  → Front Left Wing
    "Broken window": 16,          # XML index 10 → Front Left Glass
    "Damaged Wheel": 19,          # XML index 11 → Front Left Wheel
}

# Our system's full parts list (for reference)
SYSTEM_PARTS = [
    "Front Bumper",          # 0
    "Rear Bumper",           # 1
    "Bonnet",                # 2
    "Boot",                  # 3
    "Roof",                  # 4
    "Windscreen",            # 5
    "Rear Windscreen",       # 6
    "Front Left Door",       # 7
    "Front Right Door",      # 8
    "Rear Left Door",        # 9
    "Rear Right Door",       # 10
    "Front Left Wing",       # 11
    "Front Right Wing",      # 12
    "Front Left Mirror",     # 13
    "Front Right Mirror",    # 14
    "Rear Left Glass",       # 15
    "Front Left Glass",      # 16
    "Rear Right Glass",      # 17
    "Front Right Glass",     # 18
    "Front Left Wheel",      # 19
    "Front Right Wheel",     # 20
    "Rear Left Wheel",       # 21
    "Rear Right Wheel",      # 22
]


def convert_label_file(label_path: str, original_names: list):
    """
    Convert a single label file from LabelStudio indices to our system's indices.
    
    Args:
        label_path: Path to the .txt label file
        original_names: List of class names from LabelStudio's data.yaml
    """
    if not os.path.exists(label_path):
        return
    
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
            # Replace class index and keep the rest (bbox coordinates)
            new_line = f"{system_class_idx} {' '.join(parts[1:])}\n"
            new_lines.append(new_line)
    
    # Overwrite the label file with converted indices
    with open(label_path, 'w') as f:
        f.writelines(new_lines)


def convert_dataset(dataset_path: str):
    """
    Convert all labels in a dataset.
    
    Args:
        dataset_path: Path to the dataset folder (containing data.yaml)
    """
    # Load original data.yaml
    data_yaml_path = os.path.join(dataset_path, 'data.yaml')
    if not os.path.exists(data_yaml_path):
        print(f"Error: data.yaml not found at {data_yaml_path}")
        return
    
    with open(data_yaml_path, 'r') as f:
        data = yaml.safe_load(f)
    
    original_names = data.get('names', [])
    print(f"Original LabelStudio class names: {original_names}")
    
    # Convert train and val labels
    for split in ['train', 'val']:
        labels_dir = os.path.join(dataset_path, 'labels', split)
        if not os.path.exists(labels_dir):
            continue
        
        print(f"\nConverting {split} labels...")
        for filename in os.listdir(labels_dir):
            if filename.endswith('.txt'):
                label_path = os.path.join(labels_dir, filename)
                convert_label_file(label_path, original_names)
                print(f"  Converted: {filename}")
    
    # Update data.yaml with our system's names
    data['names'] = SYSTEM_PARTS
    data['nc'] = len(SYSTEM_PARTS)
    
    with open(data_yaml_path, 'w') as f:
        yaml.dump(data, f, sort_keys=False)
    
    print("\nDone! Updated data.yaml with system class names.")


if __name__ == "__main__":
    import sys
    
    if len(sys.argv) != 2:
        print("Usage: python convert_labels.py <dataset_path>")
        print("Example: python convert_labels.py /home/m-sampa/INSURANCE FRAUD DETECTION SYSTEM v2/ml/datasets/car-damage")
        sys.exit(1)
    
    dataset_path = sys.argv[1]
    convert_dataset(dataset_path)
