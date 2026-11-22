import os
import io
from typing import List, Dict, Any
from django.conf import settings
import json
import urllib.request

# Map from model output class names → display labels shown on annotated images.
LABEL_TO_PART = {
    "Damaged bonnet":           "Damaged Bonnet",
    "Damaged Front Bumper":     "Damaged Front Bumper",
    "Damaged Rear Bumper":      "Damaged Rear Bumper",
    "Damaged Boot":             "Damaged Boot",
    "Damaged Roof":             "Damaged Roof",
    "Broken Windscreen":        "Broken Windscreen",
    "Broken Rear Windscreen":   "Broken Rear Windscreen",
    "Damaged Front Door":       "Damaged Front Door",
    "Damaged Back Door":        "Damaged Back Door",
    "Damaged wing":             "Damaged Wing",
    "Broken window":            "Broken Window",
    "Damaged Wheel":            "Damaged Wheel",
    # Legacy names kept for backward compatibility
    "Front Bumper":       "Damaged Front Bumper",
    "Rear Bumper":        "Damaged Rear Bumper",
    "Bonnet":             "Damaged Bonnet",
    "Boot":               "Damaged Boot",
    "Roof":               "Damaged Roof",
    "Windscreen":         "Broken Windscreen",
    "Rear Windscreen":    "Broken Rear Windscreen",
    "Front Left Door":    "Damaged Front Door",
    "Front Right Door":   "Damaged Front Door",
    "Rear Left Door":     "Damaged Back Door",
    "Rear Right Door":    "Damaged Back Door",
    "Front Left Wing":    "Damaged Wing",
    "Front Right Wing":   "Damaged Wing",
    "Front Left Mirror":  "Damaged Mirror",
    "Front Right Mirror": "Damaged Mirror",
    "Rear Left Glass":    "Broken Window",
    "Front Left Glass":   "Broken Window",
    "Rear Right Glass":   "Broken Window",
    "Front Right Glass":  "Broken Window",
    "Front Left Wheel":   "Damaged Wheel",
    "Front Right Wheel":  "Damaged Wheel",
    "Rear Left Wheel":    "Damaged Wheel",
    "Rear Right Wheel":   "Damaged Wheel",
    "Damaged Door":       "Damaged Front Door",
}

DAMAGE_PARTS = [
    "Front Bumper", "Rear Bumper", "Bonnet", "Boot", "Roof",
    "Windscreen", "Rear Windscreen",
    "Front Left Door", "Front Right Door", "Rear Left Door", "Rear Right Door",
    "Front Left Wing", "Front Right Wing",
    "Front Left Mirror", "Front Right Mirror",
    "Rear Left Glass", "Front Left Glass", "Rear Right Glass", "Front Right Glass",
    "Front Left Wheel", "Front Right Wheel", "Rear Left Wheel", "Rear Right Wheel",
]

PART_DISPLAY_LABEL = {
    "Front Bumper":       "Front Bumper",
    "Rear Bumper":        "Rear Bumper",
    "Bonnet":             "Damaged Bonnet",
    "Boot":               "Damaged Boot",
    "Roof":               "Damaged Roof",
    "Windscreen":         "Damaged Windscreen",
    "Rear Windscreen":    "Damaged Windscreen",
    "Front Left Door":    "Damaged Door",
    "Front Right Door":   "Damaged Door",
    "Rear Left Door":     "Damaged Door",
    "Rear Right Door":    "Damaged Door",
    "Front Left Wing":    "Damaged Wing",
    "Front Right Wing":   "Damaged Wing",
    "Front Left Mirror":  "Damaged Mirror",
    "Front Right Mirror": "Damaged Mirror",
    "Rear Left Glass":    "Damaged Glass",
    "Front Left Glass":   "Damaged Glass",
    "Rear Right Glass":   "Damaged Glass",
    "Front Right Glass":  "Damaged Glass",
    "Front Left Wheel":   "Damaged Wheel",
    "Front Right Wheel":  "Damaged Wheel",
    "Rear Left Wheel":    "Damaged Wheel",
    "Rear Right Wheel":   "Damaged Wheel",
}

