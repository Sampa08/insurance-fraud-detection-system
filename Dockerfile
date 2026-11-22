# ── Base image ────────────────────────────────────────────────────────────────
FROM python:3.12-slim-bookworm

# ── System dependencies ───────────────────────────────────────────────────────
RUN apt-get update && apt-get install -y --no-install-recommends \
    # OpenCV / YOLO / ultralytics
    libgl1 \
    libglib2.0-0 \
    libsm6 \
    libxext6 \
    libxrender1 \
    # OCR
    tesseract-ocr \
    # HEIC image support
    libheif-dev \
    # Misc
    gcc \
    && rm -rf /var/lib/apt/lists/*

# ── Python dependencies ───────────────────────────────────────────────────────
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# ── App code ──────────────────────────────────────────────────────────────────
COPY . .

# ── Static files ──────────────────────────────────────────────────────────────
RUN python manage.py collectstatic --noinput || true

# ── Start ─────────────────────────────────────────────────────────────────────
EXPOSE 8080
CMD python manage.py migrate --noinput && \
    gunicorn --workers 2 --threads 2 --bind 0.0.0.0:$PORT --timeout 120 fraud_detection_system.wsgi
