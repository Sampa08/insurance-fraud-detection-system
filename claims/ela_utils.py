from collections import deque
from io import BytesIO

import numpy as np
from PIL import ExifTags, Image


EDITOR_KEYWORDS = (
    'photoshop',
    'gimp',
    'lightroom',
    'snapseed',
    'canva',
    'pixelmator',
    'facetune',
    'picsart',
    'adobe',
)

AI_KEYWORDS = (
    'stable diffusion',
    'midjourney',
    'dall',
    'firefly',
    'generative',
    'ai',
    'upscale',
    'remini',
)


def _resize_for_analysis(image, max_side=1280):
    width, height = image.size
    largest_side = max(width, height)
    if largest_side <= max_side:
        return image

    scale = max_side / float(largest_side)
    new_size = (max(1, int(width * scale)), max(1, int(height * scale)))
    return image.resize(new_size, Image.Resampling.LANCZOS)


def _grayscale(rgb_array):
    return (
        (0.299 * rgb_array[:, :, 0])
        + (0.587 * rgb_array[:, :, 1])
        + (0.114 * rgb_array[:, :, 2])
    ).astype(np.float32)


def _block_mean(array, block_size=32):
    height, width = array.shape
    trimmed_height = height - (height % block_size)
    trimmed_width = width - (width % block_size)
    if trimmed_height == 0 or trimmed_width == 0:
        return np.array([[float(np.mean(array))]], dtype=np.float32)

    trimmed = array[:trimmed_height, :trimmed_width]
    reshaped = trimmed.reshape(
        trimmed_height // block_size,
        block_size,
        trimmed_width // block_size,
        block_size,
    )
    return reshaped.mean(axis=(1, 3))


def _neighbor_count(mask):
    padded = np.pad(mask.astype(np.uint8), 1, mode='constant', constant_values=0)
    return (
        padded[:-2, :-2] + padded[:-2, 1:-1] + padded[:-2, 2:] +
        padded[1:-1, :-2] + padded[1:-1, 1:-1] + padded[1:-1, 2:] +
        padded[2:, :-2] + padded[2:, 1:-1] + padded[2:, 2:]
    )


def _largest_component_ratio(mask):
    if not np.any(mask):
        return 0.0

    visited = np.zeros_like(mask, dtype=bool)
    true_pixels = np.argwhere(mask)
    largest = 0
    total = int(mask.sum())

    for start_row, start_col in true_pixels:
        if visited[start_row, start_col]:
            continue

        queue = deque([(int(start_row), int(start_col))])
        visited[start_row, start_col] = True
        size = 0

        while queue:
            row, col = queue.popleft()
            size += 1
            for row_offset in (-1, 0, 1):
                for col_offset in (-1, 0, 1):
                    if row_offset == 0 and col_offset == 0:
                        continue
                    next_row = row + row_offset
                    next_col = col + col_offset
                    if (
                        0 <= next_row < mask.shape[0]
                        and 0 <= next_col < mask.shape[1]
                        and mask[next_row, next_col]
                        and not visited[next_row, next_col]
                    ):
                        visited[next_row, next_col] = True
                        queue.append((next_row, next_col))

        largest = max(largest, size)

    return largest / float(total or 1)


def _laplacian_energy(gray_array):
    center = gray_array * 4.0
    up = np.roll(gray_array, 1, axis=0)
    down = np.roll(gray_array, -1, axis=0)
    left = np.roll(gray_array, 1, axis=1)
    right = np.roll(gray_array, -1, axis=1)
    energy = np.abs(center - up - down - left - right)
    return energy.astype(np.float32)


def _extract_software_tag(exif):
    try:
        software_value = exif.get(ExifTags.Base.Software)
    except Exception:
        software_value = None

    if not software_value:
        return ''
    if isinstance(software_value, bytes):
        software_value = software_value.decode(errors='ignore')
    return str(software_value).strip()


def perform_ela(image_path, quality=92):
    try:
        with Image.open(image_path) as source_image:
            original = _resize_for_analysis(source_image.convert('RGB'))

        temp_buffer = BytesIO()
        original.save(temp_buffer, format='JPEG', quality=quality)
        temp_buffer.seek(0)
        with Image.open(temp_buffer) as resaved_image:
            resaved = resaved_image.convert('RGB')

        original_array = np.asarray(original, dtype=np.int16)
        resaved_array = np.asarray(resaved, dtype=np.int16)
        return np.abs(original_array - resaved_array).astype(np.float32)
    except Exception:
        return None


def detect_tampering(image_path, quality=92):
    results = {
        'ela_mean': None,
        'ela_std': None,
        'ela_threshold': None,
        'suspicious_pixel_percent': 0.0,
        'is_tampered': False,
        'error': None,
    }

    ela_diff = perform_ela(image_path, quality=quality)
    if ela_diff is None:
        results['error'] = 'Failed to process image'
        return results

    try:
        with Image.open(image_path) as source_image:
            exif = source_image.getexif()
            software_tag = _extract_software_tag(exif)
    except Exception:
        software_tag = ''

    ela_magnitude = np.max(ela_diff, axis=2)
    gray_array = _grayscale(ela_diff)
    ela_mean = float(np.mean(ela_magnitude))
    ela_std = float(np.std(ela_magnitude))
    percentile_98 = float(np.percentile(ela_magnitude, 98))
    ela_threshold = max(ela_mean + (2.5 * ela_std), percentile_98 * 0.65, 12.0)

    raw_mask = ela_magnitude >= ela_threshold
    dense_mask = _neighbor_count(raw_mask) >= 4
    suspicious_mask = np.logical_and(raw_mask, dense_mask)
    suspicious_percent = float(np.mean(suspicious_mask) * 100.0)
    component_ratio = _largest_component_ratio(suspicious_mask)

    laplacian = _laplacian_energy(gray_array)
    block_energy = _block_mean(laplacian, block_size=32)
    block_median = float(np.median(block_energy))
    block_mad = float(np.median(np.abs(block_energy - block_median))) + 1e-6
    block_outliers = np.abs(block_energy - block_median) > (3.5 * block_mad)
    block_outlier_percent = float(np.mean(block_outliers) * 100.0)

    software_lower = software_tag.lower()
    editor_flag = any(keyword in software_lower for keyword in EDITOR_KEYWORDS)
    ai_flag = any(keyword in software_lower for keyword in AI_KEYWORDS)

    anomaly_score = 0.0
    anomaly_score += min(suspicious_percent / 10.0, 1.0) * 0.35
    anomaly_score += min(component_ratio / 0.60, 1.0) * 0.20
    anomaly_score += min(block_outlier_percent / 18.0, 1.0) * 0.20
    anomaly_score += min(max(ela_mean - 6.0, 0.0) / 14.0, 1.0) * 0.10
    if editor_flag:
        anomaly_score += 0.20
    if ai_flag:
        anomaly_score += 0.35

    is_tampered = (
        anomaly_score >= 0.60
        or (ai_flag and anomaly_score >= 0.40)
        or (editor_flag and suspicious_percent >= 1.5 and component_ratio >= 0.18)
    )

    results['ela_mean'] = ela_mean
    results['ela_std'] = ela_std
    results['ela_threshold'] = float(ela_threshold)
    results['suspicious_pixel_percent'] = suspicious_percent
    results['is_tampered'] = bool(is_tampered)
    return results
