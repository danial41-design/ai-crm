FROM python:3.12-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app

FROM base AS production
# Tesseract is what makes OCR of uploaded images real rather than a stub; the Russian
# language pack matters because the material this CRM ingests is written in Russian.
# Without these the extractor still runs and records "OCR недоступен" on the material.
RUN apt-get update  && apt-get install --no-install-recommends -y tesseract-ocr tesseract-ocr-rus  && rm -rf /var/lib/apt/lists/*

COPY . .
RUN pip install --no-cache-dir .
# Knowledge-base originals live outside the image, on a volume the worker shares.
ENV KNOWLEDGE_STORAGE_DIR=/var/lib/crm/knowledge
RUN mkdir -p /var/lib/crm/knowledge
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]

FROM production AS development
RUN pip install --no-cache-dir ".[dev]"