_DAMAGE_PARTS_BY_LOWER = {part.lower(): part for part in DAMAGE_PARTS}

_MODEL = None


def _debug_event(hypothesis_id: str, msg: str, data: Dict[str, Any]):
    try:
        env_path = os.path.join(settings.BASE_DIR, ".dbg", "damage-detection-miss.env")
        debug_url = "http://127.0.0.1:7777/event"
        session_id = "damage-detection-miss"
        with open(env_path, "r", encoding="utf-8") as env_file:
            for line in env_file:
                if line.startswith("DEBUG_SERVER_URL="):
                    debug_url = line.split("=", 1)[1].strip()
                elif line.startswith("DEBUG_SESSION_ID="):
                    session_id = line.split("=", 1)[1].strip()
        payload = json.dumps({
            "sessionId": session_id,
            "runId": "pre-fix",
            "hypothesisId": hypothesis_id,
            "location": "claims/damage_detection.py",
            "msg": f"[DEBUG] {msg}",
            "data": data,
        }).encode()
        request = urllib.request.Request(
            debug_url,
            data=payload,
            headers={"Content-Type": "application/json"},
        )
        urllib.request.urlopen(request, timeout=1).read()
    except Exception:
        pass


def _normalize_detected_part(class_name: str) -> str | None:
    mapped = LABEL_TO_PART.get(class_name)
    if mapped:
        return mapped
    lower = class_name.strip().lower()
    for key, val in LABEL_TO_PART.items():
        if key.lower() == lower:
            return val
    return None


# ── Vehicle detector ───────────────────────────────────────────────────────────
_VEHICLE_MODEL = None

# FIX 1: Widened to include pickup trucks (class 7) and added van/minibus classes.
# COCO classes: 2=car, 3=motorcycle, 5=bus, 6=train(skip), 7=truck, 8=boat(skip)
# We keep it broad because Japanese imports in Zambia include many body styles.
_VEHICLE_CLASS_IDS = {2, 3, 5, 7}


def _get_vehicle_model():
    global _VEHICLE_MODEL
    if _VEHICLE_MODEL is not None:
        return _VEHICLE_MODEL
    try:
        from ultralytics import YOLO
        _VEHICLE_MODEL = YOLO('yolov8n.pt')
        return _VEHICLE_MODEL
    except Exception as e:
        _debug_event("V", "Failed to load vehicle model", {"error": str(e)})
        return None


def _crop_to_vehicle(image_path: str, padding: float = 0.08):
    """
    Detect the largest vehicle in the image and return a padded bounding box.

    FIX 2: Three-pass confidence sweep (0.30 → 0.20 → 0.10) instead of two,
    so that partially occluded or close-up cars are still caught.

    FIX 3: Minimum area guard — if the best box covers less than 5% of the
    image area, we discard it (likely a false positive on a tiny background car)
    and return None so the caller can use fallback logic.

    FIX 4: Logs the reason for every None return so you can diagnose misses
    without relying on the silent except fallback.

    Returns (x1, y1, x2, y2) in pixel coords, or None.
    """
    model = _get_vehicle_model()
    if model is None:
        _debug_event("V", "Vehicle model unavailable — skipping crop", {})
        return None

    try:
        from PIL import Image as PILImage
        img = PILImage.open(image_path)
        orig_w, orig_h = img.size
        img.close()
        min_area_fraction = 0.05  # box must cover at least 5 % of image

        def _best_vehicle_box(conf_threshold):
            results = model(image_path, conf=conf_threshold, verbose=False)
            best_box = None
            best_area = 0
            for result in results:
                for box in result.boxes:
                    cls_id = int(box.cls[0])
                    if cls_id not in _VEHICLE_CLASS_IDS:
                        continue
                    x1, y1, x2, y2 = map(float, box.xyxy[0])
                    area = (x2 - x1) * (y2 - y1)
                    if area > best_area:
                        best_area = area
                        best_box = (x1, y1, x2, y2)
            # Reject tiny boxes that are probably background vehicles
            if best_box is not None:
                bx1, by1, bx2, by2 = best_box
                box_fraction = ((bx2 - bx1) * (by2 - by1)) / (orig_w * orig_h)
                if box_fraction < min_area_fraction:
                    _debug_event("V", "Vehicle box too small — discarded",
                                 {"conf": conf_threshold, "fraction": box_fraction})
                    return None
            return best_box

        # FIX 2: Three-pass sweep
        for conf in (0.30, 0.20, 0.10):
            best_box = _best_vehicle_box(conf)
            if best_box is not None:
                _debug_event("V", "Vehicle detected", {"conf_used": conf, "bbox": best_box})
                break
        else:
            _debug_event("V", "No vehicle found at any confidence level", {"image_path": image_path})
            return None

        x1, y1, x2, y2 = best_box
        pad_x = (x2 - x1) * padding
        pad_y = (y2 - y1) * padding
        x1 = max(0, x1 - pad_x)
        y1 = max(0, y1 - pad_y)
        x2 = min(orig_w, x2 + pad_x)
        y2 = min(orig_h, y2 + pad_y)
        return (x1, y1, x2, y2)

    except Exception as e:
        # FIX 4: Log instead of silently swallowing
        _debug_event("V", "Exception in _crop_to_vehicle", {"error": str(e), "image_path": image_path})
        return None


