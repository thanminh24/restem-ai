FROM python:3.11-slim AS builder

WORKDIR /build

RUN apt-get update \
    && apt-get install -y --no-install-recommends build-essential \
    && rm -rf /var/lib/apt/lists/*

COPY backend/requirements.txt ./requirements.txt
# Ultralytics declares an unqualified torch dependency. PyPI resolves that to
# CUDA-enabled Linux wheels (several GB of NVIDIA libraries) even though this
# production image has no GPU runtime. Install CPU wheels first so the normal
# resolver reuses them instead of bloating every build and deployment.
RUN pip install --no-cache-dir --user \
        --index-url https://download.pytorch.org/whl/cpu \
        torch==2.6.0 torchvision==0.21.0 \
    && pip install --no-cache-dir --user -r requirements.txt

# ── runtime stage ────────────────────────────────────────────────────────────
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH=/root/.local/bin:$PATH

WORKDIR /app

# opencv-python-headless (detection domain) needs these .so libs at runtime;
# libgomp1 is required by torch/ultralytics.  The lecture renderer also needs
# FFmpeg and a deterministic Unicode-capable font in the production image.
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        ffmpeg \
        fonts-dejavu-core \
        libglib2.0-0 \
        libsm6 \
        libxext6 \
        libxrender1 \
        libgomp1 \
        libgl1 \
    && rm -rf /var/lib/apt/lists/*

COPY --from=builder /root/.local /root/.local
COPY backend ./backend
COPY db ./db
COPY prompts ./prompts
COPY pytest.ini ./pytest.ini

EXPOSE 8000

HEALTHCHECK --interval=10s --timeout=5s --retries=5 --start-period=30s \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/health')"

# The image is exposed only to the Compose app network, where nginx is the
# sole HTTP ingress. Trust its forwarding headers so request.client.host is the
# visitor IP instead of the shared nginx container IP (used by rate limiting).
CMD ["uvicorn", "backend.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "*"]
