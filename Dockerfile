FROM python:3.11-slim AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements*.txt ./
RUN pip install --no-cache-dir torch --index-url https://download.pytorch.org/whl/cpu \
    && pip install --no-cache-dir -r requirements.txt
RUN apt-get update && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-eng tesseract-ocr-vie \
    && rm -rf /var/lib/apt/lists/*
COPY app ./app
COPY data_pipeline ./data_pipeline
# Only supported operational tools belong in the production image.
COPY scripts/__init__.py scripts/bootstrap_release.py scripts/seed_admin.py scripts/seed_language_conversion.py scripts/prepare_semantic_model.py scripts/semantic_runtime_smoke.py scripts/ocr_runtime_smoke.py scripts/thesis_recovery.py scripts/activate_reviewed_taxonomy.py scripts/repair_source_review.py ./scripts/
COPY data/reference ./data/reference
COPY data/taxonomy_runtime/taxonomy_v3.9.0.json ./data/taxonomy_runtime/taxonomy_v3.9.0.json
COPY data/taxonomy_runtime/taxonomy_v4.1.0.json ./data/taxonomy_runtime/taxonomy_v4.1.0.json
COPY data/taxonomy_runtime/taxonomy_v4.2.11.json ./data/taxonomy_runtime/taxonomy_v4.2.11.json
COPY data/taxonomy_runtime/taxonomy_v4.2.12.json ./data/taxonomy_runtime/taxonomy_v4.2.12.json
COPY data/taxonomy_runtime/taxonomy_v4.2.13.json ./data/taxonomy_runtime/taxonomy_v4.2.13.json
COPY data/taxonomy_runtime/taxonomy_v4.2.14.json ./data/taxonomy_runtime/taxonomy_v4.2.14.json
COPY data/taxonomy_runtime/taxonomy_v4.2.15.json ./data/taxonomy_runtime/taxonomy_v4.2.15.json
COPY data/taxonomy_runtime/taxonomy_v4.2.16.json ./data/taxonomy_runtime/taxonomy_v4.2.16.json
COPY data/taxonomy_runtime/taxonomy_v4.3.0.json ./data/taxonomy_runtime/taxonomy_v4.3.0.json
RUN mkdir -p /app/uploads
# Fail the build when native OCR or either required language is unavailable.
# Uses a generated raster PDF through the production subprocess parser.
RUN python -B -m scripts.ocr_runtime_smoke
EXPOSE 8000
CMD ["python", "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]

FROM runtime AS test
RUN pip install --no-cache-dir -r requirements-data.txt
COPY data/taxonomy_runtime ./data/taxonomy_runtime
COPY scripts ./scripts
COPY data/config ./data/config
COPY tests ./tests
COPY pytest.ini ./
CMD ["python", "-m", "pytest", "tests/unit", "-q", "-p", "no:cacheprovider"]

FROM runtime AS production
