# syntax=docker/dockerfile:1
FROM python:3.11-slim AS app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    DATA_DIR=/data

# Tesseract is used for OCR of image-only documents.
RUN apt-get update \
 && apt-get install -y --no-install-recommends tesseract-ocr curl \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Set INSTALL_ML=1 to include the llmware RAG stack (large image).
ARG INSTALL_ML=0
COPY requirements*.txt ./
RUN if [ "$INSTALL_ML" = "1" ]; then pip install -r requirements-ml.txt; else pip install -r requirements.txt; fi
# Set INSTALL_LLM=1 for the local LLM answer grader (feature 5): llama.cpp is compiled for a portable
# CPU target (GGML_NATIVE=OFF) so the image runs on any x86-64 host. Without it, grading uses the rules.
ARG INSTALL_LLM=0
RUN if [ "$INSTALL_LLM" = "1" ]; then \
      apt-get update && apt-get install -y --no-install-recommends build-essential cmake \
      && CMAKE_ARGS="-DGGML_NATIVE=OFF" pip install -r requirements-llm.txt \
      && apt-get purge -y build-essential cmake && apt-get autoremove -y && rm -rf /var/lib/apt/lists/*; \
    fi

COPY app ./app
COPY main.py ./

RUN useradd --create-home --uid 10001 appuser \
 && mkdir -p /data && chown appuser /data
USER appuser

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --retries=3 CMD curl -fsS http://localhost:8000/health || exit 1
# WEB_CONCURRENCY sets the number of API processes (feature 35).
CMD ["python", "-m", "app.serve"]

# Feature 32: the same image with every model baked in (the grader pinned to GRADER_MODEL_REVISION):
#   docker build --target app-models --build-arg INSTALL_LLM=1 api
# The first request needs no download, and the container runs without access to Hugging Face.
FROM app AS app-models
USER root
ENV MODEL_CACHE_DIR=/models
RUN ENABLE_DENSE=1 ENABLE_RERANK=1 ENABLE_NLI=1 ENABLE_INJECTION_CLASSIFIER=1 ENABLE_LLM_GRADER=1 \
      DATA_DIR=/tmp/fetch-models python -m app.fetch_models \
 && rm -rf /tmp/fetch-models && chmod -R a+rX /models
ENV HF_HUB_OFFLINE=1
USER appuser
