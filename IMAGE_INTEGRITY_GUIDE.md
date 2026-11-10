# Insurance Fraud Detection System - Image Integrity Guide

## What Counts as "Edited" for This System?

The system's image integrity analysis flags images that show signs of:

### 1. Direct Pixel Manipulation
- Cutting/copying/pasting sections of the image (e.g., adding/removing damage)
- Using healing/clone stamp tools
- Content-aware fill operations
- Painting or drawing on the image

### 2. Heavy Enhancement or Filtering
- Extreme contrast/brightness adjustments
- Heavy sharpening beyond normal camera output
- Aggressive noise reduction
- Significant color grading or filter application

### 3. Software Signatures in EXIF
- Editing software in metadata (Photoshop, GIMP, Snapseed, Canva, etc.)
- AI generation or upscaling tools (Midjourney, Stable Diffusion, Remini, etc.)

### 4. Compression Artifact Inconsistencies
- Uneven error levels across the image (ELA detects this)
- Blocky artifacts in localized regions

## How to Present This to Stakeholders

When showing the system's analysis:
- Explain that this is a **lightweight, automated first-pass check**
- It is NOT a definitive "proof of forgery"
- It identifies images that **warrant further manual review**
- Use it to prioritize which claims need deeper investigation
- Always verify findings with additional evidence and context

## How the Analysis Works

1. **Error Level Analysis (ELA):** Resaves the image at fixed quality and compares pixel differences
2. **Statistical Thresholding:** Looks for localized high-difference regions
3. **EXIF Metadata Check:** Scans for editing/AI software tags
4. **Block Energy Analysis:** Examines 32x32 pixel blocks for unusual compression artifacts
5. **Component Ratio Check:** Measures if suspicious pixels form large connected regions

## What It Doesn't Catch

- Minor cropping/rotating (usually legitimate for orientation)
- Subtle brightness adjustments within normal ranges
- Images edited with all metadata stripped
- Very sophisticated forgeries designed to evade ELA

## Management Command

To re-run analysis on all existing images:
```bash
python manage.py extract_claim_image_metadata
```