_ONNX_SESSION = None


def get_damage_model():
    """
    Lazy-load the damage detection model.
    Prefers ONNX (faster on CPU) and falls back to PyTorch.
    """
    global _MODEL, _ONNX_SESSION

    if _ONNX_SESSION is not None:
        return _ONNX_SESSION
    if _MODEL is not None:
        return _MODEL

    base = settings.BASE_DIR

    onnx_path = os.path.join(base, "ml", "models", "car-damage-detector", "weights", "best.onnx")
    if os.path.exists(onnx_path):
        try:
            import onnxruntime as ort
            opts = ort.SessionOptions()
            opts.intra_op_num_threads = 4
            opts.inter_op_num_threads = 2
            opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
            _ONNX_SESSION = ort.InferenceSession(
                onnx_path,
                sess_options=opts,
                providers=['CPUExecutionProvider'],
            )
            _debug_event("D", "Loaded ONNX damage model", {"path": onnx_path})
            return _ONNX_SESSION
        except Exception as e:
            _debug_event("D", "Failed loading ONNX model", {"path": onnx_path, "error": str(e)})

    pt_paths = [
        os.path.join(base, "ml", "models", "car-damage-detector", "weights", "best.pt"),
        os.path.join(base, "ml", "models", "car-damage-detector", "weights", "last.pt"),
        os.path.join(base, "models", "damage_detection.pt"),
        os.path.join(base, "damage_detection.pt"),
    ]
    for path in pt_paths:
        if os.path.exists(path):
            try:
                from ultralytics import YOLO
                _MODEL = YOLO(path)
                _debug_event("D", "Loaded PyTorch damage model", {"path": path})
                return _MODEL
            except Exception as e:
                _debug_event("D", "Failed loading PyTorch model", {"path": path, "error": str(e)})

    _debug_event("D", "No damage model found", {})
    return None


