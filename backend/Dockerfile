FROM python:3.14-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HF_HOME=/opt/hf_cache \
    DB_PATH=/data/incident_copilot.db \
    LLM_PROVIDER=gemini \
    INCIDENT_SCENARIO=high_memory \
    ALLOWED_ORIGINS=http://localhost:3000 \
    RATE_LIMIT_PER_MINUTE=5 \
    INVESTIGATION_DAILY_LIMIT=30 \
    LANGFUSE_ENABLED=false

WORKDIR /app

# Install CPU-only PyTorch first so requirements do not pull CUDA/GPU wheels.
RUN pip install --no-cache-dir torch --index-url https://download.pytorch.org/whl/cpu
COPY backend/requirements.txt /app/backend/requirements.txt
RUN pip install --no-cache-dir -r /app/backend/requirements.txt

# Pre-download the embedding and reranker models into HF_HOME during build.
RUN python -c "from sentence_transformers import SentenceTransformer, CrossEncoder; SentenceTransformer('all-MiniLM-L6-v2'); CrossEncoder('cross-encoder/ms-marco-MiniLM-L-6-v2')"

COPY backend/app /app/backend/app
COPY backend/agent_cli.py /app/backend/agent_cli.py
COPY mcp_server /app/mcp_server
COPY knowledge /app/knowledge

RUN useradd --create-home --shell /bin/bash appuser \
    && mkdir -p /data \
    && chown -R appuser:appuser /data /opt/hf_cache /app

ENV HF_HUB_OFFLINE=1
VOLUME ["/data"]
WORKDIR /app/backend
USER appuser

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import sys, urllib.request; r = urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=3); sys.exit(0 if r.status == 200 else 1)"

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
