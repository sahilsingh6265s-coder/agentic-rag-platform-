FROM python:3.13-slim-bookworm

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 TOKENIZERS_PARALLELISM=false \
    RAG_EMBEDDING_MODEL=/opt/copilot-model RAG_INDEX_DIR=/opt/copilot-index \
    DEMO_PUBLIC=1 DEMO_STATE_DIR=/var/lib/copilot DEMO_PROVIDER=mock \
    MCP_TIMEOUT_SECONDS=35 LLM_TIMEOUT_SECONDS=12

WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates gosu libgomp1 tini \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 10001 copilot \
    && install -d -o copilot -g copilot /var/lib/copilot /opt/copilot-index

COPY requirements-container.txt ./
RUN pip install --only-binary=:all: --index-url https://download.pytorch.org/whl/cpu torch==2.15.0+cpu \
    && pip install -r requirements-container.txt && pip check

RUN python -c "import os; from huggingface_hub import snapshot_download; snapshot_download('sentence-transformers/all-MiniLM-L6-v2', revision='1110a243fdf4706b3f48f1d95db1a4f5529b4d41', local_dir=os.environ['RAG_EMBEDDING_MODEL'], allow_patterns=['*.json', '*.txt', 'model.safetensors'], ignore_patterns=['onnx/*', 'openvino/*'])"
ENV HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1

COPY src/ ./src/
COPY data/ ./data/
COPY reports/phase5/ ./reports/phase5/
COPY reports/retrieval_benchmark.json reports/retrieval_benchmark.csv ./reports/
COPY infra/start-demo.sh ./infra/
RUN sed -i 's/\r$//' ./infra/start-demo.sh \
    && gosu copilot python src/rag/index_documents.py --mode hybrid

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
    CMD python -c "import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:' + os.getenv('PORT', '8000') + '/health/ready', timeout=4).close()"
ENTRYPOINT ["/usr/bin/tini", "--", "/bin/sh", "/app/infra/start-demo.sh"]