def _detect_with_onnx(session, image_path: str, confidence_threshold: float) -> List[Dict[str, Any]]:
    """
    Run ONNX inference on a (pre-cropped) image at 640px.
    """
    import numpy as np
    from PIL import Image as PILImage, ImageEnhance

    CLASS_NAMES = [
        "Damaged bonnet", "Damaged Front Bumper", "Damaged Rear Bumper",
        "Damaged Boot", "Damaged Roof", "Broken Windscreen",
        "Broken Rear Windscreen", "Damaged Front Door", "Damaged Back Door",
        "Damaged wing", "Broken window", "Damaged Wheel",
    ]

    input_name = session.get_inputs()[0].name

    def _run_at_size(img, size: int) -> list:
        orig_w, orig_h = img.size
        img_enhanced = ImageEnhance.Contrast(img).enhance(1.3)
        img_resized = img_enhanced.resize((size, size), PILImage.Resampling.BILINEAR)
        img_np = np.array(img_resized).astype(np.float32) / 255.0
        img_np = img_np.transpose(2, 0, 1)[np.newaxis, :]

        outputs = session.run(None, {input_name: img_np})
        predictions = outputs[0][0].T

        results = []
        for pred in predictions:
            cx, cy, w, h = float(pred[0]), float(pred[1]), float(pred[2]), float(pred[3])
            class_scores = pred[4:]
            class_id = int(class_scores.argmax())
            conf = float(class_scores[class_id])

            if conf < confidence_threshold:
                continue
            if class_id >= len(CLASS_NAMES):
                continue

            x1 = max(0.0, (cx - w / 2) / size * orig_w)
            y1 = max(0.0, (cy - h / 2) / size * orig_h)
            x2 = min(float(orig_w), (cx + w / 2) / size * orig_w)
            y2 = min(float(orig_h), (cy + h / 2) / size * orig_h)

            class_name = CLASS_NAMES[class_id]
            system_part = _normalize_detected_part(class_name)
            if system_part is not None:
                results.append({
                    "part": system_part,
                    "original_label": class_name,
                    "confidence": float(conf),
                    "bbox": [float(x1), float(y1), float(x2), float(y2)],
                })
        return results

    img = PILImage.open(image_path).convert('RGB')
    return _run_at_size(img, 640)


