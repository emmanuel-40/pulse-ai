FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/model-service \
    HF_HOME=/root/.cache/huggingface

WORKDIR /app

COPY model-service/requirements.txt ./model-service/requirements.txt
COPY model-service/requirements-hf.txt ./model-service/requirements-hf.txt
COPY ml/requirements.txt ./ml/requirements.txt

# CPU-only torch keeps the image far smaller than the default CUDA wheel set.
RUN pip install --no-cache-dir torch --index-url https://download.pytorch.org/whl/cpu \
    && pip install --no-cache-dir \
        -r model-service/requirements.txt \
        -r model-service/requirements-hf.txt \
        -r ml/requirements.txt

COPY model-service ./model-service
COPY ml/artifacts ./ml/artifacts

WORKDIR /app/model-service

# Pre-cache the embedding model so the Pod does not need Hugging Face at runtime.
RUN python -c "from sentence_transformers import SentenceTransformer; SentenceTransformer('sentence-transformers/all-MiniLM-L6-v2')" \
    || echo "warning: embedding model pre-cache failed; runtime will retry"

EXPOSE 8001

CMD ["python", "-m", "uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8001"]
