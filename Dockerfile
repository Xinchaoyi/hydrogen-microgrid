FROM python:3.11-slim-bookworm

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    MICROGRID_DEVICE=cpu \
    MICROGRID_BASE_MODEL=/opt/qwen \
    OMP_NUM_THREADS=2 \
    MKL_NUM_THREADS=2

WORKDIR /srv/microgrid
COPY app/model/requirements.txt ./requirements.txt
RUN python -m pip install --no-cache-dir torch==2.8.0 --index-url https://download.pytorch.org/whl/cpu \
    && python -m pip install --no-cache-dir -r requirements.txt

COPY app/ ./app/
RUN PYTHONPATH=/srv/microgrid/app python -c "from huggingface_hub import snapshot_download; from model.router import MODEL_ID, MODEL_REVISION; snapshot_download(MODEL_ID, revision=MODEL_REVISION, local_dir='/opt/qwen', allow_patterns=['*.json', '*.txt', 'model.safetensors', 'LICENSE'])" \
    && useradd --create-home --uid 1000 appuser

USER appuser
EXPOSE 7860
CMD ["sh", "-c", "exec python app/server.py --host 0.0.0.0 --port ${PORT:-7860}"]