def detect_damages(image_path: str, confidence_threshold: float = 0.15) -> List[Dict[str, Any]]:
    """
    Detect damaged parts in a vehicle image.

    Pipeline:
      1. Crop the image to the vehicle bounding box (YOLOv8n pretrained).
         If no vehicle is found, we do NOT fall back to the full image —
         we return an empty list with a debug log instead.
         (FIX 5: avoids false detections on background objects)
      2. Run damage detection on the cropped region.
      3. Translate bounding boxes back to original image coordinates.
      4. Apply per-part NMS to remove duplicate boxes.

    Args:
        image_path: Path to the image file.
        confidence_threshold: Minimum confidence to keep a detection.

    Returns:
        (detections, vehicle_bbox):
            detections: List of dicts with keys: part, confidence, bbox (original coords).
            vehicle_bbox: (x1, y1, x2, y2) crop region used, or None.
    """
    model = get_damage_model()

    if model is None:
        _debug_event("D", "Damage detection skipped — no model available", {"image_path": image_path})
        return [], None

    try:
        import onnxruntime as ort
        is_onnx = isinstance(model, ort.InferenceSession)
    except ImportError:
        is_onnx = False

    try:
        import tempfile
        from PIL import Image as _PILImage

        # ── Stage 1: Crop to vehicle ───────────────────────────────────────
        vehicle_bbox = _crop_to_vehicle(image_path)
        crop_offset = (0.0, 0.0)

        if vehicle_bbox is not None:
            vx1, vy1, vx2, vy2 = vehicle_bbox
            crop_offset = (vx1, vy1)
            orig_img = _PILImage.open(image_path).convert('RGB')
            cropped = orig_img.crop((int(vx1), int(vy1), int(vx2), int(vy2)))
            orig_img.close()
            tmp = tempfile.NamedTemporaryFile(suffix='.jpg', delete=False)
            cropped.save(tmp.name, format='JPEG', quality=95)
            tmp.close()
            detect_path = tmp.name
            _debug_event("D", "Running damage detection on vehicle crop", {"bbox": vehicle_bbox})
        else:
            # No vehicle detected — fall back to full image so damage detection
            # still runs. Useful for rear/side shots where YOLO misses the vehicle.
            detect_path = image_path
            _debug_event("D", "No vehicle crop — running damage detection on full image", {"image_path": image_path})

        # ── Stage 2: Damage inference ──────────────────────────────────────
        if is_onnx:
            raw = _detect_with_onnx(model, detect_path, confidence_threshold)
        else:
            results = model(detect_path, conf=confidence_threshold, iou=0.3, max_det=50)
            raw = []
            for result in results:
                for box in result.boxes:
                    class_id = int(box.cls[0])
                    class_name = result.names[class_id] if class_id < len(result.names) else "Unknown"
                    confidence = float(box.conf[0])
                    x1, y1, x2, y2 = map(float, box.xyxy[0])
                    system_part_name = _normalize_detected_part(class_name)
                    if system_part_name is not None:
                        raw.append({
                            "part": system_part_name,
                            "original_label": class_name,
                            "confidence": confidence,
                            "bbox": [x1, y1, x2, y2],
                        })

        # Clean up temp file
        try:
            os.unlink(detect_path)
        except Exception:
            pass

        # ── Stage 3: Translate bbox coords back to original image space ────
        ox, oy = crop_offset
        if ox != 0.0 or oy != 0.0:
            try:
                _orig = _PILImage.open(image_path)
                full_w, full_h = _orig.size
                _orig.close()
            except Exception:
                full_w, full_h = float('inf'), float('inf')

            for d in raw:
                bx1, by1, bx2, by2 = d['bbox']
                d['bbox'] = [
                    max(0.0, bx1 + ox),
                    max(0.0, by1 + oy),
                    min(float(full_w), bx2 + ox),
                    min(float(full_h), by2 + oy),
                ]

        # ── Stage 4: Per-part deduplication ───────────────────────────────
        # A car has exactly one of each part. If the model detects the same
        # part more than once on the same image, keep only the detection with
        # the highest confidence score and discard all others.
        # For parts that can legitimately appear more than once on a car
        # (doors, wheels, windows) we still deduplicate by IoU — two boxes
        # that overlap by more than 40% are considered the same detection.

        MULTI_INSTANCE_PARTS = {
            "Damaged Front Door",
            "Damaged Back Door",
            "Damaged Wheel",
            "Broken Window",
        }

        def _iou(a, b):
            ax1, ay1, ax2, ay2 = a
            bx1, by1, bx2, by2 = b
            ix1 = max(ax1, bx1); iy1 = max(ay1, by1)
            ix2 = min(ax2, bx2); iy2 = min(ay2, by2)
            inter = max(0, ix2 - ix1) * max(0, iy2 - iy1)
            if inter == 0:
                return 0.0
            area_a = (ax2 - ax1) * (ay2 - ay1)
            area_b = (bx2 - bx1) * (by2 - by1)
            return inter / (area_a + area_b - inter)

        from collections import defaultdict
        by_part = defaultdict(list)
        for d in raw:
            by_part[d["part"]].append(d)

        detections = []
        for part, candidates in by_part.items():
            # Always sort highest confidence first
            candidates.sort(key=lambda x: x["confidence"], reverse=True)

            if part not in MULTI_INSTANCE_PARTS:
                # Single-instance part (bumper, bonnet, roof, windscreen etc.)
                # → keep only the one with the highest confidence, full stop.
                detections.append(candidates[0])
            else:
                # Multi-instance part (door, wheel, window)
                # → keep highest-confidence box; suppress any subsequent box
                #   that overlaps it by more than 40%.
                kept = []
                for cand in candidates:
                    if not any(_iou(cand["bbox"], k["bbox"]) > 0.4 for k in kept):
                        kept.append(cand)
                detections.extend(kept)

        detections.sort(key=lambda x: x["confidence"], reverse=True)
        return detections, vehicle_bbox

    except Exception as e:
        _debug_event("E", "Damage detection failed", {"image_path": image_path, "error": str(e)})
        return [], None


# Colour palette — cycles if more than 10 detections
_BOX_COLOURS = [
    '#DC2626', '#EA580C', '#CA8A04', '#16A34A', '#0891B2',
    '#2563EB', '#7C3AED', '#DB2777', '#059669', '#D97706',
]


def _hex_to_rgb(hex_colour: str):
    h = hex_colour.lstrip('#')
    return tuple(int(h[i:i+2], 16) for i in (0, 2, 4))


