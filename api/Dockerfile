# syntax=docker/dockerfile:1
FROM python:3.11-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    DATA_DIR=/data

# Tesseract is used for OCR of image-only documents.
RUN apt-get update \
 && apt-get install -y --no-install-recommends tesseract-ocr curl \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Set INSTALL_ML=1 to include the local-LLM stack (large image).
ARG INSTALL_ML=0
COPY requirements*.txt ./
RUN if [ "$INSTALL_ML" = "1" ]; then pip install -r requirements-ml.txt; else pip install -r requirements.txt; fi

COPY app ./app
COPY main.py ./

RUN useradd --create-home --uid 10001 appuser \
 && mkdir -p /data && chown appuser /data
USER appuser

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --retries=3 CMD curl -fsS http://localhost:8000/health || exit 1
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
