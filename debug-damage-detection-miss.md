[OPEN] Damage detection misses on uploaded accident images

## Session
- Session ID: `damage-detection-miss`
- Date: 2026-07-23
- Symptom: Uploaded accident images are not reliably showing detected damaged parts and damaged areas on the claim detail page.
- Expected: The trained YOLO model should inspect uploaded claim images, identify damaged parts, store detections on `ClaimImage`, and render both the part list and bounding boxes in the claim detail UI.

## Hypotheses
1. The confidence threshold is too high, so valid detections are being dropped.
2. The YOLO class names do not map cleanly into the project’s part taxonomy.
3. The runtime model path does not point to the trained weights file.
4. Detections are saved, but the claim detail template does not render them correctly.
5. Some uploaded images are processed, but inference returns empty results for the current training quality or preprocessing path.

## Plan
1. Inspect the runtime detection pipeline and template rendering flow.
2. Collect evidence from the trained model path, saved `ClaimImage.detected_damages`, and management-command backfill behavior.
3. Apply the smallest fix supported by evidence.
4. Verify with existing and newly uploaded claim images.