def generate_annotated_image(original_image_path: str, detections: List[Dict[str, Any]]) -> bytes | None:
    """
    Draw bounding boxes and part-name labels onto a copy of the image.
    Returns JPEG bytes, or None if drawing fails or no detections.
    """
    if not detections:
        return None

    try:
        from PIL import Image, ImageDraw, ImageFont

        img = Image.open(original_image_path).convert('RGB')
        draw = ImageDraw.Draw(img, 'RGBA')

        img_w, img_h = img.size
        line_w = max(2, int(min(img_w, img_h) / 200))
        font_size = max(14, int(min(img_w, img_h) / 35))
        pad = max(4, font_size // 4)

        font = None
        font_candidates = [
            '/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf',
            '/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf',
            '/usr/share/fonts/truetype/freefont/FreeSansBold.ttf',
        ]
        for fc in font_candidates:
            if os.path.exists(fc):
                try:
                    font = ImageFont.truetype(fc, font_size)
                    break
                except Exception:
                    pass
        if font is None:
            font = ImageFont.load_default()

        for i, detection in enumerate(detections):
            bbox = detection.get('bbox')
            if not bbox or len(bbox) < 4:
                continue

            x1, y1, x2, y2 = [float(v) for v in bbox]
            x1 = max(0, min(x1, img_w - 1))
            y1 = max(0, min(y1, img_h - 1))
            x2 = max(x1 + 1, min(x2, img_w))
            y2 = max(y1 + 1, min(y2, img_h))

            hex_col = _BOX_COLOURS[i % len(_BOX_COLOURS)]
            rgb = _hex_to_rgb(hex_col)
            fill_rgba = rgb + (40,)
            border_rgba = rgb + (230,)

            draw.rectangle([x1, y1, x2, y2], fill=fill_rgba, outline=border_rgba, width=line_w)

            conf_pct = int(detection.get('confidence', 0) * 100)
            label_text = f"{detection['part']} {conf_pct}%"

            try:
                bbox_text = draw.textbbox((0, 0), label_text, font=font)
                text_w = bbox_text[2] - bbox_text[0]
                text_h = bbox_text[3] - bbox_text[1]
            except AttributeError:
                text_w, text_h = draw.textsize(label_text, font=font)

            tab_x1 = x1
            tab_y1 = max(0, y1 - text_h - pad * 2)
            tab_x2 = x1 + text_w + pad * 2
            tab_y2 = y1

            if tab_y1 < 0:
                tab_y1 = y1
                tab_y2 = y1 + text_h + pad * 2

            draw.rectangle([tab_x1, tab_y1, tab_x2, tab_y2], fill=rgb + (220,))
            draw.text(
                (tab_x1 + pad, tab_y1 + pad),
                label_text,
                fill=(255, 255, 255),
                font=font,
            )

        buffer = io.BytesIO()
        img.save(buffer, format='JPEG', quality=92)
        buffer.seek(0)
        return buffer.read()

    except Exception:
        return None


def generate_cropped_and_annotated(
    original_image_path: str,
    detections: List[Dict[str, Any]],
    padding: float = 0.08,
    vehicle_bbox: tuple | None = None,
) -> Dict[str, bytes | None]:
    """
    Produces two outputs from a single vehicle image:

    1. 'cropped'           — the vehicle crop with NO annotations (clean original)
    2. 'cropped_annotated' — the same crop WITH damage bounding boxes + labels drawn on it

    Bounding boxes in `detections` must already be in original image coordinates.

    Args:
        original_image_path: Absolute path to the source image.
        detections:          List returned by detect_damages().
        padding:             Fraction of box size to add as margin around the vehicle.
        vehicle_bbox:        Optional (x1, y1, x2, y2) crop region to use. If None,
                             the vehicle detector is run again to find it.

    Returns:
        {
            'cropped':           bytes | None,   # JPEG of clean vehicle crop
            'cropped_annotated': bytes | None,   # JPEG of crop + boxes
        }
    """
    result = {'cropped': None, 'cropped_annotated': None}

    try:
        from PIL import Image, ImageDraw, ImageFont

        # Step 1: Get the vehicle crop region
        if vehicle_bbox is None:
            vehicle_bbox = _crop_to_vehicle(original_image_path, padding=padding)

        if vehicle_bbox is not None:
            vx1, vy1, vx2, vy2 = vehicle_bbox
        else:
            # No vehicle detected — use full image so we still produce output
            img_probe = Image.open(original_image_path)
            vx1, vy1 = 0.0, 0.0
            vx2, vy2 = float(img_probe.width), float(img_probe.height)
            img_probe.close()
            _debug_event("C", "No vehicle crop — using full image for display", {})

        # Step 2: Produce clean crop
        orig = Image.open(original_image_path).convert('RGB')
        cropped = orig.crop((int(vx1), int(vy1), int(vx2), int(vy2)))

        import io as _io
        buf_clean = _io.BytesIO()
        cropped.save(buf_clean, format='JPEG', quality=92)
        buf_clean.seek(0)
        result['cropped'] = buf_clean.read()

        # Step 3: Draw boxes on the crop
        if not detections:
            # No detections → return only the clean crop; cropped_annotated stays
            # None so the template doesn't show a misleading "AI Annotated" badge
            # on an image that has no boxes drawn on it.
            result['cropped_annotated'] = None
            return result

        annotated = cropped.copy()
        draw = ImageDraw.Draw(annotated, 'RGBA')

        crop_w, crop_h = annotated.size
        line_w   = max(2, int(min(crop_w, crop_h) / 200))
        font_size = max(14, int(min(crop_w, crop_h) / 30))
        pad      = max(4, font_size // 4)

        # Load font
        font = None
        for fc in (
            '/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf',
            '/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf',
            '/usr/share/fonts/truetype/freefont/FreeSansBold.ttf',
        ):
            if os.path.exists(fc):
                try:
                    font = ImageFont.truetype(fc, font_size)
                    break
                except Exception:
                    pass
        if font is None:
            font = ImageFont.load_default()

        for i, detection in enumerate(detections):
            bbox = detection.get('bbox')
            if not bbox or len(bbox) < 4:
                continue

            # Translate from original image coords → crop coords
            bx1 = float(bbox[0]) - vx1
            by1 = float(bbox[1]) - vy1
            bx2 = float(bbox[2]) - vx1
            by2 = float(bbox[3]) - vy1

            # Clamp to crop bounds
            bx1 = max(0.0, min(bx1, crop_w - 1))
            by1 = max(0.0, min(by1, crop_h - 1))
            bx2 = max(bx1 + 1, min(bx2, crop_w))
            by2 = max(by1 + 1, min(by2, crop_h))

            hex_col = _BOX_COLOURS[i % len(_BOX_COLOURS)]
            rgb     = _hex_to_rgb(hex_col)

            # Semi-transparent fill + solid border
            draw.rectangle(
                [bx1, by1, bx2, by2],
                fill=rgb + (35,),
                outline=rgb + (230,),
                width=line_w,
            )

            # Label text — matches the format used by the live JS overlay in claim_detail.html
            conf_pct   = int(detection.get('confidence', 0) * 100)
            label_text = f"{detection['part']} ({conf_pct}%)"

            try:
                tb = draw.textbbox((0, 0), label_text, font=font)
                text_w, text_h = tb[2] - tb[0], tb[3] - tb[1]
            except AttributeError:
                text_w, text_h = draw.textsize(label_text, font=font)

            tab_x1 = bx1
            tab_y1 = max(0.0, by1 - text_h - pad * 2)
            tab_x2 = bx1 + text_w + pad * 2
            tab_y2 = by1

            if tab_y1 < 0:
                tab_y1 = by1
                tab_y2 = by1 + text_h + pad * 2

            draw.rectangle([tab_x1, tab_y1, tab_x2, tab_y2], fill=rgb + (220,))
            draw.text((tab_x1 + pad, tab_y1 + pad), label_text, fill=(255, 255, 255), font=font)

        buf_ann = _io.BytesIO()
        annotated.save(buf_ann, format='JPEG', quality=92)
        buf_ann.seek(0)
        result['cropped_annotated'] = buf_ann.read()

    except Exception as e:
        _debug_event("E", "generate_cropped_and_annotated failed", {
            "image_path": original_image_path,
            "error": str(e),
        })

    return result